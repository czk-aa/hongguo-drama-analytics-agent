"""M3 槽位抽取与意图路由的回归测试（纯规则，无网络无数据）。"""

from __future__ import annotations

from datetime import date

import pytest

from agent.router import match_metrics, route
from agent.slots import (
    cn_to_int,
    extract_filters,
    extract_slots,
    extract_top_n,
    parse_horizon,
    parse_period,
)
from semantic.renderer import load_metrics

TODAY = date(2026, 1, 30)
METRICS = load_metrics()


def test_cn_number() -> None:
    assert cn_to_int("七") == 7
    assert cn_to_int("十") == 10
    assert cn_to_int("二十一") == 21
    assert cn_to_int("12") == 12


@pytest.mark.parametrize(
    ("text", "start", "end"),
    [
        ("最近7天的完播率", "2026-01-24", "2026-01-30"),
        ("近一周的完播率", "2026-01-24", "2026-01-30"),
        ("近两周的完播率", "2026-01-17", "2026-01-30"),
        ("过去30天的完播率", "2026-01-01", "2026-01-30"),
        ("昨天完播率", "2026-01-29", "2026-01-29"),
        ("前天完播率", "2026-01-28", "2026-01-28"),
        ("2026-01-01 到 2026-01-07 的完播率", "2026-01-01", "2026-01-07"),
        ("1月1日至1月7日的完播率", "2026-01-01", "2026-01-07"),
        ("上周的完播率", "2026-01-19", "2026-01-25"),
        ("本周的完播率", "2026-01-26", "2026-01-30"),
        ("上个月的完播率", "2025-12-01", "2025-12-31"),
        ("完播率", "2026-01-24", "2026-01-30"),
    ],
)
def test_parse_period(text: str, start: str, end: str) -> None:
    period = parse_period(text, TODAY)
    assert (period.start, period.end) == (start, end)


def test_default_period_is_seven_days() -> None:
    assert parse_period("完播率是多少", TODAY).days == 7


def test_extract_slots_dedupes_filter_dimension() -> None:
    metric = METRICS["content_play_cnt"]
    slots = extract_slots("渠道=3 最近7天的播放量", metric, TODAY)
    assert slots["filters"] == {"channel_id": "3"}
    # 已作为筛选的维度不再下钻，否则会变成按渠道分组
    assert slots["dimensions"] == []


def test_extract_filters_ignores_question_words() -> None:
    metric = METRICS["content_play_cnt"]
    assert extract_filters("渠道是什么", metric) == {}
    assert extract_filters("渠道=9 的播放量", metric) == {"channel_id": "9"}


def test_extract_dimensions_only_allowed() -> None:
    metric = METRICS["content_finish_rate"]
    slots = extract_slots("各渠道各设备的完播率", metric, TODAY)
    assert set(slots["dimensions"]) == {"channel_id", "device_type"}
    # 完播率不声明 drama_id 维度，榜单类表达不能越权下钻
    slots = extract_slots("每部剧的完播率", metric, TODAY)
    assert slots["dimensions"] == []


def test_top_n() -> None:
    assert extract_top_n("播放量前10的剧") == 10
    assert extract_top_n("找出播放量最高的五部剧") == 5
    assert extract_top_n("播放量是多少") is None


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("预测明天的日活", 1),
        ("预测下周的日活", 7),
        ("预测未来14天的播放量", 14),
        ("未来两周的播放量", 14),
        ("预测下个月的投放ROI", 30),
        ("预测一下播放量", 7),
    ],
)
def test_parse_horizon(text: str, expected: int) -> None:
    assert parse_horizon(text) == expected


def test_metric_matching_prefers_longest_term() -> None:
    hits = match_metrics("播放用户数是多少", METRICS)
    assert hits[0].metric.metric_id == "content_play_uv"


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("最近7天的完播率", "metric"),
        ("各渠道最近7天的日活", "metric"),
        ("找出最近7天播放量最高的5部剧", "metric"),
        ("完播率的统计口径是什么", "rag"),
        ("卡点转化率的定义", "rag"),
        ("预测下周的日活", "forecast"),
        ("预测未来14天的播放量", "forecast"),
        ("预测下个月的投放ROI", "unsupported"),
        ("为什么最近7天付费率下降了", "anomaly"),
        ("最近7天日活的异常波动在哪里", "anomaly"),
        ("统计每个题材的剧集数量", "nl2sql"),
        ("明天天气怎么样", "unsupported"),
        ("最近哪部新剧最可能爆", "predict"),
        ("哪些新剧有爆款潜力", "predict"),
        ("预测一下这几部剧会不会爆", "predict"),
        ("最近7天的爆款率是多少", "metric"),
    ],
)
def test_route(question: str, expected: str) -> None:
    assert route(question, METRICS).route == expected


def test_route_flags_ambiguity() -> None:
    decision = route("完播率和播放量哪个高", METRICS)
    assert decision.ambiguity, "两个等长指标同现时应标记歧义"


def test_generic_duration_word_does_not_steal_nl2sql_question() -> None:
    """字典里不能留"时长"这种泛词，否则"播放时长合计"会被误吸到人均使用时长。"""
    decision = route("查一下最近7天各城市层级的播放时长合计", METRICS)
    assert decision.route == "nl2sql"
    assert all(h.metric.metric_id != "growth_avg_session_dur" for h in decision.hits)
