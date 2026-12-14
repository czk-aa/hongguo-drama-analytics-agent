"""主题看板：5 个看板复用语义层取数、口径说明与图表选型。

看板数字不另写 SQL：全部通过 `agent.semantic.build_aggregate_sql` 走指标字典
重聚合，所以"看板上的完播率"和"问 Agent 得到的完播率"必然是同一个数。
每个模块都随结果返回 SQL 与口径，前端点开即可审计。
"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import yaml

from agent.chart import ChartPlan, build_chart, validate_spec
from agent.semantic import build_aggregate_sql, execute
from semantic.format import DIM_LABELS, fmt_value
from semantic.renderer import Metric

CONFIG_PATH = Path(__file__).resolve().parent / "config.yaml"

MODE_LABELS = {
    "latest": "最新值",
    "total": "区间合计",
    "avg_daily": "日均",
    "weighted": "区间口径",
}


def load_config(path: str | Path | None = None) -> list[dict[str, Any]]:
    doc = yaml.safe_load(Path(path or CONFIG_PATH).read_text(encoding="utf-8")) or {}
    dashboards = doc.get("dashboards") or []
    if not dashboards:
        raise ValueError("看板配置为空")
    return dashboards


def list_dashboards(config: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    rows = []
    for dash in config or load_config():
        rows.append(
            {
                "key": dash["key"],
                "title": dash["title"],
                "subtitle": dash.get("subtitle", ""),
                "kpi_count": len(dash.get("kpis", [])),
                "trend_count": len(dash.get("trends", [])),
                "table_count": len(dash.get("tables", [])),
            }
        )
    return rows


def resolve_mode(metric: Metric, mode: str) -> str:
    """口径纠偏：比率一律加权；去重类 cnt 跨期不可直接相加，改用日均。"""
    if metric.unit == "ratio":
        return "weighted"
    if mode == "total" and metric.additivity == "non_additive" and metric.unit == "cnt":
        return "avg_daily"
    return mode


def _aggregate(
    con: Any,
    metric: Metric,
    start: str,
    end: str,
    days: int,
    dimensions: tuple[str, ...] = (),
    mode: str = "total",
    limit: int | None = None,
) -> tuple[Any, str, str]:
    resolved = resolve_mode(metric, mode)
    params = {"window_days": str(days)}

    if resolved == "latest":
        sql = build_aggregate_sql(metric, start, end, ("dt",), params=params)
        rows = [r for r in execute(con, sql).rows if r.get("value") is not None]
        rows.sort(key=lambda r: str(r.get("dt")))
        return (rows[-1] if rows else None), sql, resolved

    sql = build_aggregate_sql(
        metric,
        start,
        end,
        dimensions,
        params=params,
        per_day_mean=(resolved == "avg_daily"),
        limit=limit,
    )
    rows = execute(con, sql).rows
    if dimensions:
        return list(rows), sql, resolved
    return (rows[0] if rows else None), sql, resolved


def _kpi(
    con: Any, metric: Metric, start: str, end: str, days: int, spec: dict[str, Any]
) -> dict[str, Any]:
    row, sql, resolved = _aggregate(
        con, metric, start, end, days, mode=str(spec.get("mode", "total"))
    )
    value = row.get("value") if isinstance(row, dict) else None
    return {
        "metric_id": metric.metric_id,
        "name": metric.name,
        "value": value,
        "display": fmt_value(value, metric.unit),
        "unit": metric.unit,
        "mode": resolved,
        "mode_label": MODE_LABELS[resolved],
        "as_of": row.get("dt") if isinstance(row, dict) and resolved == "latest" else None,
        "sql": sql,
        "footnote": f"口径：{metric.definition}（{metric.formula}）",
    }


def _trend(con: Any, metric: Metric, start: str, end: str, days: int, title: str) -> dict[str, Any]:
    sql = build_aggregate_sql(metric, start, end, ("dt",), params={"window_days": str(days)})
    rows = list(execute(con, sql).rows)
    rows.sort(key=lambda r: str(r.get("dt")))
    plan = build_chart(rows, ["dt", "value"], metric.name, metric.unit)
    problems = validate_spec(plan)
    if problems:
        plan = ChartPlan("table", {}, "spec 校验失败，降级为表格：" + "；".join(problems))
    return {
        "title": title or f"{metric.name}趋势",
        "metric_id": metric.metric_id,
        "name": metric.name,
        "unit": metric.unit,
        "rows": rows,
        "chart": {
            "chart_type": plan.chart_type,
            "spec": plan.spec,
            "valid": not problems,
        },
        "sql": sql,
        "footnote": f"口径：{metric.definition}（{metric.formula}）",
    }


def _table(
    con: Any,
    metrics: dict[str, Metric],
    spec: dict[str, Any],
    start: str,
    end: str,
    days: int,
) -> dict[str, Any]:
    dim = str(spec["dim"])
    limit = int(spec.get("limit", 10))
    mode = str(spec.get("mode", "total"))

    merged: dict[Any, dict[str, Any]] = {}
    columns: list[dict[str, Any]] = []
    sqls: list[str] = []
    footnotes: list[str] = []

    for metric_id in spec["metrics"]:
        metric = metrics[metric_id]
        rows, sql, resolved = _aggregate(
            con, metric, start, end, days, dimensions=(dim,), mode=mode
        )
        for row in rows:
            key = row.get(dim)
            if key is None:
                continue
            merged.setdefault(key, {dim: key})[metric_id] = row.get("value")
        columns.append(
            {
                "key": metric_id,
                "label": metric.name,
                "unit": metric.unit,
                "mode": resolved,
                "mode_label": MODE_LABELS[resolved],
            }
        )
        sqls.append(sql)
        footnotes.append(f"{metric.name}：{metric.formula}")

    first = spec["metrics"][0]
    ordered = sorted(merged.values(), key=lambda r: (r.get(first) is None, -(r.get(first) or 0)))[
        :limit
    ]

    return {
        "title": spec.get("title", "明细"),
        "dim": dim,
        "dim_label": DIM_LABELS.get(dim, dim),
        "columns": columns,
        "rows": ordered,
        "limit": limit,
        "sqls": sqls,
        "footnotes": footnotes,
    }


def build_dashboard(
    key: str,
    start: str,
    end: str,
    con: Any,
    metrics: dict[str, Metric],
    config: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    dashboards = config or load_config()
    spec = next((d for d in dashboards if d["key"] == key), None)
    if spec is None:
        raise KeyError(f"未知看板：{key}")

    days = (date.fromisoformat(end) - date.fromisoformat(start)).days + 1
    return {
        "key": key,
        "title": spec["title"],
        "subtitle": spec.get("subtitle", ""),
        "start": start,
        "end": end,
        "days": days,
        "kpis": [
            _kpi(con, metrics[item["metric"]], start, end, days, item)
            for item in spec.get("kpis", [])
        ],
        "trends": [
            _trend(con, metrics[item["metric"]], start, end, days, str(item.get("title", "")))
            for item in spec.get("trends", [])
        ],
        "tables": [_table(con, metrics, item, start, end, days) for item in spec.get("tables", [])],
    }
