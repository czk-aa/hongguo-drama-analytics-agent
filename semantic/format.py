"""指标展示格式与维度中文名。

看板、Agent 回答、CLI 都从这里取，避免三处各拼一套导致同一个数显示成两种样子。
"""

from __future__ import annotations

from typing import Any

DIM_LABELS: dict[str, str] = {
    "dt": "日期",
    "drama_id": "剧集",
    "genre": "题材",
    "channel_id": "渠道",
    "city_tier": "城市层级",
    "device_type": "设备",
    "pay_type": "付费类型",
    "action_type": "动作类型",
    "campaign_id": "投放计划",
    "is_pay_node": "卡点集",
    "episode_no": "集序号",
}


def fmt_value(value: Any, unit: str) -> str:
    """按指标单位格式化数值；None 统一显示为破折号，不伪造 0。"""
    if value is None:
        return "—"
    try:
        v = float(value)
    except (TypeError, ValueError):
        return str(value)
    if unit == "ratio":
        return f"{v * 100:.2f}%"
    if unit == "cnt":
        return f"{v:,.0f}"
    if unit == "cny":
        return f"¥{v:,.2f}"
    if unit == "sec":
        return f"{v:.1f} 秒"
    if unit == "times":
        return f"{v:.2f} 次"
    if unit == "days":
        return f"{v:.1f} 天"
    return f"{v:,.4f}"
