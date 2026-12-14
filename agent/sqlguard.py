"""SQLGuard：AST 级只读校验。

面试高频追问"你怎么防止模型删库/拖垮数据库"，答案必须是可以指着代码说的：

| 风险     | 拦截方式                                                      |
|----------|---------------------------------------------------------------|
| 写操作   | 解析后根节点必须是 SELECT/UNION；出现 DML/DDL/ATTACH 直接拒    |
| 越权表   | 表白名单只允许 ads_ / dws_（CTE 别名不算表）                    |
| 全表扫描 | 必须存在 dt 谓词；单表简单查询可注入默认近 7 天                 |
| 结果爆炸 | 强制 LIMIT，且超过上限时改写为上限值                            |
| 笛卡尔积 | 拒绝无 ON/USING 的 JOIN 与逗号连表                              |
| 读文件   | 禁 read_parquet/read_csv/glob 等函数与带路径的"表名"           |

设计取舍：宁可误杀（让 Agent 走自修复重写 SQL），不可放过。所以校验失败时
返回的是"错误原因清单"，NL2SQL 节点会把它回灌给模型重写，最多 2 轮。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any

import sqlglot
import yaml
from sqlglot import exp

CATALOG_PATH = Path(__file__).resolve().parent.parent / "semantic" / "catalog.yaml"

# 只允许读这两层：明细层（dwd/ods）面向脏数据与超大扫描，不给 Agent 直连
ALLOWED_PREFIXES = ("ads_", "dws_")

READONLY_KEYS = {"select", "union", "intersect", "except", "subquery", "with", "table"}

BANNED_FUNCTIONS = {
    "read_parquet",
    "read_csv",
    "read_csv_auto",
    "read_json",
    "read_json_auto",
    "read_text",
    "read_blob",
    "parquet_scan",
    "csv_scan",
    "sqlite_scan",
    "postgres_scan",
    "mysql_scan",
    "iceberg_scan",
    "glob",
    "getenv",
    "current_setting",
    "duckdb_extensions",
    "install",
    "load",
    "httpfs",
    "shell",
    "system",
    "query",
    "query_table",
}

_BANNED_SQL_RE = None  # 延迟编译，见 _raw_scan


@dataclass(frozen=True)
class GuardResult:
    ok: bool
    sql: str
    errors: tuple[str, ...] = ()
    checks: tuple[dict[str, Any], ...] = field(default_factory=tuple)

    @property
    def summary(self) -> str:
        passed = sum(1 for c in self.checks if c["passed"])
        return f"SQLGuard {passed}/{len(self.checks)} 项通过"


@lru_cache(maxsize=1)
def table_columns() -> dict[str, frozenset[str]]:
    """从 catalog.yaml 读表->列，用于判断某张表是否有 dt 分区列。"""
    doc = yaml.safe_load(CATALOG_PATH.read_text(encoding="utf-8")) or {}
    return {t["table"]: frozenset(c["name"] for c in t["columns"]) for t in doc.get("tables", [])}


def sql_literal(value: str) -> str:
    """把筛选值渲染成 SQL 字面量：数字不加引号，其余转义单引号。"""
    if value.lstrip("-").isdigit():
        return value
    return "'" + value.replace("'", "''") + "'"


def _raw_scan(sql: str) -> list[str]:
    """AST 之外再扫一遍原文，防止解析器把危险函数当成普通标识符放过。"""
    import re

    global _BANNED_SQL_RE
    if _BANNED_SQL_RE is None:
        _BANNED_SQL_RE = re.compile(
            r"\b(" + "|".join(sorted(BANNED_FUNCTIONS)) + r")\s*\(", re.IGNORECASE
        )
    return sorted({m.group(1).lower() for m in _BANNED_SQL_RE.finditer(sql)})


def _function_names(tree: exp.Expression) -> set[str]:
    names: set[str] = set()
    for node in tree.walk():
        if isinstance(node, exp.Anonymous):
            names.add(str(node.name).lower())
        elif isinstance(node, exp.Func):
            try:
                names.add(str(node.sql_name()).lower())
            except Exception:  # pragma: no cover - 极少数函数类没有 sql_name
                continue
    return names


def _cte_names(tree: exp.Expression) -> set[str]:
    return {cte.alias_or_name.lower() for cte in tree.find_all(exp.CTE)}


def _tables(tree: exp.Expression) -> list[str]:
    ctes = _cte_names(tree)
    out: list[str] = []
    for table in tree.find_all(exp.Table):
        name = table.name
        if not name or name.lower() in ctes:
            continue
        out.append(name)
    return out


def _from_expressions(node: exp.Expression) -> list[exp.Expression]:
    """FROM 子句在 sqlglot 不同版本里是 "from"/"from_"，且单表存在 this 而非 expressions。"""
    clause = node.args.get("from") or node.args.get("from_")
    if not clause:
        return []
    exprs = list(getattr(clause, "expressions", []) or [])
    if exprs:
        return exprs
    single = clause.args.get("this")
    return [single] if single is not None else []


def _has_dt_predicate(node: exp.Expression) -> bool:
    """判断 dt 是否被真实约束（=、比较、BETWEEN、IN 都算）。

    只认 WHERE/HAVING 里的谓词：JOIN ... ON a.dt = b.dt 是连接条件，
    不是分区裁剪，不能当成"已限制扫描范围"。
    """
    clauses = [
        select.args.get(key)
        for select in node.find_all(exp.Select)
        for key in ("where", "having")
        if select.args.get(key) is not None
    ]
    for clause in clauses:
        for col in clause.find_all(exp.Column):
            if col.name.lower() != "dt":
                continue
            parent = col.parent
            while parent is not None and parent is not clause:
                if isinstance(
                    parent, (exp.Between, exp.In, exp.GTE, exp.GT, exp.LTE, exp.LT, exp.EQ)
                ):
                    return True
                parent = parent.parent
    return False


def _inject_default_dt(tree: exp.Expression, today: str) -> str | None:
    """单表且无 dt 谓词时注入默认近 7 天；结构复杂则返回 None 交由调用方报错。"""
    if not isinstance(tree, exp.Select):
        return None
    if tree.args.get("joins"):
        return None
    from_exprs = _from_expressions(tree)
    if len(from_exprs) != 1:
        return None
    table = from_exprs[0]
    if not isinstance(table, exp.Table):
        return None
    cols = table_columns().get(table.name)
    if not cols or "dt" not in cols:
        return None
    end = date.fromisoformat(today)
    start = end - timedelta(days=6)
    cond = sqlglot.parse_one(
        f"dt BETWEEN DATE '{start.isoformat()}' AND DATE '{end.isoformat()}'", read="duckdb"
    )
    where = tree.args.get("where")
    if where is None:
        tree.set("where", exp.Where(this=cond))
    else:
        tree.set("where", exp.Where(this=exp.and_(where.this, cond)))
    return tree.sql(dialect="duckdb", pretty=True)


def _cap_limit(tree: exp.Expression, max_limit: int) -> tuple[exp.Expression, bool]:
    """把 LIMIT 收敛到上限内，返回 (改写后的树, 是否发生了改写)。"""
    limit = tree.args.get("limit")
    if limit is None:
        return tree.limit(max_limit), True
    expr = limit.args.get("expression")
    value: int | None = None
    if isinstance(expr, exp.Literal) and str(expr.args.get("this", "")).isdigit():
        value = int(expr.args["this"])
    if value is None or value > max_limit:
        return tree.limit(max_limit), True
    return tree, False


def _check_joins(tree: exp.Expression) -> list[str]:
    errors: list[str] = []
    if isinstance(tree, exp.Select) and len(_from_expressions(tree)) > 1:
        errors.append("禁止逗号连表（隐式笛卡尔积），请改用显式 JOIN ... ON")
    for join in tree.find_all(exp.Join):
        kind = str(join.args.get("kind") or "").upper()
        if kind == "CROSS":
            errors.append("禁止 CROSS JOIN（笛卡尔积）")
            continue
        if not join.args.get("on") and not join.args.get("using"):
            errors.append(f"JOIN {join.this} 缺少 ON/USING 条件")
    return errors


def check(
    sql: str,
    *,
    today: str | None = None,
    max_limit: int = 5000,
    require_dt: bool = True,
    forbid_select_star: bool = True,
    inject_default_dt: bool = True,
) -> GuardResult:
    """校验并规范化一条 SQL。返回的 sql 可能被改写（补 LIMIT / 注入 dt）。"""
    checks: list[dict[str, Any]] = []
    errors: list[str] = []

    def record(name: str, passed: bool, detail: str = "") -> None:
        checks.append({"name": name, "passed": passed, "detail": detail})
        if not passed and detail:
            errors.append(detail)

    if not sql or not sql.strip():
        record("single_statement", False, "SQL 为空")
        return GuardResult(False, sql, tuple(errors), tuple(checks))

    try:
        statements = [s for s in sqlglot.parse(sql, read="duckdb") if s is not None]
    except Exception as exc:
        record("single_statement", False, f"SQL 无法解析：{type(exc).__name__}: {exc}")
        return GuardResult(False, sql, tuple(errors), tuple(checks))

    record("single_statement", len(statements) == 1, "只允许提交一条语句")
    if len(statements) != 1:
        return GuardResult(False, sql, tuple(errors), tuple(checks))
    tree = statements[0]

    root_ok = str(tree.key).lower() in READONLY_KEYS
    record(
        "readonly",
        root_ok,
        f"只允许只读查询，实际根节点为 {tree.key}" if not root_ok else "",
    )
    if not root_ok:
        return GuardResult(False, sql, tuple(errors), tuple(checks))

    if isinstance(tree, exp.Select) and tree.args.get("into"):
        record("readonly", False, "禁止 SELECT INTO 写表")
        return GuardResult(False, sql, tuple(errors), tuple(checks))

    tables = _tables(tree)
    illegal = [
        t for t in tables if not t.lower().startswith(ALLOWED_PREFIXES) or "/" in t or "." in t
    ]
    record(
        "table_whitelist",
        not illegal,
        f"越权表 {illegal}，只允许 {' / '.join(ALLOWED_PREFIXES)} 开头的表" if illegal else "",
    )

    banned = (_function_names(tree) | set(_raw_scan(sql))) & BANNED_FUNCTIONS
    record("banned_functions", not banned, f"禁用函数 {sorted(banned)}" if banned else "")

    has_dt = _has_dt_predicate(tree)
    if require_dt and not has_dt:
        rewritten = _inject_default_dt(tree, today) if (inject_default_dt and today) else None
        if rewritten:
            record("dt_range", True, "")
            tree = sqlglot.parse_one(rewritten, read="duckdb")
            has_dt = True
        else:
            record("dt_range", False, "缺少 dt 时间范围过滤（必须限定分区，防止全表扫描）")
    else:
        record("dt_range", True, "")

    if forbid_select_star:
        star = any(
            isinstance(e, exp.Star) or (isinstance(e, exp.Column) and isinstance(e.this, exp.Star))
            for select in tree.find_all(exp.Select)
            for e in select.expressions
        )
        record("no_select_star", not star, "禁止 SELECT *，请显式列出字段" if star else "")
    else:
        record("no_select_star", True, "（本次策略允许 SELECT *）")

    join_errors = _check_joins(tree)
    record("no_cartesian", not join_errors, "；".join(join_errors))

    capped, changed = _cap_limit(tree, max_limit)
    record("limit_cap", True, f"LIMIT 已收敛为 {max_limit}" if changed else "")
    final_sql = capped.sql(dialect="duckdb", pretty=True)

    ok = not [c for c in checks if not c["passed"]]
    return GuardResult(ok, final_sql, tuple(errors), tuple(checks))
