"""异常检测：日环比规则 + 周内基线 MAD 统计检验。"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from statistics import median
from typing import Any

from agent.semantic import build_aggregate_sql, execute
from semantic.renderer import Metric

RULE_DROP = 0.2
MAD_K = 3.5
MIN_HISTORY = 14
MIN_EFFECT = 0.1


@dataclass(frozen=True)
class Anomaly:
    metric_id: str
    metric_name: str
    dt: str
    baseline_dt: str
    value: float
    baseline: float
    change_pct: float
    level: str
    method: str
    score: float


@dataclass(frozen=True)
class Point:
    dt: date
    value: float


def load_series(
    con: Any,
    metric: Metric,
    start: str,
    end: str,
    days: int,
    filters: dict[str, Any] | None = None,
) -> list[Point]:
    sql = build_aggregate_sql(
        metric, start, end, ("dt",), filters=filters, params={"window_days": str(days)}
    )
    rows = execute(con, sql).rows
    points = [
        Point(dt=date.fromisoformat(str(row["dt"])[:10]), value=float(row["value"]))
        for row in rows
        if row.get("value") is not None and row.get("dt") is not None
    ]
    points.sort(key=lambda p: p.dt)
    return points


def _mad(values: list[float]) -> float:
    if not values:
        return 0.0
    med = median(values)
    return median([abs(v - med) for v in values]) * 1.4826


def _relative(value: float, baseline: float) -> float | None:
    if baseline == 0:
        return None
    return (value - baseline) / abs(baseline)


def _detect_point(
    metric: Metric, points: list[Point], index: int, rule_drop: float, mad_k: float
) -> list[Anomaly]:
    current = points[index]
    previous = points[index - 1]
    history = points[:index]
    found: list[Anomaly] = []

    change = _relative(current.value, previous.value)
    if change is not None and change <= -rule_drop:
        found.append(
            Anomaly(
                metric_id=metric.metric_id,
                metric_name=metric.name,
                dt=current.dt.isoformat(),
                baseline_dt=previous.dt.isoformat(),
                value=current.value,
                baseline=previous.value,
                change_pct=change,
                level="rule",
                method=f"日环比跌幅>{rule_drop:.0%}",
                score=change,
            )
        )

    if len(history) < MIN_HISTORY:
        return found

    by_dow: dict[int, list[float]] = defaultdict(list)
    for point in history:
        by_dow[point.dt.weekday()].append(point.value)
    bucket = by_dow.get(current.dt.weekday()) or []
    if len(bucket) < 2:
        return found
    baseline = median(bucket)
    residual = _relative(current.value, baseline)
    if residual is None:
        return found

    residuals: list[float] = []
    for point in history:
        bucket_value = by_dow.get(point.dt.weekday()) or []
        if bucket_value:
            point_residual = _relative(point.value, median(bucket_value))
            if point_residual is not None:
                residuals.append(point_residual)
    if len(residuals) < MIN_HISTORY // 2:
        return found

    center = median(residuals)
    scale = _mad(residuals)
    if scale <= 0 or abs(residual - center) < mad_k * scale or abs(residual) < MIN_EFFECT:
        return found

    found.append(
        Anomaly(
            metric_id=metric.metric_id,
            metric_name=metric.name,
            dt=current.dt.isoformat(),
            # 统计层基线是"同星期中位数"，归因对比取上周同一天更容易解释
            baseline_dt=(current.dt - timedelta(days=7)).isoformat(),
            value=current.value,
            baseline=baseline,
            change_pct=residual,
            level="stat",
            method=f"周内基线偏离>{mad_k}×MAD",
            score=(residual - center) / scale,
        )
    )
    return found


def detect_series(
    metric: Metric,
    points: list[Point],
    rule_drop: float = RULE_DROP,
    mad_k: float = MAD_K,
) -> list[Anomaly]:
    """对序列逐点检测（第 2 个点起看环比，第 15 个点起看周内基线）。"""
    anomalies: list[Anomaly] = []
    for index in range(1, len(points)):
        anomalies.extend(_detect_point(metric, points, index, rule_drop, mad_k))
    return anomalies


def scan(
    con: Any,
    metrics: dict[str, Metric],
    metric_ids: list[str],
    start: str,
    end: str,
    days: int,
    rule_drop: float = RULE_DROP,
    mad_k: float = MAD_K,
    filters: dict[str, Any] | None = None,
) -> list[Anomaly]:
    found: list[Anomaly] = []
    for metric_id in metric_ids:
        metric = metrics[metric_id]
        points = load_series(con, metric, start, end, days, filters=filters)
        found.extend(detect_series(metric, points, rule_drop=rule_drop, mad_k=mad_k))
    found.sort(key=lambda a: (a.dt, a.metric_id), reverse=True)
    return found
