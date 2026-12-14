"""注入式评估自测：已知异常必须召回、干净序列不能凭空报警。"""

from __future__ import annotations

from datetime import date, timedelta

from anomaly.detect import Point
from eval.run_anomaly_eval import evaluate_metric, summarize
from semantic.renderer import load_metrics

METRIC = load_metrics()["content_play_cnt"]


def _seasonal(days: int = 45) -> list[Point]:
    """工作日 +5% / 周末 -8% 的周内规律，叠加 1% 抖动，模拟真实流量曲线。"""
    start = date(2026, 11, 2)  # 周一
    points: list[Point] = []
    for index in range(days):
        dow = (start + timedelta(days=index)).weekday()
        wave = 1.05 if dow < 5 else 0.92
        jitter = 1.01 if index % 2 == 0 else 0.99
        points.append(Point(start + timedelta(days=index), 1000.0 * wave * jitter))
    return points


def test_injected_anomalies_are_recalled() -> None:
    result = evaluate_metric(METRIC, _seasonal(), rounds=3, seed=7)
    assert result.skipped == ""
    assert result.injected == 6
    assert result.misses == []
    assert result.hits == result.injected


def test_clean_series_has_no_false_positive() -> None:
    result = evaluate_metric(METRIC, _seasonal(), rounds=3, seed=7)
    assert result.clean == []
    assert result.spurious == 0
    assert result.echoes > 0, "注入次日的回弹/回落应被单列为回响日"


def test_short_series_is_skipped_instead_of_crashing() -> None:
    result = evaluate_metric(METRIC, _seasonal(days=10), rounds=3)
    assert result.skipped
    assert result.injected == 0


def test_summary_passes_for_good_detector() -> None:
    summary = summarize([evaluate_metric(METRIC, _seasonal(), rounds=3, seed=7)])
    assert summary["recall"] == 1.0
    assert summary["fp_per_day"] == 0.0
    assert summary["passed"] is True


def test_summary_fails_when_nothing_injected() -> None:
    summary = summarize([evaluate_metric(METRIC, _seasonal(days=10), rounds=3)])
    assert summary["injected"] == 0
    assert summary["passed"] is False
