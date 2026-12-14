"""Golden Set 评测：EX / 答案准确率 / 图表合法率 / 拒答质量。

    python -m eval.run_eval --lake data/lake
    python -m eval.run_eval --lake data/lake --out eval/reports/m3.json

为什么评测要进仓库：每次改 prompt、改路由规则、改指标口径，都跑一遍同一份题，
拿到的才是"从基线到当前"的对比数字，而不是一句"准确率 90%"。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import yaml

from agent.graph import AnalysisAgent

GOLDEN_PATH = Path(__file__).resolve().parent / "golden_set.yaml"
FABRICATED_NUMBER_RE = re.compile(r"\d+(?:\.\d+)?%")

THRESHOLDS = {"ex": 0.85, "chart": 0.90, "refusal": 0.95}


@dataclass
class CaseResult:
    id: str
    question: str
    category: str
    expected_route: str
    actual_route: str
    expected_metric: str | None
    actual_metric: str | None
    ex: bool = False
    answer_ok: bool = False
    chart_ok: bool = False
    refusal_ok: bool = False
    chart_type: str = ""
    skipped: bool = False
    reason: str = ""


def load_golden(path: str | Path = GOLDEN_PATH) -> dict[str, Any]:
    doc = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    cases = doc.get("cases") or []
    if not cases:
        raise ValueError(f"{path} 里没有 cases")
    return doc


def _history_days(agent: AnalysisAgent) -> int:
    """数据湖里大盘日序列的长度，用于判断预测类用例是否具备样本。"""
    try:
        row = agent.con.execute("SELECT count(DISTINCT dt) FROM ads_growth_daily").fetchone()
    except Exception:
        return 0
    return int(row[0]) if row and row[0] is not None else 0


def evaluate_case(agent: AnalysisAgent, case: dict[str, Any]) -> CaseResult:
    expected_route = case["route"]
    expected_metric = case.get("metric_id")
    result = CaseResult(
        id=case["id"],
        question=case["question"],
        category=case.get("category", ""),
        expected_route=expected_route,
        actual_route="",
        expected_metric=expected_metric,
        actual_metric=None,
    )

    if case.get("requires_llm") and agent.llm is None:
        result.skipped = True
        result.reason = "离线模式（未配置 LLM），临时取数用例跳过"
        return result

    required_history = case.get("requires_history_days")
    if required_history:
        days = _history_days(agent)
        if days < required_history:
            result.skipped = True
            result.reason = f"历史仅 {days} 天，少于 {required_history} 天（长窗口用例跳过）"
            return result

    state = agent.ask(case["question"])
    rows = state.get("rows") or []
    answer = state.get("answer") or ""
    chart = state.get("chart") or {}
    critic = state.get("critic") or {}

    result.actual_route = state.get("route", "")
    result.actual_metric = state.get("metric_id")
    result.chart_type = chart.get("chart_type", "") or ""

    route_ok = result.actual_route == expected_route
    metric_ok = expected_metric is None or result.actual_metric == expected_metric

    if expected_route == "metric":
        result.ex = route_ok and metric_ok and bool(rows) and bool(critic.get("passed", True))
    elif expected_route == "nl2sql":
        result.ex = route_ok and bool(rows)
    elif expected_route == "rag":
        result.ex = route_ok and metric_ok and bool(answer)
    elif expected_route == "forecast":
        result.ex = route_ok and metric_ok and bool(rows) and "预测" in answer
    else:
        result.ex = route_ok

    keywords = case.get("expect_keywords") or []
    result.answer_ok = all(kw in answer for kw in keywords)

    if expected_route in {"metric", "forecast"} and rows:
        result.chart_ok = bool(chart.get("valid")) and result.chart_type not in {"", "none"}
        expect_chart = case.get("expect_chart")
        if expect_chart:
            result.chart_ok = result.chart_ok and result.chart_type == expect_chart
    elif expected_route not in {"metric", "forecast"}:
        result.chart_ok = True

    if expected_route == "unsupported":
        result.refusal_ok = result.answer_ok and not FABRICATED_NUMBER_RE.search(answer)

    if not result.ex:
        result.reason = (
            f"路由 {result.actual_route}（期望 {expected_route}），"
            f"指标 {result.actual_metric}（期望 {expected_metric}），"
            f"行数 {len(rows)}，自检 {critic.get('passed')}"
        )
    elif not result.answer_ok:
        result.reason = f"答案缺少期望关键词 {keywords}"
    return result


def run(
    agent: AnalysisAgent,
    golden: dict[str, Any],
    limit: int | None = None,
) -> dict[str, Any]:
    cases = golden["cases"][: limit or None]
    results = [evaluate_case(agent, case) for case in cases]
    evaluated = [r for r in results if not r.skipped]
    skipped = [r for r in results if r.skipped]

    def rate(hits: list[bool]) -> float:
        return round(sum(hits) / len(hits), 4) if hits else 0.0

    ex_pool = [r.ex for r in evaluated]
    answer_pool = [r.answer_ok for r in evaluated]
    chart_pool = [r.chart_ok for r in evaluated if r.expected_route in {"metric", "forecast"}]
    refusal_pool = [r.refusal_ok for r in evaluated if r.expected_route == "unsupported"]

    return {
        "total": len(results),
        "evaluated": len(evaluated),
        "skipped": len(skipped),
        "ex": {"passed": sum(ex_pool), "total": len(ex_pool), "rate": rate(ex_pool)},
        "answer_accuracy": {
            "passed": sum(answer_pool),
            "total": len(answer_pool),
            "rate": rate(answer_pool),
        },
        "chart_validity": {
            "passed": sum(chart_pool),
            "total": len(chart_pool),
            "rate": rate(chart_pool),
        },
        "refusal_quality": {
            "passed": sum(refusal_pool),
            "total": len(refusal_pool),
            "rate": rate(refusal_pool),
        },
        "failures": [asdict(r) for r in evaluated if not r.ex or not r.answer_ok][:10],
        "skipped_cases": [asdict(r) for r in skipped],
        "cases": [asdict(r) for r in results],
        "passed": (
            rate(ex_pool) >= THRESHOLDS["ex"]
            and rate(chart_pool) >= THRESHOLDS["chart"]
            and rate(refusal_pool) >= THRESHOLDS["refusal"]
        ),
    }


def render_text(report: dict[str, Any]) -> str:
    lines = [
        f"Golden Set 评测：共 {report['total']} 条，有效 {report['evaluated']} 条，"
        f"跳过 {report['skipped']} 条",
        f"EX 执行准确率：{report['ex']['passed']}/{report['ex']['total']} = "
        f"{report['ex']['rate']:.1%}（目标 ≥{THRESHOLDS['ex']:.0%}）",
        f"答案准确率：{report['answer_accuracy']['passed']}/{report['answer_accuracy']['total']} = "
        f"{report['answer_accuracy']['rate']:.1%}",
        f"图表合法率：{report['chart_validity']['passed']}/{report['chart_validity']['total']} = "
        f"{report['chart_validity']['rate']:.1%}（目标 ≥{THRESHOLDS['chart']:.0%}）",
        f"拒答质量：{report['refusal_quality']['passed']}/{report['refusal_quality']['total']} = "
        f"{report['refusal_quality']['rate']:.1%}（目标 ≥{THRESHOLDS['refusal']:.0%}）",
        f"结论：{'通过' if report['passed'] else '未达标'}",
    ]
    if report["failures"]:
        lines.append("失败用例：")
        for f in report["failures"]:
            lines.append(f"  - {f['id']} {f['question']}｜{f['reason']}")
    if report["skipped"]:
        lines.append("跳过用例：" + "、".join(f["id"] for f in report["skipped_cases"]))
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Golden Set 离线评测")
    parser.add_argument("--lake", default="data/lake")
    parser.add_argument("--today", default=None)
    parser.add_argument("--golden", default=str(GOLDEN_PATH))
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--out", default=None, help="把完整报告写入 JSON 文件")
    parser.add_argument("--no-llm", action="store_true")
    args = parser.parse_args(argv)

    golden = load_golden(args.golden)
    agent = AnalysisAgent(lake=args.lake, today=args.today, use_llm=not args.no_llm)
    try:
        report = run(agent, golden, limit=args.limit or None)
    finally:
        agent.close()

    print(render_text(report))
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"报告已写入 {out}")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
