"""图表选型与结果自检的单元测试。

图表部分守的是"spec 必须能被前端渲染"，自检部分守的是"错数必须被说出来"。
"""

from __future__ import annotations

from agent.chart import ChartPlan, build_chart, validate_spec
from agent.critic import review
from semantic.renderer import load_metrics

METRICS = load_metrics()


def _rows(values: list[dict]) -> tuple[list[dict], list[str]]:
    return values, list(values[0].keys())


def test_single_value_is_kpi_and_valid() -> None:
    rows, cols = _rows([{"value": 0.2892}])
    plan = build_chart(rows, cols, metric_name="完播率", unit="ratio")
    assert plan.chart_type == "kpi"
    assert validate_spec(plan) == []


def test_time_series_is_line() -> None:
    rows, cols = _rows([{"dt": f"2026-01-0{i}", "value": i * 0.01} for i in range(1, 8)])
    plan = build_chart(rows, cols, metric_name="完播率", unit="ratio")
    assert plan.chart_type == "line"
    assert validate_spec(plan) == []


def test_single_dimension_is_bar() -> None:
    rows, cols = _rows([{"channel_id": i, "value": i * 10} for i in range(1, 6)])
    plan = build_chart(rows, cols, metric_name="日活", unit="cnt")
    assert plan.chart_type == "bar"
    assert validate_spec(plan) == []


def test_many_categories_is_horizontal_bar() -> None:
    rows, cols = _rows([{"drama_id": i, "value": 100 - i} for i in range(20)])
    plan = build_chart(rows, cols, metric_name="播放量", unit="cnt")
    assert plan.chart_type == "horizontal_bar"
    assert validate_spec(plan) == []


def test_two_dimensions_grouped_or_heatmap() -> None:
    rows, cols = _rows(
        [
            {"city_tier": "一线", "device_type": "iOS", "value": 1.0},
            {"city_tier": "一线", "device_type": "Android", "value": 2.0},
            {"city_tier": "二线", "device_type": "iOS", "value": 3.0},
        ]
    )
    assert build_chart(rows, cols, "日活", "cnt").chart_type == "grouped_bar"

    rows, cols = _rows(
        [
            {"channel_id": c, "genre": g, "value": c + len(g)}
            for c in range(1, 9)
            for g in ("都市情感", "甜宠", "逆袭爽剧", "悬疑", "古装", "校园", "其他")
        ]
    )
    plan = build_chart(rows, cols, "播放量", "cnt")
    assert plan.chart_type == "heatmap"
    assert validate_spec(plan) == []


def test_share_structure_is_donut() -> None:
    rows, cols = _rows([{"genre": g, "value": 10 + i} for i, g in enumerate("ABCDE")])
    plan = build_chart(rows, cols, "播放量", "cnt", question="各题材播放量占比")
    assert plan.chart_type == "donut"
    assert validate_spec(plan) == []


def test_empty_result_falls_back_to_table() -> None:
    plan = build_chart([], ["value"], "完播率", "ratio")
    assert plan.chart_type == "table"
    assert validate_spec(plan) == []


def test_validate_spec_catches_bad_spec() -> None:
    assert validate_spec(ChartPlan("bar", {}, "坏 spec"))
    bad = ChartPlan("line", {"$schema": "x", "data": {"values": []}, "mark": "line"}, "坏 spec")
    assert validate_spec(bad)


def test_critic_flags_empty_and_ratio_overflow() -> None:
    metric = METRICS["content_finish_rate"]
    assert not review(metric, []).passed

    broke = review(metric, [{"value": 1.2}], period_days=7)
    assert not broke.passed
    assert any(i.code == "ratio_out_of_range" for i in broke.issues)

    good = review(metric, [{"value": 0.29}], period_days=7)
    assert good.passed


def test_critic_flags_all_null_and_short_window() -> None:
    metric = METRICS["content_finish_rate"]
    assert any(i.code == "all_null" for i in review(metric, [{"value": None}]).issues)

    report = review(metric, [{"value": 0.3}], period_days=1)
    assert any(i.code == "short_window" for i in report.warnings)


def test_critic_flags_non_additive_span() -> None:
    metric = METRICS["growth_dau"]
    report = review(metric, [{"value": 18000}], period_days=7)
    assert any(i.code == "non_additive_span" for i in report.warnings)
    assert review(metric, [{"value": 18000}], period_days=7, per_day_mean=True).passed


def test_critic_ignores_non_metric_routes() -> None:
    assert review(None, []).passed
