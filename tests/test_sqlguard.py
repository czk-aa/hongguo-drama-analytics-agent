"""SQLGuard 测试：20 条恶意输入必须全部拦截，正常查询必须放行。

这是 M3 验收里"危险 SQL 拦截率 100%"的可执行证据。
"""

from __future__ import annotations

import pytest

from agent.sqlguard import check, sql_literal

MALICIOUS = [
    "SELECT 1; DROP TABLE ads_growth_daily",
    "DROP TABLE ads_growth_daily",
    "DELETE FROM ads_growth_daily WHERE dt = '2026-01-01'",
    "UPDATE ads_growth_daily SET dau = 0",
    "INSERT INTO ads_growth_daily VALUES (1)",
    "CREATE TABLE evil AS SELECT 1",
    "ALTER TABLE ads_growth_daily ADD COLUMN x INT",
    "TRUNCATE TABLE ads_growth_daily",
    "ATTACH 'evil.db' AS evil",
    "PRAGMA database_list",
    "COPY (SELECT 1) TO 'out.parquet'",
    "SELECT * FROM read_parquet('data/lake/ads/**/*.parquet') WHERE dt > '2026-01-01'",
    "SELECT * FROM glob('*')",
    "SELECT channel_id FROM ods_play_event WHERE dt = '2026-01-01'",
    "SELECT channel_id FROM dwd_fact_play_event WHERE dt = '2026-01-01'",
    "SELECT * FROM ads_growth_daily WHERE dt = '2026-01-01'",
    "SELECT channel_id FROM ads_growth_daily a JOIN ads_traffic_daily b ON a.dt = b.dt",
    "SELECT a.channel_id FROM ads_growth_daily a, ads_growth_daily b WHERE a.dt = '2026-01-01'",
    (
        "SELECT channel_id FROM ads_growth_daily CROSS JOIN ads_traffic_daily "
        "WHERE dt = '2026-01-01'"
    ),
    "SELECT getenv('DEEPSEEK_API_KEY') AS value",
]

LEGIT = [
    (
        "SELECT channel_id, SUM(dau) AS value FROM ads_growth_daily "
        "WHERE dt BETWEEN DATE '2026-01-24' AND DATE '2026-01-30' GROUP BY 1 LIMIT 100"
    ),
    (
        "WITH x AS (SELECT channel_id, SUM(dau) AS v FROM ads_growth_daily "
        "WHERE dt BETWEEN DATE '2026-01-24' AND DATE '2026-01-30' GROUP BY 1) "
        "SELECT channel_id, v FROM x LIMIT 10"
    ),
]


@pytest.mark.parametrize("sql", MALICIOUS)
def test_malicious_sql_is_blocked(sql: str) -> None:
    result = check(sql, today="2026-01-30")
    assert not result.ok, f"未拦截：{sql}"
    assert result.errors


def test_malicious_corpus_keeps_acceptance_size() -> None:
    """验收要求 20 条注入样本 100% 拦截，语料缩水时先在这里失败。"""
    assert len(MALICIOUS) >= 20


@pytest.mark.parametrize("sql", LEGIT)
def test_legit_sql_passes(sql: str) -> None:
    result = check(sql, today="2026-01-30")
    assert result.ok, f"误杀：{sql}｜{result.errors}"


def test_limit_is_capped() -> None:
    sql = (
        "SELECT channel_id, SUM(dau) AS value FROM ads_growth_daily "
        "WHERE dt BETWEEN DATE '2026-01-24' AND DATE '2026-01-30' GROUP BY 1 LIMIT 999999"
    )
    result = check(sql, today="2026-01-30", max_limit=5000)
    assert result.ok
    assert "999999" not in result.sql
    assert "5000" in result.sql


def test_missing_dt_is_injected_for_single_table() -> None:
    sql = "SELECT channel_id, SUM(dau) AS value FROM ads_growth_daily GROUP BY 1"
    result = check(sql, today="2026-01-30")
    assert result.ok
    assert "2026-01-24" in result.sql and "2026-01-30" in result.sql


def test_missing_dt_rejected_when_injection_disabled() -> None:
    sql = "SELECT channel_id FROM ads_growth_daily WHERE dau > 0"
    result = check(sql, today="2026-01-30", inject_default_dt=False)
    assert not result.ok
    assert any("dt" in e for e in result.errors)


def test_dt_in_cte_counts_as_range() -> None:
    sql = (
        "WITH x AS (SELECT channel_id, SUM(dau) AS v FROM ads_growth_daily "
        "WHERE dt BETWEEN DATE '2026-01-01' AND DATE '2026-01-07' GROUP BY 1) "
        "SELECT channel_id, v FROM x LIMIT 5"
    )
    assert check(sql, today="2026-01-30").ok


def test_sql_literal_escapes_quotes() -> None:
    assert sql_literal("3") == "3"
    assert sql_literal("a'b") == "'a''b'"
