"""M6 评测脚本自测：消融指标与辅助函数不能算错。"""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

from anomaly.detect import Point
from eval.m6_report import _gap_pp, _latency_block, _pct, _rate_ablation, seasonal_naive_mape
from semantic.cli import _connect
from semantic.renderer import load_metrics


def _weekly_series(days: int = 35) -> list[Point]:
    start = date(2026, 1, 1)
    return [Point(start + timedelta(days=i), 100.0 + (i % 7) * 10) for i in range(days)]


def test_seasonal_naive_is_exact_on_weekly_pattern() -> None:
    assert seasonal_naive_mape(_weekly_series()) == 0.0


def test_seasonal_naive_detects_deviation() -> None:
    points = _weekly_series()
    # 把最后一天抬高 50%，朴素模型必须报出误差
    points[-1] = Point(points[-1].dt, points[-1].value * 1.5)
    mape = seasonal_naive_mape(points)
    assert mape is not None and mape > 0.01


def test_latency_block_percentiles() -> None:
    empty = _latency_block([])
    assert empty == {"n": 0, "p50_ms": 0.0, "p95_ms": 0.0, "max_ms": 0.0}
    block = _latency_block([0.1, 0.2, 0.3])
    assert block["n"] == 3
    assert block["p50_ms"] == 200.0
    assert block["max_ms"] == 300.0


def test_pct_and_gap_helpers() -> None:
    assert _pct(None) == "—"
    assert _pct(0.0123) == "1.2%"
    assert _gap_pp(0.009, 0.014) == "-0.5 pp"


def test_rate_ablation_reports_gap(e2e_lake: Path) -> None:
    con = _connect(e2e_lake)
    try:
        result = _rate_ablation(
            con,
            load_metrics()["content_finish_rate"],
            "2026-01-01",
            "2026-01-07",
            7,
            "channel_id",
        )
    finally:
        con.close()
    assert result["groups"] >= 1
    assert result["weighted"] is not None
    assert "pp" in result["gap_display"]
