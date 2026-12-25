"""主题看板：5 个看板复用语义层取数、口径说明与图表选型。

看板数字不另写 SQL：全部通过 `agent.semantic.build_aggregate_sql` 走指标字典
重聚合，所以"看板上的完播率"和"问 Agent 得到的完播率"必然是同一个数。
每个模块都随结果返回 SQL 与口径，前端点开即可审计。
"""

from __future__ import annotations

from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any

import pandas as pd
import yaml

from agent.chart import ChartPlan, build_chart, validate_spec
from agent.predict_tool import HitPredictor, PredictorNotReady
from agent.semantic import build_aggregate_sql, execute
from anomaly.attribute import attribute as attribute_dimension
from anomaly.attribute import pick_dimension
from anomaly.detect import detect_series, load_series
from report.svg import line_chart as svg_line_chart
from semantic.format import DIM_LABELS, fmt_value
from semantic.renderer import Metric

CONFIG_PATH = Path(__file__).resolve().parent / "config.yaml"

MODE_LABELS = {
    "latest": "最新值",
    "total": "区间合计",
    "avg_daily": "日均",
    "weighted": "区间口径",
}

# 维度值是内部 ID 时，展示层换成可读名称。
# 只在有 lake 且维表可读时生效；取不到就原样返回 ID，不影响看板可用性。
LABEL_SOURCES: dict[str, tuple[str, str, str]] = {
    "drama_id": ("dwd_dim_drama", "drama_id", "drama_name"),
}


@lru_cache(maxsize=4)
def _dim_labels(lake: str, dim: str, signature: tuple[str, int]) -> dict[Any, str]:
    """读取维表构造 {ID: 名称}。signature 用 (最新文件, 行数) 做缓存键，数据更新后自动失效。"""
    table, key_col, label_col = LABEL_SOURCES[dim]
    pattern = Path(lake) / "dwd" / table / "**" / "*.parquet"
    sql = (
        f"SELECT {key_col} AS k, any_value({label_col}) AS name "
        f"FROM read_parquet('{pattern.as_posix()}', hive_partitioning=true) "
        f"WHERE {label_col} IS NOT NULL AND {label_col} <> '' GROUP BY {key_col}"
    )
    try:
        import duckdb

        con = duckdb.connect()
        try:
            rows = con.execute(sql).fetchall()
        finally:
            con.close()
    except Exception:  # 维表缺失时降级为显示 ID，不能让看板因此 500
        return {}
    return {row[0]: row[1] for row in rows}


def _label_resolver(lake: str | Path | None, dim: str):
    """返回一个 value -> 展示名 的函数；dim 无映射或 lake 为空时返回 None。"""
    if lake is None or dim not in LABEL_SOURCES:
        return None
    table = LABEL_SOURCES[dim][0]
    files = sorted((Path(lake) / "dwd" / table).rglob("*.parquet"))
    if not files:
        return None
    signature = (str(files[-1]), len(files))
    mapping = _dim_labels(str(lake), dim, signature)
    if not mapping:
        return None

    def resolve(value: Any) -> str | None:
        if value in mapping:
            return mapping[value]
        # 取数层可能把 ID 带回字符串，做一次宽松匹配
        for key in (str(value), _as_int(value)):
            if key in mapping:
                return mapping[key]
        return None

    return resolve


def _as_int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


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
    filters: dict[str, Any] | None = None,
) -> tuple[Any, str, str]:
    resolved = resolve_mode(metric, mode)
    params = {"window_days": str(days)}

    if resolved == "latest":
        sql = build_aggregate_sql(metric, start, end, ("dt",), filters=filters, params=params)
        rows = [r for r in execute(con, sql).rows if r.get("value") is not None]
        rows.sort(key=lambda r: str(r.get("dt")))
        return (rows[-1] if rows else None), sql, resolved

    sql = build_aggregate_sql(
        metric,
        start,
        end,
        dimensions,
        filters=filters,
        params=params,
        per_day_mean=(resolved == "avg_daily"),
        limit=limit,
    )
    rows = execute(con, sql).rows
    if dimensions:
        return list(rows), sql, resolved
    return (rows[0] if rows else None), sql, resolved


def _kpi(
    con: Any,
    metric: Metric,
    start: str,
    end: str,
    days: int,
    spec: dict[str, Any],
    filters: dict[str, Any] | None = None,
) -> dict[str, Any]:
    row, sql, resolved = _aggregate(
        con, metric, start, end, days, mode=str(spec.get("mode", "total")), filters=filters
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


def _trend(
    con: Any,
    metric: Metric,
    start: str,
    end: str,
    days: int,
    title: str,
    filters: dict[str, Any] | None = None,
) -> dict[str, Any]:
    sql = build_aggregate_sql(
        metric, start, end, ("dt",), filters=filters, params={"window_days": str(days)}
    )
    rows = list(execute(con, sql).rows)
    rows.sort(key=lambda r: str(r.get("dt")))
    plan = build_chart(rows, ["dt", "value"], metric.name, metric.unit)
    problems = validate_spec(plan)
    if problems:
        plan = ChartPlan("table", {}, "spec 校验失败，降级为表格：" + "；".join(problems))
    # 卡片标题已经展示指标名，图表内不再重复一遍标题；SVG 兜底同样不带标题
    chart_spec = dict(plan.spec)
    chart_spec.pop("title", None)
    return {
        "title": title or f"{metric.name}趋势",
        "metric_id": metric.metric_id,
        "name": metric.name,
        "unit": metric.unit,
        "rows": rows,
        "svg": svg_line_chart(
            rows, title=title or f"{metric.name}趋势", unit=metric.unit, show_title=False
        ),
        "chart": {
            "chart_type": plan.chart_type,
            "spec": chart_spec,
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
    filters: dict[str, Any] | None = None,
    lake: str | Path | None = None,
) -> dict[str, Any]:
    dim = str(spec["dim"])
    limit = int(spec.get("limit", 10))
    mode = str(spec.get("mode", "total"))
    resolve = _label_resolver(lake, dim)

    merged: dict[Any, dict[str, Any]] = {}
    columns: list[dict[str, Any]] = []
    sqls: list[str] = []
    footnotes: list[str] = []

    for metric_id in spec["metrics"]:
        metric = metrics[metric_id]
        rows, sql, resolved = _aggregate(
            con, metric, start, end, days, dimensions=(dim,), mode=mode, filters=filters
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

    # 展示名与取数键分离：dim 换成可读名（前端 row[dim] 直接展示），
    # 另给 dim_raw 保留原始 ID，避免审计/回查时只剩名称。
    labels: dict[str, str] = {}
    if resolve is not None:
        for row in ordered:
            raw = row[dim]
            label = resolve(raw)
            if label:
                labels[str(raw)] = label
                row["dim_raw"] = raw
                row[dim] = label

    return {
        "title": spec.get("title", "明细"),
        "dim": dim,
        "dim_label": DIM_LABELS.get(dim, dim),
        "columns": columns,
        "rows": ordered,
        "limit": limit,
        "sqls": sqls,
        "footnotes": footnotes,
        "label_resolved": bool(labels),
    }


def _alert_block(
    con: Any,
    metrics: dict[str, Metric],
    spec: dict[str, Any],
    start: str,
    end: str,
    filters: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """异常告警区块：检测 + Top1 维度归因 + 一句话简报，去重按"指标×日期"。

    告警不写自己的 SQL：序列与归因都复用 anomaly 模块，保证看板告警和
    问 Agent"为什么跌了"拿到的是同一套判定。
    """
    metric_ids = list(spec.get("metrics", []))
    history = int(spec.get("history_days", 30))
    scan_start = (date.fromisoformat(end) - timedelta(days=history - 1)).isoformat()

    merged: dict[tuple[str, str], dict[str, Any]] = {}
    for metric_id in metric_ids:
        metric = metrics[metric_id]
        params = {"window_days": str(history)}
        sql = build_aggregate_sql(metric, scan_start, end, ("dt",), filters=filters, params=params)
        points = load_series(con, metric, scan_start, end, history, filters=filters)
        for anomaly in detect_series(metric, points):
            if not (start <= anomaly.dt <= end):
                continue
            key = (anomaly.metric_id, anomaly.dt)
            existing = merged.get(key)
            methods = {anomaly.method}
            if existing:
                methods |= set(existing["methods"])
                if anomaly.level != "rule" and existing["level"] == "rule":
                    continue
            merged[key] = {
                "metric_id": anomaly.metric_id,
                "metric_name": anomaly.metric_name,
                "unit": metric.unit,
                "dt": anomaly.dt,
                "baseline_dt": anomaly.baseline_dt,
                "level": anomaly.level,
                "methods": sorted(methods),
                "value": anomaly.value,
                "value_display": fmt_value(anomaly.value, metric.unit),
                "change_pct": anomaly.change_pct,
                "change_display": f"{anomaly.change_pct:+.1%}",
                "sql": sql,
            }

    events: list[dict[str, Any]] = []
    for item in sorted(merged.values(), key=lambda row: row["dt"], reverse=True):
        metric = metrics[item["metric_id"]]
        dim = pick_dimension(metric)
        attribution = (
            attribute_dimension(
                con,
                metric,
                dim,
                item["dt"],
                item["baseline_dt"],
                history,
                top_n=1,
                filters=filters,
            )
            if dim
            else None
        )
        top = attribution.rows[0] if attribution and attribution.rows else None
        dim_label = DIM_LABELS.get(dim, dim) if dim else ""
        if top:
            share = f"，贡献 {top.contribution:.0%}" if top.contribution is not None else ""
            item["attribution"] = {
                "dim": dim,
                "dim_label": dim_label,
                "dim_value": top.dim_value,
                "delta": top.delta,
                "delta_display": fmt_value(top.delta, metric.unit),
                "contribution": top.contribution,
                "baseline_dt": attribution.baseline_dt,
            }
            item["brief"] = (
                f"{item['dt']} {item['metric_name']} {item['value_display']}"
                f"（{item['change_display']}）；主要变化来自 "
                f"{dim_label}={top.dim_value}（{fmt_value(top.delta, metric.unit)}{share}）"
            )
        else:
            item["attribution"] = None
            item["brief"] = (
                f"{item['dt']} {item['metric_name']} {item['value_display']}"
                f"（{item['change_display']}）；该指标没有可下钻维度，无法拆解"
            )
        events.append(item)

    limit = int(spec.get("top", 5))
    return {
        "title": spec.get("title", "异常告警"),
        "available": True,
        "window": {"start": start, "end": end, "history_days": history},
        "scanned_metrics": metric_ids,
        "count": len(events),
        "events": events[:limit],
        "note": "判定：日环比跌幅>20%（规则）或同星期中位数基线偏离>3.5×MAD（统计）；按指标×日期去重，只展示区间内信号",
    }


@lru_cache(maxsize=8)
def _predictor(lake: str, feature_days: int, label_days: int, top_ratio: float) -> HitPredictor:
    """看板进程内复用同一个预测器：训练一次，切标签页不重复训练。"""
    return HitPredictor(lake, feature_days=feature_days, label_days=label_days, top_ratio=top_ratio)


def _prediction_block(
    lake: str | Path,
    spec: dict[str, Any],
    start: str,
    end: str,
    top_n_default: int = 10,
) -> dict[str, Any]:
    """新剧预测榜：预测概率 + 已过标签窗口剧集的实际结果对照。"""
    title = spec.get("title", "新剧预测榜")
    feature_days = int(spec.get("feature_days", 3))
    label_days = int(spec.get("label_days", 7))
    top_ratio = float(spec.get("top_ratio", 0.1))
    top_n = int(spec.get("top_n", top_n_default))
    # 预测榜用自己的观察窗口：区间选择器只有 7/14/30 天，
    # 若按 7 天取候选，所有剧都没走完标签期，"实际结果"整列只能是待验证
    recent_days = int(spec.get("recent_days", 30))
    pred_start = (date.fromisoformat(end) - timedelta(days=recent_days - 1)).isoformat()
    exclude_censored = bool(spec.get("exclude_censored", True))

    predictor = _predictor(str(Path(lake).resolve()), feature_days, label_days, top_ratio)
    try:
        candidates, _meta = predictor.predict(pred_start, end, top_n=None)
        summary = predictor.summary()
        training = predictor.training_frame()
    except PredictorNotReady as exc:
        return {"available": False, "title": title, "reason": str(exc)}
    except Exception as exc:  # 预测失败不能让整个看板 500
        return {"available": False, "title": title, "reason": f"{type(exc).__name__}: {exc}"}

    # "最近上线"只保留窗口内新进入观察期的剧：数据窗口起点就存在的存量剧
    # 首页表现反映的是历史热度，排在预测榜首没有业务意义
    censored_cut = 0
    if exclude_censored and not training.empty:
        floor = pd.Timestamp(training["first_dt"].min())
        kept = [row for row in candidates if pd.Timestamp(row["first_dt"]) > floor]
        censored_cut = len(candidates) - len(kept)
        candidates = kept

    known = {
        int(row.drama_id): {"label_play": float(row.label_play), "label": int(row.label)}
        for row in training.itertuples()
        if getattr(row, "label_play", None) is not None
    }
    for row in candidates:
        info = known.get(row["drama_id"])
        row["actual_known"] = info is not None
        row["actual_hit"] = bool(info["label"]) if info else None
        row["actual_play"] = float(info["label_play"]) if info else None

    verified = sorted(
        (row for row in candidates if row["actual_known"]), key=lambda r: -r["probability"]
    )
    top_k = max(1, round(len(verified) * top_ratio)) if verified else 0
    hits = sum(1 for row in verified[:top_k] if row["actual_hit"])
    base_rate = (
        sum(1 for row in verified if row["actual_hit"]) / len(verified) if verified else None
    )

    rows = candidates[:top_n]
    for row in rows:
        row["probability_display"] = fmt_value(row["probability"], "ratio")
        if row["actual_known"]:
            row["actual_display"] = "爆款" if row["actual_hit"] else "未爆"
        else:
            row["actual_display"] = "待验证"

    return {
        "available": True,
        "title": title,
        "candidates": len(candidates),
        "censored_cut": censored_cut,
        "window": {"start": pred_start, "end": end, "days": recent_days},
        "rows": rows,
        "verified": {
            "n": len(verified),
            "top_k": top_k,
            "hits": hits,
            "precision": hits / top_k if top_k else None,
            "base_rate": base_rate,
            "note": "只统计已有完整标签窗口的剧；待验证样本不计入",
        },
        "model": {
            "auc": summary.get("auc"),
            "ap": summary.get("ap"),
            "precision_at_k": summary.get("precision_at_k"),
            "baseline_precision": summary.get("baseline_precision"),
            "threshold": summary.get("threshold"),
            "feature_window": summary.get("feature_window"),
            "label_window": summary.get("label_window"),
            "train_rows": summary.get("train_rows"),
            "train_positives": summary.get("train_positives"),
            "cold_start": summary.get("cold_start"),
            "caveat": summary.get("caveat"),
        },
    }


def build_dashboard(
    key: str,
    start: str,
    end: str,
    con: Any,
    metrics: dict[str, Metric],
    config: list[dict[str, Any]] | None = None,
    lake: str | Path | None = None,
    filters: dict[str, Any] | None = None,
) -> dict[str, Any]:
    dashboards = config or load_config()
    spec = next((d for d in dashboards if d["key"] == key), None)
    if spec is None:
        raise KeyError(f"未知看板：{key}")

    days = (date.fromisoformat(end) - date.fromisoformat(start)).days + 1
    prediction = None
    # 行级隔离令牌只看渠道切片：预测榜需要全站训练集，直接不展示，避免越权推断
    if lake is not None and spec.get("prediction") and not filters:
        prediction = _prediction_block(lake, spec["prediction"], start, end)

    return {
        "key": key,
        "title": spec["title"],
        "subtitle": spec.get("subtitle", ""),
        "start": start,
        "end": end,
        "days": days,
        "alerts": _alert_block(con, metrics, spec["alerts"], start, end, filters=filters)
        if spec.get("alerts")
        else None,
        "kpis": [
            _kpi(con, metrics[item["metric"]], start, end, days, item, filters=filters)
            for item in spec.get("kpis", [])
        ],
        "trends": [
            _trend(
                con,
                metrics[item["metric"]],
                start,
                end,
                days,
                str(item.get("title", "")),
                filters=filters,
            )
            for item in spec.get("trends", [])
        ],
        "tables": [
            _table(con, metrics, item, start, end, days, filters=filters, lake=lake)
            for item in spec.get("tables", [])
        ],
        "prediction": prediction,
    }
