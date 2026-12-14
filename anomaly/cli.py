"""异常检测与归因命令行。

python -m anomaly.cli --lake data/lake
python -m anomaly.cli --lake data/lake --metric content_play_cnt --days 14
python -m anomaly.cli --lake data/lake --json
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Any

from anomaly.attribute import attribute, pick_dimension
from anomaly.detect import MAD_K, RULE_DROP, Anomaly, scan
from semantic.cli import _connect
from semantic.format import DIM_LABELS, fmt_value
from semantic.renderer import Metric, load_metrics

DEFAULT_METRICS = [
    "content_play_cnt",
    "content_finish_rate",
    "growth_dau",
    "growth_new_user_cnt",
    "mon_revenue",
    "mon_pay_rate",
]


def _latest_date(con: Any) -> str:
    row = con.execute("SELECT max(dt) FROM ads_content_drama_daily").fetchone()
    if not row or row[0] is None:
        raise RuntimeError("ADS 层无数据，请先执行 transform --layer all")
    value = row[0]
    return value.isoformat() if hasattr(value, "isoformat") else str(value)[:10]


def _build_report(
    con: Any,
    metrics: dict[str, Metric],
    anomalies: list[Anomaly],
    days: int,
    top_n: int,
) -> list[dict[str, Any]]:
    report: list[dict[str, Any]] = []
    for anomaly in anomalies:
        metric = metrics[anomaly.metric_id]
        dim = pick_dimension(metric)
        attribution = (
            attribute(
                con,
                metric,
                dim,
                anomaly.dt,
                anomaly.baseline_dt,
                days,
                top_n=top_n,
            )
            if dim
            else None
        )
        report.append(
            {
                "anomaly": asdict(anomaly),
                "unit": metric.unit,
                "attribution": asdict(attribution) if attribution else None,
            }
        )
    return report


def _print_human(items: list[dict[str, Any]], start: str, end: str, days: int) -> None:
    print(f"异常扫描：{start} ~ {end}（{days} 天）")
    if not items:
        print("未发现异常：环比跌幅未超过阈值，周内基线偏离未超过 3.5×MAD。")
        return
    print(f"共发现 {len(items)} 条异常信号：")
    for item in items:
        anomaly = item["anomaly"]
        unit = item["unit"]
        arrow = "↓" if anomaly["change_pct"] < 0 else "↑"
        print(
            f"\n[{anomaly['level']}] {anomaly['dt']} {anomaly['metric_name']} "
            f"{fmt_value(anomaly['value'], unit)}（{arrow} {anomaly['change_pct']:+.1%}）"
        )
        print(f"  判定：{anomaly['method']}；基线 {fmt_value(anomaly['baseline'], unit)}")
        attribution = item["attribution"]
        if not attribution:
            print("  归因：该指标没有可下钻维度，无法拆解")
            continue
        print(
            f"  归因（{DIM_LABELS.get(attribution['dim'], attribution['dim'])}"
            f"，对比基线日 {attribution['baseline_dt']}，{attribution['note']}）："
        )
        for row in attribution["rows"][:3]:
            share = f"{row['contribution']:.1%}" if row["contribution"] is not None else "—"
            print(
                f"    {row['dim_value']}：{fmt_value(row['value'], unit)}"
                f"（变化 {fmt_value(row['delta'], unit)}，贡献 {share}）"
            )
    print("\n提示：贡献度是拆解不是因果，异常结论需结合投放/运营动作核对。")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="指标异常检测与维度归因")
    parser.add_argument("--lake", default="data/lake")
    parser.add_argument("--days", type=int, default=30)
    parser.add_argument("--metric", action="append", default=None, help="可多次指定，默认核心 6 个")
    parser.add_argument("--top", type=int, default=3)
    parser.add_argument("--rule-drop", type=float, default=RULE_DROP)
    parser.add_argument("--mad-k", type=float, default=MAD_K)
    parser.add_argument("--json", action="store_true", dest="as_json")
    args = parser.parse_args(argv)

    metrics = load_metrics()
    metric_ids = args.metric or DEFAULT_METRICS
    unknown = [m for m in metric_ids if m not in metrics]
    if unknown:
        print(f"未知指标：{unknown}")
        return 2

    con = _connect(Path(args.lake))
    try:
        end = _latest_date(con)
        start = _date_minus(end, args.days - 1)
        anomalies = scan(
            con,
            metrics,
            metric_ids,
            start,
            end,
            args.days,
            rule_drop=args.rule_drop,
            mad_k=args.mad_k,
        )
        report = _build_report(con, metrics, anomalies, args.days, args.top)
    finally:
        con.close()

    if args.as_json:
        print(json.dumps(report, ensure_ascii=False, indent=2, default=str))
        return 0
    _print_human(report, start, end, args.days)
    return 0


def _date_minus(end: str, offset: int) -> str:
    from datetime import date, timedelta

    return (date.fromisoformat(end) - timedelta(days=offset)).isoformat()


if __name__ == "__main__":
    sys.exit(main())
