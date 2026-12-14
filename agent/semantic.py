"""语义层取数工具：把"指标 + 时间 + 维度 + 筛选"变成一条口径正确的 SQL。

核心问题：指标模板按 grain（dt/drama_id…）产出多行 `value`，如果 Agent 直接把
这些行求平均来回答"本周完播率是多少"，等于**对比率求平均**，口径直接错。
所以这里不平均，而是从模板里取出分子/分母表达式重新聚合：

    sum(finish_cnt) / nullIf(sum(valid_play_cnt), 0)

这样区间值和大盘看板同源、可核对；图表另外用按日序列（GROUP BY dt）画趋势。
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date
from typing import Any

import sqlglot
from sqlglot import exp

from agent.sqlguard import sql_literal
from semantic.renderer import Metric, render


@dataclass(frozen=True)
class ResultSet:
    columns: tuple[str, ...]
    rows: tuple[dict[str, Any], ...]
    truncated: bool = False

    @property
    def row_count(self) -> int:
        return len(self.rows)


def _base_tree(
    metric: Metric, start: str, end: str, params: dict[str, str] | None
) -> exp.Expression:
    return sqlglot.parse_one(render(metric, start, end, params=params).sql, read="duckdb")


def _value_expression(tree: exp.Expression, metric_id: str) -> exp.Expression:
    for item in tree.expressions:
        if isinstance(item, exp.Alias) and str(item.alias).lower() == "value":
            return item.this.copy()
    raise ValueError(f"{metric_id} 的 SQL 没有 AS value 别名，无法重聚合")


def _add_filters(select: exp.Select, filters: dict[str, Any]) -> None:
    """筛选条件：等值转 `col = 'v'`，列表转 `col IN (...)`（行级隔离用）。"""
    conds: list[exp.Expression] = []
    for dim, value in filters.items():
        if isinstance(value, list | tuple | set):
            values = [str(item) for item in value]
            if not values:
                continue
            literal = ", ".join(sql_literal(item) for item in values)
            conds.append(sqlglot.parse_one(f"{dim} IN ({literal})", read="duckdb"))
        else:
            conds.append(sqlglot.parse_one(f"{dim} = {sql_literal(str(value))}", read="duckdb"))
    if not conds:
        return
    where = select.args.get("where")
    if where is None:
        select.set("where", exp.Where(this=conds[0] if len(conds) == 1 else exp.and_(*conds)))
    else:
        select.set("where", exp.Where(this=exp.and_(where.this, *conds)))


def build_aggregate_sql(
    metric: Metric,
    start: str,
    end: str,
    dimensions: tuple[str, ...] = (),
    filters: dict[str, Any] | None = None,
    params: dict[str, str] | None = None,
    per_day_mean: bool = False,
    order_by_value: bool = False,
    limit: int | None = None,
) -> str:
    """生成"区间口径"SQL。

    per_day_mean：非可加的量（DAU/UV 这类跨天会重复计人的指标）跨期回答时
    折算成日均，避免把"人日"当"人数"报出去。
    """
    tree = _base_tree(metric, start, end, params)
    value = _value_expression(tree, metric.metric_id)

    select = tree.copy()
    dims_expr = [exp.column(dim) for dim in dimensions]
    select.set("expressions", [*dims_expr, exp.alias_(value, "value")])
    select.set(
        "group", exp.Group(expressions=[exp.column(d) for d in dimensions]) if dimensions else None
    )
    select.set("order", None)
    select.set("limit", None)
    if filters:
        _add_filters(select, filters)
    if order_by_value:
        select.set(
            "order",
            exp.Order(expressions=[exp.Ordered(this=exp.column("value"), desc=True)]),
        )
    if limit:
        select.set("limit", exp.Limit(expression=exp.Literal.number(limit)))

    sql = select.sql(dialect="duckdb", pretty=True)
    if not per_day_mean:
        return sql

    span = (date.fromisoformat(end) - date.fromisoformat(start)).days + 1
    prefix = ", ".join(dimensions) + ", " if dimensions else ""
    return f"SELECT {prefix}value / {span} AS value\nFROM (\n{sql}\n) AS t"


def _clean(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, float):
        return None if math.isnan(value) else value
    if isinstance(value, int | str):
        return value
    if hasattr(value, "isoformat"):
        return value.isoformat()
    if hasattr(value, "item"):
        try:
            return _clean(value.item())
        except Exception:
            return str(value)
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value)
    return None if math.isnan(number) else number


def execute(con: Any, sql: str, max_rows: int = 5000) -> ResultSet:
    """执行查询并转成可 JSON 序列化的结构（供状态落盘与前端渲染）。"""
    cursor = con.execute(sql)
    columns = tuple(d[0] for d in cursor.description)
    raw = cursor.fetchmany(max_rows + 1)
    truncated = len(raw) > max_rows
    rows = tuple(
        {col: _clean(val) for col, val in zip(columns, record, strict=False)}
        for record in raw[:max_rows]
    )
    return ResultSet(columns=columns, rows=rows, truncated=truncated)
