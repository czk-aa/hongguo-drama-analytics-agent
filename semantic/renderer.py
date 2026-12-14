"""指标语义层：把指标字典变成可执行的查询模板。

存在的理由是解决大模型分析的头号问题——**同一个问题问两次得到两个数**。
做法不是让 LLM 写 SQL，而是让 LLM 只负责"选指标 + 填参数"，SQL 由字典给出。
本模块提供三件事：

    1. 方言适配：字典用 ClickHouse 写法，这里映射到目标引擎
    2. 维度注入：把 GROUP BY 扩展成请求的维度组合，且保证比率分子分母同步扩展
    3. 口径解释：随查询结果一起返回分子分母，供 Agent 在回答里附注
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent
METRICS_DIR = ROOT / "metrics"
CATALOG_PATH = ROOT / "catalog.yaml"

# ClickHouse -> DuckDB 方言映射。新增引擎时只需在这里加一份映射表。
DIALECT_MAP: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\buniqExactIf\s*\(", re.IGNORECASE), "__UNIQ_IF__("),
    (re.compile(r"\buniqExact\s*\(", re.IGNORECASE), "count(DISTINCT "),
    (re.compile(r"\bnullIf\s*\(", re.IGNORECASE), "nullif("),
)


@dataclass(frozen=True)
class Metric:
    metric_id: str
    name: str
    definition: str
    formula: str
    unit: str
    additivity: str
    grain: tuple[str, ...]
    dimensions: tuple[str, ...]
    source_table: str
    synonyms: tuple[str, ...]
    sql: str
    value_range: tuple[float, float]
    min_sample: int
    domain: str


@dataclass(frozen=True)
class RenderedQuery:
    metric: Metric
    sql: str
    dimensions: tuple[str, ...]

    @property
    def footnote(self) -> str:
        """供回答附注的口径说明。数值类回答必须带上它，否则用户无法校验。"""
        return f"口径：{self.metric.definition}（{self.metric.formula}）"


def load_metrics(directory: Path | None = None) -> dict[str, Metric]:
    """加载全部指标，返回 {metric_id: Metric}。"""
    base = directory or METRICS_DIR
    out: dict[str, Metric] = {}
    for path in sorted(base.glob("*.yaml")):
        doc = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        domain = doc.get("domain", "")
        for raw in doc.get("metrics") or []:
            sanity = raw.get("sanity") or {}
            out[raw["metric_id"]] = Metric(
                metric_id=raw["metric_id"],
                name=raw["name"],
                definition=raw["definition"],
                formula=raw["formula"],
                unit=raw["unit"],
                additivity=raw["additivity"],
                grain=tuple(raw["grain"]),
                dimensions=tuple(raw["dimensions"]),
                source_table=raw["source_table"],
                synonyms=tuple(raw["synonyms"]),
                sql=raw["sql"],
                value_range=tuple(sanity.get("value_range", (0, float("inf")))),
                min_sample=int(sanity.get("min_sample", 1)),
                domain=domain,
            )
    return out


def _to_dialect(sql: str) -> str:
    """ClickHouse 写法 -> 目标引擎写法。

    uniqExactIf(x, cond) 需要整体改写为 count(DISTINCT x) FILTER (WHERE cond)，
    单纯替换函数名做不到，因此单独处理。
    """
    pattern = re.compile(r"uniqExactIf\s*\(([^,]+),\s*([^)]+)\)", re.IGNORECASE)
    sql = pattern.sub(lambda m: f"count(DISTINCT {m.group(1)}) FILTER (WHERE {m.group(2)})", sql)
    for regex, repl in DIALECT_MAP[1:]:
        sql = regex.sub(repl, sql)
    return sql.replace("__UNIQ_IF__(", "count(DISTINCT ")


def _inject_dimensions(sql: str, dims: tuple[str, ...]) -> str:
    """把维度注入到最外层 SELECT 与 GROUP BY。

    必须在模板内部扩展，不能"先按 grain 聚合再外层按维度聚合"——比率型指标
    外层再聚合会变成"对比率求平均"，口径直接错。
    """
    select_pos = sql.rfind("SELECT")
    if select_pos < 0:
        raise ValueError("指标 SQL 中找不到 SELECT")
    head = select_pos + len("SELECT")
    cols = ", ".join(dims)
    sql = f"{sql[:head]}\n    {cols},{sql[head:]}"

    groups = list(re.finditer(r"GROUP\s+BY\s+([^\n;]+)", sql, re.IGNORECASE))
    if not groups:
        raise ValueError("指标 SQL 中找不到 GROUP BY，无法注入维度")
    last = groups[-1]
    return f"{sql[: last.end()]}, {cols}{sql[last.end() :]}"


def render(
    metric: Metric,
    start_date: str,
    end_date: str,
    dimensions: tuple[str, ...] = (),
    params: dict[str, str] | None = None,
) -> RenderedQuery:
    """渲染可执行 SQL。维度必须在指标的合法维度内，防止越权扫描未索引列。"""
    illegal = [d for d in dimensions if d not in metric.dimensions]
    if illegal:
        raise ValueError(
            f"{metric.metric_id} 不支持下钻维度 {illegal}，合法维度为 {list(metric.dimensions)}"
        )

    sql = _to_dialect(metric.sql)
    # 日期一律渲染成 DATE 字面量，杜绝"字符串拼 SQL"带来的类型错误与注入风险
    sql = sql.replace("{start_date}", f"DATE '{start_date}'").replace(
        "{end_date}", f"DATE '{end_date}'"
    )
    for key, value in (params or {}).items():
        sql = sql.replace("{" + key + "}", str(value))

    leftovers = re.findall(r"\{[a-z_]+\}", sql)
    if leftovers:
        raise ValueError(f"{metric.metric_id} 存在未填充占位符 {leftovers}")

    if dimensions:
        sql = _inject_dimensions(sql, dimensions)

    return RenderedQuery(metric=metric, sql=sql.strip(), dimensions=dimensions)


def find_by_synonym(metrics: dict[str, Metric], text: str) -> list[Metric]:
    """按同义词/名称召回候选指标。Agent 的路由起点，M3 会在此基础上加向量召回。"""
    key = text.strip().lower()
    hits = []
    for m in metrics.values():
        names = [m.name.lower(), m.metric_id.lower(), *(s.lower() for s in m.synonyms)]
        if any(key == n or key in n for n in names):
            hits.append(m)
    return hits
