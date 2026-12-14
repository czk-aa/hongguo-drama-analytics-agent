"""指标字典静态校验器（M0 门禁）。

指标字典是本项目的"单一事实来源"，一旦脏了，下游看板 SQL 与 Agent 取数会同时被污染。
因此在没有数据库、没有跑数的阶段，先用静态校验把结构性错误挡住。

校验项：
  1. 目录（catalog.yaml）自身：表名唯一、列名唯一
  2. 指标必填字段齐全，unit / additivity 取值合法
  3. metric_id 全局唯一且前缀与所属域匹配
  4. 指标名、同义词全局唯一（同义词重复会让 Router 匹配到错误指标）
  5. source_table 必须在目录中登记，dimensions 必须是该表真实存在的列
  6. SQL 模板必须含 {start_date} / {end_date}，且不得出现写操作
  7. SQL 引用的表必须在目录中登记
  8. sanity 区间合法

用法：
    python scripts/validate_metrics.py            # 校验，失败返回非 0
    python scripts/validate_metrics.py --summary  # 额外打印按域统计
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent
CATALOG_PATH = ROOT / "semantic" / "catalog.yaml"
METRICS_DIR = ROOT / "semantic" / "metrics"

REQUIRED_FIELDS = (
    "metric_id",
    "name",
    "definition",
    "formula",
    "unit",
    "additivity",
    "grain",
    "dimensions",
    "source_table",
    "synonyms",
    "sql",
    "sanity",
)

ALLOWED_UNITS = {"ratio", "cnt", "cny", "sec", "times", "days"}
ALLOWED_ADDITIVITY = {"additive", "non_additive"}

# 域 -> metric_id 前缀。前缀是 Agent 与 DWS 表命名对齐的约定，不允许随意取名。
PREFIX_BY_DOMAIN = {
    "content": "content_",
    "growth": "growth_",
    "monetization": "mon_",
    "traffic": "ads_",
    "ops": "ops_",
}

FORBIDDEN_SQL = re.compile(
    r"\b(insert|update|delete|drop|alter|truncate|create|attach|detach|rename|"
    r"optimize|grant|revoke|kill|system)\b",
    re.IGNORECASE,
)
TABLE_REF = re.compile(r"\b(?:from|join)\s+([a-zA-Z_][a-zA-Z0-9_.]*)", re.IGNORECASE)
# CTE 名不是物理表，需先收集并在引用校验时放行
CTE_DEF = re.compile(r"(?:\bwith\b|,)\s*([a-zA-Z_][a-zA-Z0-9_]*)\s+as\s*\(", re.IGNORECASE)
METRIC_ID_RE = re.compile(r"^[a-z][a-z0-9_]*$")
SQL_KEYWORDS = {"select", "with", "null", "and", "or", "on", "as", "where", "group", "order"}


def load_yaml(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def load_catalog(path: Path) -> tuple[dict[str, set[str]], list[str]]:
    """返回 {表名: 列名集合} 与错误列表。"""
    errors: list[str] = []
    data = load_yaml(path) or {}
    tables: dict[str, set[str]] = {}

    if "tables" not in data or not isinstance(data["tables"], list):
        return {}, [f"catalog: 缺少 tables 列表（{path.name}）"]

    for idx, tbl in enumerate(data["tables"]):
        name = tbl.get("table")
        if not name:
            errors.append(f"catalog: 第 {idx + 1} 个表缺少 table 字段")
            continue
        if name in tables:
            errors.append(f"catalog: 表名重复 {name}")
            continue
        cols = [c.get("name") for c in tbl.get("columns", []) if isinstance(c, dict)]
        if not cols:
            errors.append(f"catalog: 表 {name} 未定义列")
            continue
        dup = {c for c in cols if cols.count(c) > 1}
        if dup:
            errors.append(f"catalog: 表 {name} 列名重复 {sorted(dup)}")
        tables[name] = set(cols)
    return tables, errors


def validate(root: Path | None = None) -> list[str]:
    """返回全部错误信息；空列表表示通过。"""
    base = root or ROOT
    catalog_path = base / "semantic" / "catalog.yaml"
    metrics_dir = base / "semantic" / "metrics"

    tables, errors = load_catalog(catalog_path)
    if not tables:
        return errors or [f"catalog: 未解析到任何表（{catalog_path}）"]

    files = sorted(metrics_dir.glob("*.yaml"))
    if not files:
        return [f"metrics: 目录下没有指标文件（{metrics_dir}）"]

    seen_ids: dict[str, str] = {}
    seen_names: dict[str, str] = {}
    seen_synonyms: dict[str, str] = {}
    domain_counts: dict[str, int] = {}

    for path in files:
        doc = load_yaml(path) or {}
        domain = doc.get("domain")
        metrics = doc.get("metrics") or []
        fname = path.name

        if domain not in PREFIX_BY_DOMAIN:
            errors.append(f"{fname}: domain={domain!r} 不在允许集合 {sorted(PREFIX_BY_DOMAIN)}")
            continue
        if not metrics:
            errors.append(f"{fname}: metrics 为空")
            continue

        domain_counts[domain] = len(metrics)
        prefix = PREFIX_BY_DOMAIN[domain]

        for i, m in enumerate(metrics):
            mid = m.get("metric_id") or f"<第{i + 1}条>"
            where = f"{fname}:{mid}"

            missing = [f for f in REQUIRED_FIELDS if f not in m or m[f] in (None, "", [])]
            # dimensions 允许为空列表（表示不支持下钻），不计入缺失
            missing = [f for f in missing if f != "dimensions"]
            if missing:
                errors.append(f"{where}: 缺少字段 {missing}")
                continue

            if not METRIC_ID_RE.match(mid):
                errors.append(f"{where}: metric_id 只能用小写字母/数字/下划线")
            if not mid.startswith(prefix):
                errors.append(f"{where}: 前缀应为 {prefix!r}（域 {domain}）")
            if mid in seen_ids:
                errors.append(f"{where}: metric_id 与 {seen_ids[mid]} 重复")
            seen_ids[mid] = fname

            if m["unit"] not in ALLOWED_UNITS:
                errors.append(f"{where}: unit={m['unit']!r} 必须是 {sorted(ALLOWED_UNITS)}")
            if m["additivity"] not in ALLOWED_ADDITIVITY:
                errors.append(f"{where}: additivity={m['additivity']!r} 非法")

            name = str(m["name"])
            if name in seen_names:
                errors.append(f"{where}: 指标名 {name!r} 与 {seen_names[name]} 重复")
            seen_names[name] = fname

            synonyms = m["synonyms"]
            if not isinstance(synonyms, list) or not synonyms:
                errors.append(f"{where}: synonyms 必须是非空列表")
            else:
                for syn in synonyms:
                    if not isinstance(syn, str) or not syn.strip():
                        errors.append(f"{where}: 同义词 {syn!r} 非法")
                        continue
                    key = syn.strip().lower()
                    if key in seen_synonyms:
                        errors.append(
                            f"{where}: 同义词 {syn!r} 已被 {seen_synonyms[key]} 占用（会造成路由歧义）"
                        )
                    seen_synonyms[key] = mid

            grain = m["grain"]
            if not isinstance(grain, list) or not grain:
                errors.append(f"{where}: grain 必须是非空列表")

            src = m["source_table"]
            if src not in tables:
                errors.append(f"{where}: source_table={src!r} 未在 catalog.yaml 登记")
                src_cols: set[str] = set()
            else:
                src_cols = tables[src]

            dims = m["dimensions"]
            if not isinstance(dims, list):
                errors.append(f"{where}: dimensions 必须是列表")
            else:
                for d in dims:
                    if d not in src_cols:
                        errors.append(f"{where}: 维度 {d!r} 不是 {src} 的列")

            sql = m["sql"]
            if not isinstance(sql, str) or not sql.strip():
                errors.append(f"{where}: sql 为空")
            else:
                for placeholder in ("{start_date}", "{end_date}"):
                    if placeholder not in sql:
                        errors.append(f"{where}: sql 缺少必需占位符 {placeholder}")
                if FORBIDDEN_SQL.search(sql):
                    errors.append(f"{where}: sql 含写操作关键字，ADS 层只允许 SELECT")
                ctes = {c.lower() for c in CTE_DEF.findall(sql)}
                for ref in set(TABLE_REF.findall(sql)):
                    ref_base = ref.split(".")[-1]
                    if ref_base.lower() in SQL_KEYWORDS or ref_base.lower() in ctes:
                        continue
                    if ref_base not in tables:
                        errors.append(f"{where}: sql 引用了未登记的表 {ref_base!r}")

            sanity = m["sanity"]
            if not isinstance(sanity, dict):
                errors.append(f"{where}: sanity 必须是字典")
            else:
                ms = sanity.get("min_sample")
                if not isinstance(ms, int) or ms < 1:
                    errors.append(f"{where}: sanity.min_sample 必须为正整数")
                vr = sanity.get("value_range")
                if (
                    not isinstance(vr, list)
                    or len(vr) != 2
                    or not all(isinstance(x, (int, float)) for x in vr)
                    or vr[0] >= vr[1]
                ):
                    errors.append(f"{where}: sanity.value_range 必须是递增的二元数值")

    if domain_counts and sum(domain_counts.values()) != 42:
        errors.append(
            f"metrics: 指标总数为 {sum(domain_counts.values())}，与规划约定的 42 个不一致"
            f"（分域：{domain_counts}）"
        )

    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="校验指标字典")
    parser.add_argument("--summary", action="store_true", help="打印按域统计")
    args = parser.parse_args(argv)

    errors = validate()

    if args.summary:
        files = sorted((ROOT / "semantic" / "metrics").glob("*.yaml"))
        print("按域统计：")
        total = 0
        for path in files:
            doc = load_yaml(path) or {}
            n = len(doc.get("metrics") or [])
            total += n
            print(f"  {doc.get('domain', '?'):<14} {n:>3} 个  ({path.name})")
        print(f"  {'合计':<12} {total:>3} 个")

    if errors:
        print(f"\n校验失败，共 {len(errors)} 条问题：")
        for e in errors:
            print(f"  - {e}")
        return 1

    print("\n指标字典校验通过。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
