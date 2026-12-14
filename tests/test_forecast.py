"""趋势预测测试：区间顺序、MAPE、防滥用门槛与图表/答案契约。"""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import pytest

from agent.chart import validate_spec
from agent.graph import AnalysisAgent
from anomaly.detect import Point
from forecast.model import backtest, forecast_series
from semantic.renderer import load_metrics

METRIC = load_metrics()["growth_dau"]


def _linear_series(days: int = 45, start: date = date(2026, 11, 2)) -> list[Point]:
    """缓慢上升 + 周内节律 + 1% 抖动，模拟大盘 DAU。"""
    points: list[Point] = []
    for index in range(days):
        dow = (start + timedelta(days=index)).weekday()
        wave = 1.04 if dow < 5 else 0.94
        jitter = 1.01 if index % 2 == 0 else 0.99
        points.append(
            Point(start + timedelta(days=index), 10_000 * (1 + index * 0.004) * wave * jitter)
        )
    return points


def test_forecast_returns_ordered_intervals() -> None:
    result = forecast_series(METRIC, _linear_series(), horizon=7)
    assert result.available
    assert len(result.points) == 7
    for point in result.points:
        assert point.lo95 <= point.lo80 <= point.value <= point.hi80 <= point.hi95
    assert result.points[0].dt == "2026-12-17"


def test_backtest_mape_is_small_on_smooth_series() -> None:
    mape, folds = backtest(_linear_series(), horizon=7, folds=2)
    assert folds == 2
    assert mape is not None and mape < 0.12


def test_forecast_refuses_short_history() -> None:
    result = forecast_series(METRIC, _linear_series(days=20), horizon=7)
    assert not result.available
    assert "28" in result.reason


def test_forecast_refuses_mostly_zero_series() -> None:
    points = [
        Point(date(2026, 11, 2) + timedelta(days=index), 100.0 if index % 5 == 0 else 0.0)
        for index in range(30)
    ]
    result = forecast_series(METRIC, points, horizon=7)
    assert not result.available
    assert "非零" in result.reason


def test_forecast_refuses_horizon_over_limit() -> None:
    result = forecast_series(METRIC, _linear_series(), horizon=31)
    assert not result.available
    assert "30" in result.reason


@pytest.fixture(scope="module")
def agent(e2e_lake: Path) -> AnalysisAgent:
    instance = AnalysisAgent(lake=e2e_lake, today="2026-01-07", use_llm=False)
    yield instance
    instance.close()


def test_forecast_node_refuses_when_lake_too_short(agent: AnalysisAgent) -> None:
    state = agent.ask("预测下周的日活")
    assert state["route"] == "forecast"
    assert state["metric_id"] == "growth_dau"
    assert state["rows"] == []
    assert "不预测" in state["answer"]
    assert state["forecast"]["reason"]


def test_line_band_chart_spec_is_valid(agent: AnalysisAgent) -> None:
    series = [{"dt": "2026-01-01", "value": 100.0, "kind": "实际"}]
    series += [
        {"dt": f"2026-01-{day:02d}", "value": 101.0, "lo80": 99.0, "hi80": 103.0, "kind": "预测"}
        for day in range(2, 9)
    ]
    plan = agent._forecast_chart(
        {"metric_id": "growth_dau", "forecast": {"horizon": 7}, "series": series}
    )
    assert plan is not None
    assert plan.chart_type == "line_band"
    assert validate_spec(plan) == []
