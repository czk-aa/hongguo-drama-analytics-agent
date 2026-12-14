"""Golden Set 自检与离线评测。

结构测试防止"题面写错自己考自己"；离线评测在 7 天小型数据湖上跑，
保证路由、取数、图表、拒答四条路径都可回归、且不依赖网络。
"""

from __future__ import annotations

from pathlib import Path

from agent.chart import KNOWN_TYPES
from agent.graph import AnalysisAgent
from agent.router import ROUTES
from eval.run_eval import load_golden, run
from semantic.renderer import load_metrics


def test_golden_set_structure() -> None:
    doc = load_golden()
    cases = doc["cases"]
    assert len(cases) >= 30, "M3 要求 Golden Set 至少 30 条"
    ids = [c["id"] for c in cases]
    assert len(ids) == len(set(ids)), "用例 id 不能重复"

    metrics = load_metrics()
    for case in cases:
        assert case["route"] in ROUTES, f"{case['id']} 路由非法：{case['route']}"
        assert case["question"].strip()
        if case.get("metric_id"):
            assert case["metric_id"] in metrics, f"{case['id']} 指标不存在"
        if case.get("expect_chart"):
            assert case["expect_chart"] in KNOWN_TYPES, f"{case['id']} 图表类型非法"


def test_offline_eval_on_small_lake(e2e_lake: Path) -> None:
    agent = AnalysisAgent(lake=e2e_lake, today="2026-01-07", use_llm=False)
    try:
        report = run(agent, load_golden())
    finally:
        agent.close()

    assert report["skipped"] == 8, "6 条临时取数 + 2 条预测用例应在离线/小湖跳过"
    assert report["evaluated"] == report["total"] - 8
    assert report["ex"]["rate"] == 1.0, report["failures"]
    assert report["chart_validity"]["rate"] == 1.0, report["failures"]
    assert report["refusal_quality"]["rate"] == 1.0, report["failures"]
    assert report["passed"] is True
