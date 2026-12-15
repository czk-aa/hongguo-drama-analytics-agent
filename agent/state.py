"""LangGraph 状态对象。

字段全部是可 JSON 序列化的基础类型（不塞 DataFrame / 连接对象），
这样状态能落盘回放，评测失败用例可直接复现。
"""

from __future__ import annotations

from typing import Any, TypedDict


class AgentState(TypedDict, total=False):
    # 输入
    question: str
    today: str
    trace_id: str

    # 路由与槽位
    route: str
    route_reason: str
    confidence: float
    slots: dict[str, Any]
    scope_filters: dict[str, Any]

    # 取数结果
    metric_id: str
    metric_name: str
    footnote: str
    sql: str
    columns: list[str]
    rows: list[dict[str, Any]]
    series: list[dict[str, Any]]
    row_count: int
    unit: str
    attempts: int
    per_day_mean: bool
    prediction: dict[str, Any]
    anomalies: list[dict[str, Any]]
    forecast: dict[str, Any]
    guard: dict[str, Any]

    # 输出
    chart: dict[str, Any]
    critic: dict[str, Any]
    answer: str
    errors: list[str]
