"""命令行问答入口。

    python -m agent.cli --lake data/lake "最近7天各渠道的完播率"
    python -m agent.cli --lake data/lake --json "上周的日活是多少"

输出刻意区分"结论 / 口径 / 图表 / SQL 溯源"四段：用户看结论，分析师看 SQL，
面试官看的是这个链路能不能被审计。
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

from agent.graph import AnalysisAgent

JSON_KEYS = (
    "question",
    "trace_id",
    "route",
    "route_reason",
    "confidence",
    "metric_id",
    "metric_name",
    "answer",
    "sql",
    "columns",
    "row_count",
    "unit",
    "rows",
    "chart",
    "critic",
    "errors",
    "slots",
    "prediction",
    "anomalies",
    "forecast",
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="红果短剧数据分析智能体")
    parser.add_argument("question", nargs="+", help="自然语言问题")
    parser.add_argument("--lake", default="data/lake")
    parser.add_argument("--today", default=None, help="数据截止日，默认取数据湖最新分区")
    parser.add_argument("--json", action="store_true", dest="as_json", help="输出完整 JSON")
    parser.add_argument("--no-llm", action="store_true", help="禁用模型，只走确定性路径")
    args = parser.parse_args(argv)

    question = " ".join(args.question)
    agent = AnalysisAgent(lake=args.lake, today=args.today, use_llm=not args.no_llm)
    try:
        state = agent.ask(question)
    finally:
        agent.close()

    if args.as_json:
        payload: dict[str, Any] = {k: state.get(k) for k in JSON_KEYS}
        print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))
        return 0

    print(f"问：{question}")
    print(
        f"路由：{state.get('route')}（{state.get('route_reason')}）｜置信度 {state.get('confidence')}"
    )
    print()
    print(state.get("answer", "（无答案）"))
    print()
    chart = state.get("chart") or {}
    if chart.get("chart_type") and chart.get("chart_type") != "none":
        print(f"图表：{chart.get('chart_type')}｜{chart.get('reason')}")
    if state.get("sql"):
        print("SQL 溯源：")
        print(state["sql"])
    print(f"trace_id：{state.get('trace_id')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
