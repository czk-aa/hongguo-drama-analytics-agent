"""维度贡献度拆解：回答"这个跌幅主要来自哪个渠道/题材"。

诚实边界：只有可加度量（additivity=additive）能算贡献度；
比率型指标的贡献度必须拆分子分母，当前版本只给维度值对比，不硬凑百分比。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from agent.semantic import build_aggregate_sql, execute
from semantic.renderer import Metric

CANDIDATE_DIMS = ("channel_id", "genre", "city_tier", "device_type", "pay_type", "action_type")


@dataclass(frozen=True)
class DimRow:
    dim_value: Any
    value: float
    baseline: float
    delta: float
    contribution: float | None


@dataclass(frozen=True)
class Attribution:
    metric_id: str
    dim: str
    dt: str
    baseline_dt: str
    additive: bool
    rows: tuple[DimRow, ...]
    note: str


def pick_dimension(metric: Metric) -> str | None:
    for dim in CANDIDATE_DIMS:
        if dim in metric.dimensions:
            return dim
    return None


def _values_by_dim(
    con: Any,
    metric: Metric,
    dim: str,
    dt: str,
    days: int,
    filters: dict[str, Any] | None = None,
) -> dict[Any, float]:
    sql = build_aggregate_sql(
        metric, dt, dt, (dim,), filters=filters, params={"window_days": str(days)}
    )
    values: dict[Any, float] = {}
    for row in execute(con, sql).rows:
        key = row.get(dim)
        if key is None or row.get("value") is None:
            continue
        values[key] = float(row["value"])
    return values


def attribute(
    con: Any,
    metric: Metric,
    dim: str,
    dt: str,
    baseline_dt: str,
    days: int,
    top_n: int = 5,
    filters: dict[str, Any] | None = None,
) -> Attribution | None:
    if dim not in metric.dimensions and dim not in metric.grain:
        return None

    current = _values_by_dim(con, metric, dim, dt, days, filters=filters)
    baseline = _values_by_dim(con, metric, dim, baseline_dt, days, filters=filters)
    keys = set(current) | set(baseline)
    if not keys:
        return None

    rows = [
        DimRow(
            dim_value=key,
            value=current.get(key, 0.0),
            baseline=baseline.get(key, 0.0),
            delta=current.get(key, 0.0) - baseline.get(key, 0.0),
            contribution=None,
        )
        for key in keys
    ]

    additive = metric.additivity == "additive"
    total_delta = sum(row.delta for row in rows)
    if additive and total_delta != 0:
        rows = [
            DimRow(row.dim_value, row.value, row.baseline, row.delta, row.delta / total_delta)
            for row in rows
        ]
        note = "贡献度 = 该维度变化量 / 总变化量，仅可加度量可用"
    elif not additive:
        note = "比率型指标只做维度值对比：贡献度需拆分子分母，当前版本不给百分比"
    else:
        note = "总变化量为 0，无法计算贡献度，仅列各维度变化"

    rows.sort(key=lambda row: abs(row.delta), reverse=True)
    return Attribution(
        metric_id=metric.metric_id,
        dim=dim,
        dt=dt,
        baseline_dt=baseline_dt,
        additive=additive,
        rows=tuple(rows[:top_n]),
        note=note,
    )
