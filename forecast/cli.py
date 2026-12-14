"""趋势预测命令行。

python -m forecast.cli --lake data/lake --metric growth_dau --horizon 7
python -m forecast.cli --lake data/lake --metric content_play_cnt --horizon 14 --json
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from anomaly.cli import _latest_date
from anomaly.detect import load_series
from forecast.model import forecast_series
from semantic.cli import _connect
from semantic.format import fmt_value
from semantic.renderer import load_metrics

HISTORY_DAYS = 90


def run(lake: str | Path, metric_id: str, horizon: int) -> dict[str, Any]:
    metrics = load_metrics()
    if metric_id not in metrics:
        raise ValueError(f"未知指标：{metric_id}")
    con = _connect(Path(lake))
    try:
        end = _latest_date(con)
        start = (date.fromisoformat(end) - timedelta(days=HISTORY_DAYS - 1)).isoformat()
        points = load_series(con, metrics[metric_id], start, end, HISTORY_DAYS)
    finally:
        con.close()
    result = forecast_series(metrics[metric_id], points, horizon)
    return asdict(result)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="大盘指标趋势预测")
    parser.add_argument("--lake", default="data/lake")
    parser.add_argument("--metric", default="growth_dau")
    parser.add_argument("--horizon", type=int, default=7)
    parser.add_argument("--json", action="store_true", dest="as_json")
    args = parser.parse_args(argv)

    try:
        report = run(args.lake, args.metric, args.horizon)
    except ValueError as exc:
        print(exc)
        return 2

    if args.as_json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if not report["reason"] else 1

    if report["reason"]:
        print(f"不预测：{report['reason']}")
        return 1
    unit = report["unit"]
    print(
        f"{report['metric_name']}：{report['history_start']} ~ {report['history_end']}"
        f"（{report['history_end']} 起未来 {report['horizon']} 天）"
    )
    print(f"模型：{report['model']}")
    if report["mape"] is not None:
        print(
            f"滚动回测：{report['folds']} 折、{report['backtest_horizon']} 天步长，"
            f"MAPE {report['mape']:.1%}"
        )
    for point in report["points"]:
        print(
            f"  {point['dt']}  {fmt_value(point['value'], unit)}"
            f"（80% 区间 {fmt_value(point['lo80'], unit)} ~ {fmt_value(point['hi80'], unit)}"
            f"，95% 区间 {fmt_value(point['lo95'], unit)} ~ {fmt_value(point['hi95'], unit)}）"
        )
    print("提示：点预测基于历史趋势与周内节律，不含运营动作/新剧上线等外生事件。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
