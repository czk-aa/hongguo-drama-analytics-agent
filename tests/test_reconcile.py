"""指标对账与扩展门禁的回归测试。

对账的价值在于"能发现指标算错"，所以测试必须证明两件事：
  1. 数据一致时对账应通过（否则天天误报，没人会看）；
  2. 数据被悄悄改坏时对账必须失败（否则等于没有）。
"""

from __future__ import annotations

from pathlib import Path

import duckdb
import pandas as pd
import pytest

from datagen.writer import ParquetLake
from transform.quality import RULES
from transform.reconcile import _register
from transform.reconcile import RULES as RECONCILE_RULES
from transform.reconcile import check_rule, run, to_frame


def _dws_row(drama_id: int, genre: str, play: int) -> dict:
    return {
        "drama_id": drama_id,
        "genre": genre,
        "play_cnt": play,
        "valid_play_cnt": play,
        "finish_cnt": 1,
        "total_watch_sec": 60,
        "binge_uv": 1,
        "view_uv": 1,
        "bounce_3s_cnt": 0,
        "play_uv": 1,
        "skip_cnt": 0,
    }


def _ads_row(drama_id: int, genre: str, play: int) -> dict:
    return {
        "drama_id": drama_id,
        "genre": genre,
        "channel_id": 1,
        "city_tier": "一线",
        "device_type": "iOS",
        "play_cnt": play,
        "valid_play_cnt": play,
        "finish_cnt": 1,
        "total_watch_sec": 60,
        "play_uv": 1,
        "view_uv": 1,
        "binge_uv": 1,
        "bounce_3s_cnt": 0,
        "skip_cnt": 0,
    }


@pytest.fixture()
def tiny_lake(tmp_path: Path) -> ParquetLake:
    """构造一份最小但对得上账的三层数据：DWD 明细 → DWS 聚合 → ADS 切维度。"""
    lake = ParquetLake(tmp_path / "lake")
    days = ["2026-01-01", "2026-01-02"]

    for dt in days:
        # DWD 明细：每天 4 条事件，2 个用户，2 部剧
        events = [
            {
                "event_id": f"{dt}-{i}",
                "user_id": 1 if i < 2 else 2,
                "drama_id": 100 if i % 2 == 0 else 200,
                "episode_no": i + 1,
                "play_duration": 30,
                "is_valid_play": 1,
            }
            for i in range(4)
        ]
        lake.write("dwd", "dwd_fact_play_event", pd.DataFrame(events), dt)
        # DWS：两部剧各 2 次，合计 4，与 DWD 对齐
        lake.write(
            "dws",
            "dws_content_drama_1d",
            pd.DataFrame([_dws_row(100, "爱情", 2), _dws_row(200, "古装", 2)]),
            dt,
        )
        # ADS：按渠道切成两行，合计仍为 4
        lake.write(
            "ads",
            "ads_content_drama_daily",
            pd.DataFrame([_ads_row(100, "爱情", 2), _ads_row(200, "古装", 2)]),
            dt,
        )
    return lake


def _play_rule():
    return next(r for r in RECONCILE_RULES if r.rule_id == "rc_play_cnt_dwd_vs_dws")


def _check(lake: ParquetLake, rule):
    con = duckdb.connect()
    try:
        return check_rule(con, rule, _register(con, lake))
    finally:
        con.close()


def test_reconcile_passes_on_consistent_data(tiny_lake: ParquetLake) -> None:
    result = _check(tiny_lake, _play_rule())
    assert result.days_checked == 2
    assert result.passed, result.detail


def test_reconcile_detects_injected_drift(tiny_lake: ParquetLake) -> None:
    """把 DWS 少写一行，模拟"加工漏数"——对账必须报出来。"""
    tiny_lake.write(
        "dws",
        "dws_content_drama_1d",
        pd.DataFrame([_dws_row(100, "爱情", 2), _dws_row(200, "古装", 1)]),
        "2026-01-01",
    )
    result = _check(tiny_lake, _play_rule())
    # DWD=4, DWS=3 → 必须失败
    assert not result.passed
    assert result.max_rel_diff > 0


def test_reconcile_handles_missing_tables(tmp_path: Path) -> None:
    lake = ParquetLake(tmp_path / "empty")
    results = run(lake)
    assert results, "即使没有数据也应返回规则列表，而不是抛异常"
    assert all(not r.passed for r in results)


def test_reconcile_frame_columns() -> None:
    df = to_frame([])
    assert set(df.columns) >= {"rule_id", "metric", "left", "right", "passed"}


def test_reconcile_tolerance_must_have_reason() -> None:
    """放宽容差必须写明业务理由，否则就是在给慢性泄漏开绿灯。"""
    for rule in RECONCILE_RULES:
        if rule.tolerance > 0:
            assert rule.reason, f"{rule.rule_id} 设了容差却没写理由"


def test_quality_rules_avoid_now_based_checks() -> None:
    """禁止用 now()/current_timestamp 判定数据时效。

    仿真与数仓都按整天生成或回填，当天分区里必然有晚于当前时刻的行
    （实测 90,678 行），这类规则会天天误报。
    """
    for rule in RULES:
        sql = rule.sql.lower()
        assert "now()" not in sql, f"{rule.rule_id} 用了 now()，会误报"
        assert "current_timestamp" not in sql, f"{rule.rule_id} 用了 current_timestamp，会误报"


def test_quality_rule_ids_unique() -> None:
    ids = [r.rule_id for r in RULES]
    assert len(ids) == len(set(ids))


def test_extended_gate_covers_core_categories() -> None:
    categories = {r.category for r in RULES}
    assert categories == {"completeness", "uniqueness", "validity", "consistency", "timeliness"}
    assert len(RULES) >= 18, "坏数据告警规则应覆盖到至少 18 条"
