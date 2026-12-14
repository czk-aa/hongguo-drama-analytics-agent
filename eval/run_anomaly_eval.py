"""异常检测注入式评估：召回率、注入精度与日均误报。

真实数据湖里的异常很少，只跑一遍检测得到的是"报了几条"，回答不了"漏了几条"。
这里在真实序列上按已知位置、已知幅度注入异常，再看检测器能否按日期命中；
同时在未注入的干净序列上统计误报。两个数字一起，才说明检测器能不能用。

    python -m eval.run_anomaly_eval --lake data/lake
    python -m eval.run_anomaly_eval --lake data/lake --rounds 5 --json
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta
from itertools import pairwise
from pathlib import Path
from typing import Any

from anomaly.cli import DEFAULT_METRICS, _latest_date
from anomaly.detect import MIN_HISTORY, Anomaly, Point, detect_series, load_series
from semantic.cli import _connect
from semantic.renderer import Metric, load_metrics

THRESHOLDS = {"recall": 0.90, "fp_per_day": 2.0}
INJECTIONS_PER_ROUND = 2
DROP_PCT = 0.30
SPIKE_PCT = 0.40
MIN_GAP = 2


@dataclass
class MetricEval:
    """单指标评估结果：注入、命中、漏检、回响与误报分开记。"""

    metric_id: str
    days: int = 0
    injected: int = 0
    drops: int = 0
    spikes: int = 0
    hits: int = 0
    rule_hits: int = 0
    stat_hits: int = 0
    echoes: int = 0
    spurious: int = 0
    misses: list[str] = field(default_factory=list)
    clean: list[str] = field(default_factory=list)
    skipped: str = ""


def _shift(dt: date, delta: int) -> str:
    return (dt + timedelta(days=delta)).isoformat()


def _inject(points: list[Point], positions: list[int], factors: list[float]) -> list[Point]:
    values = [point.value for point in points]
    for index, factor in zip(positions, factors, strict=True):
        values[index] = values[index] * factor
    return [Point(dt=point.dt, value=value) for point, value in zip(points, values, strict=True)]


def _eligible(points: list[Point], blocked: set[str]) -> list[int]:
    """可注入位置：要有 14 天历史，且前后各留 1 天避开已有异常（回响日不干扰）。"""
    return [
        index
        for index in range(MIN_HISTORY, len(points))
        if all(_shift(points[index].dt, delta) not in blocked for delta in (-1, 0, 1))
    ]


def _sample_positions(eligible: list[int], count: int, rng: random.Random) -> list[int]:
    for _ in range(50):
        picked = sorted(rng.sample(eligible, count))
        if all(later - earlier >= MIN_GAP for earlier, later in pairwise(picked)):
            return picked
    return []


def evaluate_metric(
    metric: Metric,
    points: list[Point],
    rounds: int = 5,
    seed: int = 42,
    drop: float = DROP_PCT,
    spike: float = SPIKE_PCT,
    mad_k: float = 3.5,
) -> MetricEval:
    result = MetricEval(metric_id=metric.metric_id, days=len(points))
    needed = MIN_HISTORY + INJECTIONS_PER_ROUND * MIN_GAP
    if len(points) < needed:
        result.skipped = f"序列仅 {len(points)} 天，注入至少需要 {needed} 天"
        return result

    clean = detect_series(metric, points, mad_k=mad_k)
    result.clean = sorted({anomaly.dt for anomaly in clean})
    blocked: set[str] = set()
    for dt in result.clean:
        day = date.fromisoformat(dt)
        blocked.update(_shift(day, delta) for delta in (-1, 0, 1))

    eligible = _eligible(points, blocked)
    if len(eligible) < INJECTIONS_PER_ROUND * MIN_GAP:
        result.skipped = "可用注入位置不足（已有异常日前后各留 1 天）"
        return result

    rng = random.Random(seed)
    injected_days: set[str] = set()
    for round_index in range(rounds):
        positions = _sample_positions(eligible, INJECTIONS_PER_ROUND, rng)
        if not positions:
            continue
        factors = [
            1 - drop if (round_index + offset) % 2 == 0 else 1 + spike
            for offset in range(len(positions))
        ]
        injected = _inject(points, positions, factors)
        by_day: dict[str, list[Anomaly]] = {}
        for anomaly in detect_series(metric, injected, mad_k=mad_k):
            by_day.setdefault(anomaly.dt, []).append(anomaly)
        # 注入次日会因"回弹/回落"被动触发，属于注入副作用，单独计数不算误报
        echo_days = {_shift(injected[index].dt, 1) for index in positions}

        for index, factor in zip(positions, factors, strict=True):
            dt = injected[index].dt.isoformat()
            injected_days.add(dt)
            result.injected += 1
            result.drops += int(factor < 1)
            result.spikes += int(factor > 1)
            levels = {anomaly.level for anomaly in by_day.get(dt, [])}
            if not levels:
                kind = "下跌" if factor < 1 else "上涨"
                result.misses.append(f"{dt} {metric.metric_id} {kind}{abs(factor - 1):.0%}")
                continue
            result.hits += 1
            result.rule_hits += int("rule" in levels)
            result.stat_hits += int("stat" in levels)

        for dt in by_day:
            if dt in echo_days:
                result.echoes += 1
            elif dt not in injected_days and dt not in result.clean:
                result.spurious += 1
    return result


def summarize(results: list[MetricEval]) -> dict[str, Any]:
    used = [item for item in results if not item.skipped]
    days = max((item.days for item in used), default=0)
    injected = sum(item.injected for item in used)
    hits = sum(item.hits for item in used)
    spurious = sum(item.spurious for item in used)
    clean_total = sum(len(item.clean) for item in used)
    recall = hits / injected if injected else 0.0
    precision = hits / (hits + spurious) if hits + spurious else 1.0
    fp_per_day = clean_total / days if days else 0.0
    passed = (
        bool(used)
        and injected > 0
        and recall >= THRESHOLDS["recall"]
        and fp_per_day <= THRESHOLDS["fp_per_day"]
    )
    return {
        "metrics": len(used),
        "skipped": [item.metric_id for item in results if item.skipped],
        "days": days,
        "injected": injected,
        "drops": sum(item.drops for item in used),
        "spikes": sum(item.spikes for item in used),
        "hits": hits,
        "rule_hits": sum(item.rule_hits for item in used),
        "stat_hits": sum(item.stat_hits for item in used),
        "echoes": sum(item.echoes for item in used),
        "spurious": spurious,
        "clean": clean_total,
        "clean_days": sorted({dt for item in used for dt in item.clean}),
        "recall": recall,
        "precision": precision,
        "fp_per_day": fp_per_day,
        "misses": [miss for item in used for miss in item.misses],
        "passed": passed,
    }


def _print_report(summary: dict[str, Any]) -> None:
    print(
        f"注入式评估：{summary['metrics']} 个指标，窗口 {summary['days']} 天，"
        f"每轮注入 {INJECTIONS_PER_ROUND} 处（下跌 {DROP_PCT:.0%} / 上涨 {SPIKE_PCT:.0%}）"
    )
    if summary["skipped"]:
        print(f"跳过：{', '.join(summary['skipped'])}")
    if not summary["injected"]:
        print("没有可注入的序列，评估不成立。")
        return
    print(
        f"注入 {summary['injected']} 处（下跌 {summary['drops']} / 上涨 {summary['spikes']}），"
        f"命中 {summary['hits']} 处"
    )
    print(
        f"召回率：{summary['hits']}/{summary['injected']} = {summary['recall']:.1%}"
        f"（目标 ≥{THRESHOLDS['recall']:.0%}）"
    )
    print(
        f"分层命中：规则层 {summary['rule_hits']} 次、统计层 {summary['stat_hits']} 次"
        "（同一天可同时命中两层）"
    )
    print(
        f"注入序列精度：{summary['hits']}/{summary['hits'] + summary['spurious']}"
        f" = {summary['precision']:.1%}（回响日 {summary['echoes']} 条已单列，不计误报）"
    )
    print(
        f"干净序列：{summary['days']} 天累计检出 {summary['clean']} 条，"
        f"日均误报 {summary['fp_per_day']:.2f}（目标 ≤{THRESHOLDS['fp_per_day']:.0f}）"
    )
    if summary["clean_days"]:
        print(f"干净序列检出日：{', '.join(summary['clean_days'])}（真实信号，非注入）")
    if summary["misses"]:
        print("漏检明细：")
        for miss in summary["misses"]:
            print(f"  - {miss}")
    print(f"结论：{'通过' if summary['passed'] else '未通过'}")


def run(
    lake: str | Path,
    days: int = 30,
    rounds: int = 5,
    seed: int = 42,
    metric_ids: list[str] | None = None,
    mad_k: float = 3.5,
) -> tuple[list[MetricEval], dict[str, Any]]:
    metrics = load_metrics()
    ids = metric_ids or list(DEFAULT_METRICS)
    unknown = [metric_id for metric_id in ids if metric_id not in metrics]
    if unknown:
        raise ValueError(f"未知指标：{unknown}")

    con = _connect(Path(lake))
    try:
        end = _latest_date(con)
        start = (date.fromisoformat(end) - timedelta(days=days - 1)).isoformat()
        results = [
            evaluate_metric(
                metrics[metric_id],
                load_series(con, metrics[metric_id], start, end, days),
                rounds=rounds,
                seed=seed,
                mad_k=mad_k,
            )
            for metric_id in ids
        ]
    finally:
        con.close()
    return results, summarize(results)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="异常检测注入式评估")
    parser.add_argument("--lake", default="data/lake")
    parser.add_argument("--days", type=int, default=30)
    parser.add_argument("--rounds", type=int, default=5)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--metric", action="append", default=None, help="可多次指定，默认核心 6 个")
    parser.add_argument("--mad-k", type=float, default=3.5, help="统计层 MAD 倍数，仅做消融时调大")
    parser.add_argument("--json", action="store_true", dest="as_json")
    parser.add_argument("--out", default=None, help="把完整报告写入 JSON 文件")
    args = parser.parse_args(argv)

    results, summary = run(
        args.lake, args.days, args.rounds, args.seed, args.metric, mad_k=args.mad_k
    )
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(
            json.dumps(
                {"summary": summary, "metrics": [asdict(item) for item in results]},
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
    if args.as_json:
        print(
            json.dumps(
                {"summary": summary, "metrics": [asdict(item) for item in results]},
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        _print_report(summary)
    return 0 if summary["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
