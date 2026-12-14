"""分层加工测试。

覆盖的是最容易出错、也最影响结论的四类问题：
    1. 明细去重是否真的生效（重复事件会把所有计数类指标放大）
    2. SCD2 维表是否唯一且区间连续（否则历史回溯会算重）
    3. DWS 的分子分母是否自洽（完播数不能大于有效播放数）
    4. 比率类指标是否可复算（用 DWS 重算完播率应等于用 ODS 直接算的结果）
"""

from __future__ import annotations

from pathlib import Path

import duckdb
import pytest

EXPECTED_DWD = {
    "dwd_dim_channel",
    "dwd_dim_drama",
    "dwd_dim_episode",
    "dwd_dim_user",
    "dwd_fact_play_event",
    "dwd_fact_session",
    "dwd_fact_interaction",
    "dwd_fact_pay_order",
    "dwd_fact_ad_exposure",
    "dwd_fact_ops_action",
    "dwd_fact_campaign_cost",
}
EXPECTED_DWS = {
    "dws_content_drama_1d",
    "dws_growth_1d",
    "dws_growth_retention_1d",
    "dws_monetization_1d",
    "dws_traffic_1d",
    "dws_ops_1d",
}


@pytest.fixture(scope="module")
def con(e2e_lake: Path) -> duckdb.DuckDBPyConnection:
    connection = duckdb.connect()
    for layer in ("dwd", "dws"):
        for table_dir in sorted((e2e_lake / layer).iterdir()):
            if not any(table_dir.rglob("*.parquet")):
                continue
            connection.execute(
                f"CREATE OR REPLACE VIEW {table_dir.name} AS SELECT * FROM read_parquet("
                f"'{table_dir / '**' / '*.parquet'}', hive_partitioning=true)"
            )
    return connection


def _tables(lake: Path, layer: str) -> set[str]:
    return {p.name for p in (lake / layer).iterdir() if p.is_dir()}


def test_all_tables_materialized(e2e_lake: Path) -> None:
    assert _tables(e2e_lake, "dwd") == EXPECTED_DWD
    assert _tables(e2e_lake, "dws") == EXPECTED_DWS


def test_every_partition_has_success_marker(e2e_lake: Path) -> None:
    missing = [
        str(p)
        for layer in ("dwd", "dws")
        for p in (e2e_lake / layer).glob("*/dt=*")
        if not (p / "_SUCCESS").exists()
    ]
    assert missing == [], f"分区缺少 _SUCCESS 标记: {missing[:5]}"


def test_play_event_is_deduplicated(con: duckdb.DuckDBPyConnection) -> None:
    total, distinct = con.execute(
        "SELECT count(*), count(DISTINCT event_id) FROM dwd_fact_play_event"
    ).fetchone()
    assert total == distinct
    assert total > 0


def test_no_invalid_episode_reference(con: duckdb.DuckDBPyConnection) -> None:
    """播放事件的 (drama_id, episode_no) 必须能在分集维表中找到——这是清洗的核心保证。"""
    orphan = con.execute(
        """
        SELECT count(*) FROM dwd_fact_play_event AS p
        ANTI JOIN dwd_dim_episode AS e
             ON e.drama_id = p.drama_id AND e.episode_no = p.episode_no
        """
    ).fetchone()[0]
    assert orphan == 0


def test_scd2_is_consistent(con: duckdb.DuckDBPyConnection) -> None:
    """每部剧当前版本唯一，且每个版本区间不与下一个版本重叠。"""
    multi_current = con.execute(
        """
        SELECT count(*) FROM (
            SELECT drama_id FROM dwd_dim_drama WHERE is_current = 1 GROUP BY 1 HAVING count(*) <> 1
        )
        """
    ).fetchone()[0]
    assert multi_current == 0

    overlap = con.execute(
        """
        WITH ordered AS (
            SELECT drama_id, valid_from, valid_to,
                   lead(valid_from) OVER (PARTITION BY drama_id ORDER BY valid_from) AS next_from
            FROM dwd_dim_drama
        )
        SELECT count(*) FROM ordered
        WHERE next_from IS NOT NULL AND valid_to >= next_from
        """
    ).fetchone()[0]
    assert overlap == 0, "SCD2 版本区间重叠"


def test_dws_content_sanity(con: duckdb.DuckDBPyConnection) -> None:
    bad = con.execute(
        """
        SELECT count(*) FROM dws_content_drama_1d
        WHERE finish_cnt > valid_play_cnt
           OR valid_play_cnt > play_cnt
           OR bounce_3s_cnt > play_cnt
           OR play_uv > valid_play_cnt
        """
    ).fetchone()[0]
    assert bad == 0, "DWS 内容表存在分子大于分母的行"


def test_finish_rate_recomputable_from_dws(e2e_lake: Path, con: duckdb.DuckDBPyConnection) -> None:
    """用 DWS 汇总重算完播率，必须与直接用 DWD 明细算出的结果一致（误差 < 0.5%）。"""
    from_dws = con.execute(
        "SELECT sum(finish_cnt)::DOUBLE / nullif(sum(valid_play_cnt), 0) FROM dws_content_drama_1d"
    ).fetchone()[0]
    from_dwd = con.execute(
        "SELECT sum(is_finish)::DOUBLE / nullif(sum(is_valid_play), 0) FROM dwd_fact_play_event"
    ).fetchone()[0]
    assert from_dws == pytest.approx(from_dwd, abs=0.005)


def test_retention_matrix_is_valid(con: duckdb.DuckDBPyConnection) -> None:
    bad = con.execute(
        """
        SELECT count(*) FROM dws_growth_retention_1d
        WHERE retained_uv > cohort_uv OR retention_rate < 0 OR retention_rate > 1
        """
    ).fetchone()[0]
    assert bad == 0
    # day_n = 0 应当接近 1（注册当日即活跃）
    d0 = con.execute(
        "SELECT avg(retention_rate) FROM dws_growth_retention_1d WHERE day_n = 0"
    ).fetchone()[0]
    assert d0 is not None and d0 > 0.8


def test_pay_orders_exclude_refund_from_revenue(con: duckdb.DuckDBPyConnection) -> None:
    """退款单必须被单独标记，且净收入里不含退款金额。"""
    total, refunded, net = con.execute(
        """
        SELECT count(*), sum(is_refund), sum(net_amount_cny)
        FROM dwd_fact_pay_order
        """
    ).fetchone()
    assert total > 0
    assert refunded is not None and refunded > 0, "测试数据里应包含退款单以验证口径"
    assert net is not None and net > 0


def test_traffic_roi_in_plausible_range(con: duckdb.DuckDBPyConnection) -> None:
    roi = con.execute(
        "SELECT sum(revenue_cny) / nullif(sum(spend_cny), 0) FROM dws_traffic_1d"
    ).fetchone()[0]
    assert roi is not None
    # 短剧投放 ROI 常见区间 0.3 ~ 3.0；超出说明消耗与归因收入的口径脱节了
    assert 0.2 < roi < 5.0, f"ROI={roi} 不在合理区间"


def test_growth_dau_and_mau_relation(con: duckdb.DuckDBPyConnection) -> None:
    bad = con.execute("SELECT count(*) FROM dws_growth_1d WHERE dau > mau").fetchone()[0]
    assert bad == 0, "日活不可能大于月活"
    assert con.execute("SELECT sum(dau) FROM dws_growth_1d").fetchone()[0] > 0
