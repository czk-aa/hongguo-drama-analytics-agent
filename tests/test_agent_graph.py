"""Agent 端到端测试：状态机在小型数据湖上跑通全链路。

全部用 FakeLLM 注入或纯确定性路径，不允许依赖网络与真实模型。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from agent.graph import AnalysisAgent
from agent.llm import FakeLLM
from agent.semantic import build_aggregate_sql, execute
from semantic.cli import _connect
from semantic.renderer import load_metrics, render

TODAY = "2026-01-07"
GOOD_SQL = (
    "SELECT channel_id, SUM(dau) AS value FROM ads_growth_daily "
    "WHERE dt BETWEEN DATE '2026-01-01' AND DATE '2026-01-07' GROUP BY 1"
)


@pytest.fixture(scope="module")
def agent(e2e_lake: Path) -> AnalysisAgent:
    instance = AnalysisAgent(lake=e2e_lake, today=TODAY, use_llm=False)
    yield instance
    instance.close()


def test_metric_question_end_to_end(agent: AnalysisAgent) -> None:
    state = agent.ask("最近7天的完播率是多少")
    assert state["route"] == "metric"
    assert state["metric_id"] == "content_finish_rate"
    assert state["rows"], "指标查询必须返回数据"
    assert 0 < state["rows"][0]["value"] < 1
    assert "口径" in state["answer"]
    assert "ads_content_drama_daily" in state["sql"]
    assert state["chart"]["chart_type"] == "line"
    assert state["chart"]["valid"] is True
    assert state["critic"]["passed"] is True
    assert state["trace_id"]


def test_dimension_question_groups_by_channel(agent: AnalysisAgent) -> None:
    state = agent.ask("各渠道最近7天的日活")
    assert state["metric_id"] == "growth_dau"
    assert len(state["rows"]) > 1
    assert "GROUP BY" in state["sql"] and "channel_id" in state["sql"]
    assert state["chart"]["chart_type"] == "bar"
    assert state["per_day_mean"] is True, "去重类指标跨期回答应折算日均"


def test_single_day_question_returns_kpi(agent: AnalysisAgent) -> None:
    state = agent.ask("2026-01-03 的完播率是多少")
    assert len(state["rows"]) == 1
    assert state["chart"]["chart_type"] == "kpi"


def test_stickiness_is_bounded_ratio(agent: AnalysisAgent) -> None:
    """活跃度 = DAU/MAU 必须 ≤1；MAU 口径取错（max 而非 sum）会算出 300%+。"""
    state = agent.ask("最近7天的活跃度")
    assert state["metric_id"] == "growth_stickiness"
    value = state["rows"][0]["value"]
    assert value is not None and 0 <= value <= 1
    assert state["critic"]["passed"] is True


def test_rag_question_uses_dictionary(agent: AnalysisAgent) -> None:
    state = agent.ask("完播率的统计口径是什么")
    assert state["route"] == "rag"
    assert "口径" in state["answer"] and "完播率" in state["answer"]
    assert not state.get("sql")


def test_forecast_refuses_on_short_history_instead_of_fabricating(agent: AnalysisAgent) -> None:
    state = agent.ask("预测下周的日活")
    assert state["route"] == "forecast"
    assert state["metric_id"] == "growth_dau"
    assert "不预测" in state["answer"]
    assert not state.get("rows")


def test_forecast_refuses_metric_outside_whitelist(agent: AnalysisAgent) -> None:
    state = agent.ask("预测下个月的投放ROI")
    assert state["route"] == "unsupported"
    assert "不回答" in state["answer"]


def test_anomaly_question_is_answered(agent: AnalysisAgent) -> None:
    state = agent.ask("为什么昨天付费率跌了")
    assert state["route"] == "anomaly"
    assert state["metric_id"] == "mon_pay_rate"
    assert "异常" in state["answer"]
    assert "口径" in state["answer"]
    assert state["critic"]["passed"] is True


def test_nl2sql_with_fake_llm(e2e_lake: Path) -> None:
    llm = FakeLLM(replies=[GOOD_SQL])
    instance = AnalysisAgent(lake=e2e_lake, today=TODAY, llm=llm)
    try:
        state = instance.ask("统计每个渠道的用户明细")
    finally:
        instance.close()
    assert state["route"] == "nl2sql"
    assert state["rows"], "FakeLLM 给出的合法 SQL 应被执行"
    assert "LIMIT" in state["sql"].upper()
    assert llm.calls, "应当至少调用一次模型"


def test_nl2sql_blocks_dangerous_sql(e2e_lake: Path) -> None:
    llm = FakeLLM(
        replies=[
            "DROP TABLE ads_growth_daily",
            "SELECT * FROM ods_play_event",
            "SELECT 1 AS value",
        ]
    )
    instance = AnalysisAgent(lake=e2e_lake, today=TODAY, llm=llm)
    try:
        state = instance.ask("统计每个渠道的用户明细")
    finally:
        instance.close()
    assert state["route"] == "unsupported"
    assert "不给未经验证的数字" in state["answer"]
    assert len(state["errors"]) == 3
    assert not state.get("rows")


def test_nl2sql_without_llm_refuses(e2e_lake: Path) -> None:
    instance = AnalysisAgent(lake=e2e_lake, today=TODAY, use_llm=False)
    try:
        state = instance.ask("统计每个渠道的用户明细")
    finally:
        instance.close()
    assert state["route"] == "unsupported"
    assert "没配置模型" in state["answer"]


def test_predict_route_ranks_new_dramas(e2e_lake: Path) -> None:
    """预测走模型而不是 NL2SQL：返回概率排序、概率在 [0,1]、图表为条形。"""
    instance = AnalysisAgent(
        lake=e2e_lake,
        today=TODAY,
        use_llm=False,
        predict_feature_days=2,
        predict_label_days=2,
    )
    try:
        state = instance.ask("最近哪部新剧最可能爆")
    finally:
        instance.close()

    assert state["route"] == "predict"
    assert state["prediction"]["available"] is True
    assert state["rows"] and len(state["rows"]) <= 5
    assert all(0.0 <= row["probability"] <= 1.0 for row in state["rows"])
    assert state["chart"]["chart_type"] in {"bar", "horizontal_bar"}
    assert state["chart"]["valid"] is True
    assert "爆款概率" in state["answer"] and "口径" in state["answer"]


def test_predict_refuses_when_history_too_short(e2e_lake: Path) -> None:
    """默认 3 天特征 + 7 天标签需要 9 天历史，7 天小型数据湖必须明确拒答。"""
    instance = AnalysisAgent(lake=e2e_lake, today=TODAY, use_llm=False)
    try:
        state = instance.ask("最近哪部新剧最可能爆")
    finally:
        instance.close()

    assert state["route"] == "predict"
    assert state["prediction"]["available"] is False
    assert "暂时给不出爆款预测" in state["answer"]
    assert not state["rows"]


def test_aggregate_sql_is_weighted_not_averaged(e2e_lake: Path) -> None:
    """比率型指标的区间值必须是 sum(分子)/sum(分母)，不能是对分组比率求平均。"""
    con = _connect(e2e_lake)
    try:
        metric = load_metrics()["content_finish_rate"]
        total = execute(con, build_aggregate_sql(metric, "2026-01-01", "2026-01-07")).rows[0][
            "value"
        ]
        direct = con.execute(
            "SELECT sum(finish_cnt) / nullif(sum(valid_play_cnt), 0) "
            "FROM ads_content_drama_daily "
            "WHERE dt BETWEEN DATE '2026-01-01' AND DATE '2026-01-07'"
        ).fetchone()[0]
        assert total == pytest.approx(direct, rel=1e-12)

        grain = execute(con, render(metric, "2026-01-01", "2026-01-07").sql).rows
        values = [r["value"] for r in grain if r["value"] is not None]
        naive = sum(values) / len(values)
        assert abs(naive - total) > 1e-4, "按剧平均与加权口径应当明显不同"
    finally:
        con.close()


def test_aggregate_sql_applies_filters(e2e_lake: Path) -> None:
    con = _connect(e2e_lake)
    try:
        metric = load_metrics()["content_play_cnt"]
        sql = build_aggregate_sql(
            metric,
            "2026-01-01",
            "2026-01-07",
            dimensions=("channel_id",),
            filters={"channel_id": "3"},
        )
        rows = execute(con, sql).rows
        assert len(rows) == 1
        assert str(rows[0]["channel_id"]) == "3"
        assert rows[0]["value"] > 0
    finally:
        con.close()


def test_per_day_mean_equals_sum_over_days(e2e_lake: Path) -> None:
    con = _connect(e2e_lake)
    try:
        metric = load_metrics()["growth_dau"]
        sql = build_aggregate_sql(metric, "2026-01-01", "2026-01-07", per_day_mean=True)
        value = execute(con, sql).rows[0]["value"]
        direct = con.execute(
            "SELECT sum(dau) / 7.0 FROM ads_growth_daily "
            "WHERE dt BETWEEN DATE '2026-01-01' AND DATE '2026-01-07'"
        ).fetchone()[0]
        assert value == pytest.approx(direct, rel=1e-9)
    finally:
        con.close()
