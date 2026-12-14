"""报告数据组装：复用看板、异常、预测三块已有能力，不另写取数逻辑。

报告里的每个数字都来自语义层（与工作台、看板同源），结论文案由规则拼装：
"结论必须挂数字"是硬约束——没有数据支撑的句子宁可写"本期无异常（0 条）"。
"""

from __future__ import annotations

from dataclasses import asdict
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import pandas as pd

from anomaly.detect import load_series
from dashboards.service import build_dashboard, load_config
from forecast.model import forecast_series
from semantic.format import fmt_value
from semantic.renderer import Metric, load_metrics

FORECAST_HISTORY_DAYS = 90
FORECAST_HORIZON = 7


def latest_dt(con: Any, fallback: str) -> str:
    for table in ("ads_growth_daily", "ads_content_drama_daily"):
        try:
            row = con.execute(f"SELECT max(dt) FROM {table}").fetchone()
        except Exception:
            continue
        if row and row[0] is not None:
            value = row[0]
            return value.isoformat() if hasattr(value, "isoformat") else str(value)[:10]
    return fallback


def _delta(current: Any, previous: Any) -> float | None:
    if current is None or previous is None or float(previous) == 0:
        return None
    return (float(current) - float(previous)) / abs(float(previous))


def _kpis(overview: dict[str, Any], previous: dict[str, Any]) -> list[dict[str, Any]]:
    before = {item["metric_id"]: item for item in previous.get("kpis", [])}
    rows: list[dict[str, Any]] = []
    for item in overview.get("kpis", []):
        prev = before.get(item["metric_id"]) or {}
        delta = _delta(item.get("value"), prev.get("value"))
        rows.append(
            {
                "metric_id": item["metric_id"],
                "name": item["name"],
                "value": item.get("value"),
                "display": item.get("display") or "—",
                "unit": item.get("unit", ""),
                "previous_display": prev.get("display") or "—",
                "delta_pct": delta,
                "delta_display": f"{delta:+.1%}" if delta is not None else "无可比期",
                "mode_label": item.get("mode_label", ""),
                "as_of": item.get("as_of"),
                "footnote": item.get("footnote", ""),
            }
        )
    return rows


def _quality(lake: str | Path) -> dict[str, Any]:
    path = Path(lake) / "quality" / "dq_result" / "part-0.parquet"
    if not path.exists():
        return {"available": False, "reason": "未找到质量门禁结果，报告按未校验数据生成"}
    frame = pd.read_parquet(path)
    if frame.empty:
        return {"available": False, "reason": "质量门禁结果为空表"}
    failed = frame[~frame["passed"].astype(bool)]
    return {
        "available": True,
        "passed": int(frame["passed"].astype(bool).sum()),
        "total": len(frame),
        "failed": failed[["rule_id", "table", "desc", "observed", "bound"]]
        .head(5)
        .to_dict("records"),
    }


def _forecast(con: Any, metrics: dict[str, Metric], end: str) -> dict[str, Any]:
    metric = metrics["growth_dau"]
    start = (date.fromisoformat(end) - timedelta(days=FORECAST_HISTORY_DAYS - 1)).isoformat()
    try:
        points = load_series(con, metric, start, end, FORECAST_HISTORY_DAYS)
        result = forecast_series(metric, points, FORECAST_HORIZON)
    except Exception as exc:  # 预测失败不能让报告整体失败
        return {"available": False, "reason": f"{type(exc).__name__}: {exc}"}
    payload = asdict(result)
    payload["available"] = result.available
    return payload


def _delta_phrase(item: dict[str, Any]) -> str:
    if item.get("delta_pct") is None:
        return "上一周期无数据，不计算环比"
    return f"较上一周期 {item['delta_display']}"


def _conclusions(
    kpis: list[dict[str, Any]],
    content: dict[str, Any],
    alerts: dict[str, Any],
    forecast: dict[str, Any],
    quality: dict[str, Any],
) -> list[dict[str, str]]:
    by_id = {item["metric_id"]: item for item in kpis}
    out: list[dict[str, str]] = []

    dau = by_id.get("growth_dau")
    if dau and dau["value"] is not None:
        out.append(
            {
                "kind": "规模",
                "text": f"期末 DAU {dau['display']}，{_delta_phrase(dau)}。",
            }
        )
    else:
        out.append({"kind": "规模", "text": "DAU 最新值缺失（0 条分区），本期无法给出规模结论。"})

    revenue = by_id.get("mon_revenue")
    pay = by_id.get("mon_pay_rate")
    if revenue and revenue["value"] is not None:
        parts = [f"区间收入 {revenue['display']}，{_delta_phrase(revenue)}"]
        if pay and pay["value"] is not None:
            if pay.get("delta_pct") is None:
                parts.append(f"付费率 {pay['display']}（上一周期无数据）")
            else:
                parts.append(
                    f"付费率 {pay['display']}（上期 {pay['previous_display']}，"
                    f"{pay['delta_display']}）"
                )
        out.append({"kind": "变现", "text": "；".join(parts) + "。"})

    tables = content.get("tables") or []
    play_kpi = by_id.get("content_play_cnt")
    if tables and tables[0].get("rows"):
        top = tables[0]["rows"][0]
        play = top.get("content_play_cnt")
        share = None
        if play is not None and play_kpi and play_kpi["value"]:
            share = float(play) / float(play_kpi["value"])
        finish = top.get("content_finish_rate")
        finish_text = f"，完播率 {fmt_value(finish, 'ratio')}" if finish is not None else ""
        share_text = f"，占区间总播放 {share:.1%}" if share is not None else ""
        out.append(
            {
                "kind": "内容",
                "text": f"播放最高的剧集为 {top.get('drama_id')}，播放 {fmt_value(play, 'cnt')}"
                f"{share_text}{finish_text}。",
            }
        )

    count = int(alerts.get("count", 0))
    if count:
        first = alerts["events"][0]
        out.append(
            {
                "kind": "异常",
                "text": f"区间内 {count} 条异常信号；最近一条：{first['brief']}"
                f"（判定：{'；'.join(first['methods'])}）。",
            }
        )
    else:
        out.append(
            {
                "kind": "异常",
                "text": "区间内 0 条异常信号（阈值：日环比跌幅 >20%、周内基线偏离 >3.5×MAD）。",
            }
        )

    if forecast.get("available"):
        points = forecast.get("points") or []
        first, last = points[0], points[-1]
        out.append(
            {
                "kind": "预测",
                "text": f"未来 {forecast['horizon']} 天 DAU 点预测 "
                f"{fmt_value(first['value'], 'cnt')} ~ {fmt_value(last['value'], 'cnt')}，"
                f"80% 区间 {fmt_value(first['lo80'], 'cnt')} ~ "
                f"{fmt_value(last['hi80'], 'cnt')}，回测 MAPE "
                f"{forecast['mape']:.1%}（{forecast['folds']} 折）。"
                if forecast.get("mape") is not None
                else f"未来 {forecast['horizon']} 天 DAU 点预测 "
                f"{fmt_value(first['value'], 'cnt')} ~ {fmt_value(last['value'], 'cnt')}。",
            }
        )
    else:
        out.append(
            {
                "kind": "预测",
                "text": f"预测未启用：{forecast.get('reason', '样本不足')}，本期不给出外推数字。",
            }
        )

    if quality.get("available"):
        failed = len(quality["failed"])
        tail = f"，失败项见附录前 {failed} 条" if failed else ""
        out.append(
            {
                "kind": "质量",
                "text": f"数据质量门禁 {quality['passed']}/{quality['total']} 条规则通过，"
                f"{failed} 条失败{tail}。",
            }
        )
    else:
        out.append(
            {
                "kind": "质量",
                "text": f"数据质量：0 条质量规则结果（{quality.get('reason', '未校验')}），"
                "本报告按未校验数据生成。",
            }
        )
    return out


def build_report(
    con: Any,
    lake: str | Path,
    start: str,
    end: str,
    metrics: dict[str, Metric] | None = None,
    config: list[dict[str, Any]] | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    metrics = metrics or load_metrics()
    config = config or load_config()
    days = (date.fromisoformat(end) - date.fromisoformat(start)).days + 1
    prev_end = date.fromisoformat(start) - timedelta(days=1)
    prev_start = prev_end - timedelta(days=days - 1)

    # 报告只要 KPI/趋势/拆解，告警单独从大盘取一次；上一周期不需要告警和预测
    quiet = [{**item, "alerts": None, "prediction": None} for item in config]
    overview = build_dashboard("overview", start, end, con, metrics, config)
    content = build_dashboard("content", start, end, con, metrics, quiet)
    previous = build_dashboard(
        "overview", prev_start.isoformat(), prev_end.isoformat(), con, metrics, quiet
    )

    kpis = _kpis(overview, previous)
    charts = [
        {
            "key": f"trend_{index}",
            "title": trend["title"],
            "unit": trend["unit"],
            "points": [
                {"dt": row.get("dt"), "value": row.get("value")}
                for row in trend.get("rows", [])
                if row.get("value") is not None
            ],
        }
        for index, trend in enumerate(
            (overview.get("trends") or []) + (content.get("trends") or [])[:1]
        )
    ]
    tables = [
        {
            "title": table["title"],
            "dim": table["dim"],
            "dim_label": table["dim_label"],
            "columns": table["columns"],
            "rows": table["rows"][:5],
        }
        for table in (overview.get("tables") or []) + (content.get("tables") or [])
    ]
    alerts = overview.get("alerts") or {"count": 0, "events": [], "note": ""}
    forecast = _forecast(con, metrics, end)
    quality = _quality(lake)

    return {
        "meta": {
            "title": f"{start} ~ {end} 运营复盘报告",
            "start": start,
            "end": end,
            "days": days,
            "previous": {"start": prev_start.isoformat(), "end": prev_end.isoformat()},
            "data_as_of": latest_dt(con, end),
            "generated_at": (now or datetime.now()).strftime("%Y-%m-%d %H:%M"),
            "lake": str(lake),
            "metric_count": len(metrics),
        },
        "conclusions": _conclusions(kpis, content, alerts, forecast, quality),
        "kpis": kpis,
        "charts": charts,
        "alerts": alerts,
        "forecast": forecast,
        "tables": tables,
        "quality": quality,
    }
