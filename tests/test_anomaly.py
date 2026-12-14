"""异常检测与归因测试：规则、MAD 统计检验、贡献度与比率型边界。"""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import duckdb
import pytest

from anomaly.attribute import attribute, pick_dimension
from anomaly.cli import main
from anomaly.detect import Point, detect_series
from semantic.cli import _connect
from semantic.renderer import load_metrics

METRICS = load_metrics()
METRIC = METRICS["content_play_cnt"]


def _series(values: list[float], start: date = date(2026, 11, 1)) -> list[Point]:
    return [Point(start + timedelta(days=i), value) for i, value in enumerate(values)]


def test_rule_detects_daily_drop() -> None:
    points = _series([1000.0] * 20 + [600.0])
    anomalies = detect_series(METRIC, points)
    rules = [a for a in anomalies if a.level == "rule"]
    assert rules, "40% 日环比跌幅应触发规则层"
    assert rules[-1].change_pct == pytest.approx(-0.4)
    assert rules[-1].baseline == 1000.0


def test_stat_layer_detects_spike_against_weekday_baseline() -> None:
    # 29 天：星期基线 + 1% 抖动，最后一天比同星期基线高 60%
    values = []
    start = date(2026, 11, 2)  # 周一
    for i in range(28):
        dow = (start + timedelta(days=i)).weekday()
        noise = 1.01 if i % 2 == 0 else 0.99
        values.append((1000 + 50 * dow) * noise)
    last_dow = (start + timedelta(days=28)).weekday()
    values.append((1000 + 50 * last_dow) * 1.6)
    anomalies = detect_series(METRIC, _series(values, start=start))
    stats = [a for a in anomalies if a.level == "stat"]
    assert stats, "显著偏离周内基线应触发统计层"
    assert stats[-1].change_pct > 0.4
    last_day = start + timedelta(days=28)
    assert stats[-1].baseline_dt == (last_day - timedelta(days=7)).isoformat()


def test_flat_series_has_no_false_positive() -> None:
    values = [1000.0 * (1.01 if i % 2 == 0 else 0.99) for i in range(30)]
    assert detect_series(METRIC, _series(values)) == []


def test_short_series_does_not_crash() -> None:
    assert detect_series(METRIC, _series([1000.0, 900.0])) == []


@pytest.fixture(scope="module")
def con(e2e_lake: Path):
    connection = _connect(e2e_lake)
    yield connection
    connection.close()


def _last_two_dates(con) -> tuple[str, str]:
    rows = con.execute(
        "SELECT DISTINCT dt FROM ads_content_drama_daily ORDER BY dt DESC LIMIT 2"
    ).fetchall()
    return str(rows[0][0]), str(rows[1][0])


def test_attribution_on_additive_metric(con) -> None:
    latest, previous = _last_two_dates(con)
    result = attribute(con, METRIC, "channel_id", latest, previous, days=7, top_n=5)
    assert result is not None and result.additive
    assert result.rows
    total = sum(row.contribution or 0.0 for row in result.rows)
    assert total == pytest.approx(1.0, abs=1e-6), "可加指标的贡献度应加总为 100%"
    deltas = [abs(row.delta) for row in result.rows]
    assert deltas == sorted(deltas, reverse=True), "按变化量绝对值降序"


def test_ratio_metric_has_no_fake_contribution(con) -> None:
    latest, previous = _last_two_dates(con)
    metric = METRICS["content_finish_rate"]
    result = attribute(con, metric, "channel_id", latest, previous, days=7)
    assert result is not None
    assert result.additive is False
    assert all(row.contribution is None for row in result.rows)
    assert "比率型" in result.note


def test_pick_dimension() -> None:
    assert pick_dimension(METRIC) == "channel_id"
    assert pick_dimension(METRICS["mon_ltv_90"]) is None


def test_cli_runs_on_small_lake(e2e_lake: Path) -> None:
    assert main(["--lake", str(e2e_lake), "--days", "10", "--metric", "content_play_cnt"]) == 0


def test_cli_rejects_unknown_metric(e2e_lake: Path) -> None:
    assert main(["--lake", str(e2e_lake), "--metric", "not_a_metric"]) == 2


def test_latest_date_helper_reads_ads(e2e_lake: Path) -> None:
    con = duckdb.connect()
    try:
        row = con.execute(
            "SELECT max(dt) FROM read_parquet("
            f"'{e2e_lake.as_posix()}/ads/ads_content_drama_daily/**/*.parquet', "
            "hive_partitioning=true)"
        ).fetchone()
    finally:
        con.close()
    assert row[0] is not None
