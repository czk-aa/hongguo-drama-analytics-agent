"""生成器参数：规模配置 + 业务规律参数。

所有可调参数集中在此，命令行可覆盖规模；规律参数不建议随意改，因为 `rules.py`
中的断言区间是按这些参数反推出来的，改了参数就要同步复核断言区间。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date


@dataclass(frozen=True)
class ChannelDef:
    """渠道定义。

    volume_weight  渠道带来的用户占比（渠道间互斥，和为 1）
    quality_mult   内容质量倍率：影响完播率与观看深度（信息流最差）
    retention_mult 留存倍率：影响回访概率（社交分享最好）
    """

    channel_id: int
    name: str
    channel_type: str
    volume_weight: float
    quality_mult: float
    retention_mult: float


# 真实短剧投放结构：信息流占大头但质量最差；搜索量小但意图明确；社交分享留存最好
CHANNELS: tuple[ChannelDef, ...] = (
    ChannelDef(1, "信息流-热剧推荐", "feed", 0.46, 0.62, 1.00),
    ChannelDef(2, "搜索", "search", 0.09, 1.18, 0.95),
    ChannelDef(3, "社交分享", "share", 0.16, 1.32, 1.25),
    ChannelDef(4, "站内推荐", "inapp", 0.24, 0.92, 1.05),
    ChannelDef(5, "其他", "other", 0.05, 0.80, 0.90),
)

GENRE_WEIGHTS: dict[str, float] = {
    "都市情感": 0.28,
    "逆袭爽剧": 0.20,
    "古装": 0.14,
    "悬疑": 0.12,
    "家庭伦理": 0.10,
    "甜宠": 0.09,
    "其他": 0.07,
}

CITY_TIER_WEIGHTS: dict[str, float] = {
    "一线": 0.07,
    "新一线": 0.13,
    "二线": 0.25,
    "三线及以下": 0.55,
}

PROVINCES: tuple[tuple[str, float], ...] = (
    ("广东", 0.11),
    ("江苏", 0.08),
    ("浙江", 0.07),
    ("山东", 0.07),
    ("河南", 0.07),
    ("四川", 0.06),
    ("河北", 0.05),
    ("湖南", 0.05),
    ("湖北", 0.05),
    ("安徽", 0.04),
    ("福建", 0.04),
    ("北京", 0.03),
    ("上海", 0.03),
    ("陕西", 0.03),
    ("辽宁", 0.03),
    ("其他", 0.19),
)


@dataclass(frozen=True)
class ScaleConfig:
    """规模配置。默认值是 30 天基线（约 500 万播放事件），可线性放量到 6 个月。

    注意：用户数不是"越多越真实"。用户数与 DAU 的关系应保持在合理量级，
    否则留存矩阵会因为样本稀疏而出现噪声。默认 20 万注册用户对应约 3 万 DAU。
    """

    seed: int = 20261214
    start_date: date = date(2026, 1, 1)
    days: int = 30
    drama_cnt: int = 800
    user_cnt: int = 200_000
    # 每日会话数倍率：用于整体调节事件量级，不改变业务形态
    volume_factor: float = 1.0
    lookback_days: int = 180  # 用户注册日期回溯窗口

    @property
    def end_date(self) -> date:
        return date.fromordinal(self.start_date.toordinal() + self.days - 1)


@dataclass(frozen=True)
class BusinessRules:
    """业务规律参数。

    retention: r(d) = a * (d + 1) ^ -b，d 为注册后第 d 天。
        取 a=0.79, b=0.661 是为了让 r(1)=0.50、r(7)=0.20、r(30)=0.08，
        直接对齐短剧行业的次日/七日/三十日留存形态（先定曲线再反解参数，
        而不是先拍参数再看曲线|结果对不上）。
    """

    zipf_s: float = 0.95  # 剧集热度分布指数，越大越集中
    zipf_noise: float = 0.22  # 热度扰动强度，避免分布过于"完美"
    retention_a: float = 0.83
    retention_b: float = 0.661
    # 付费卡点：行业通常把前 6-7 集免费，第 8-15 集开始收费
    pay_node_min: int = 8
    pay_node_max: int = 15
    # 卡点单集转化率区间（到达卡点的人里有多少付费）
    pay_cvr_min: float = 0.050
    pay_cvr_max: float = 0.090
    # 未付费但通过"免费券/看广告解锁"继续观看的比例，用来避免断崖过于夸张
    free_unlock_share: float = 0.20
    free_unlock_ep_min: int = 1
    free_unlock_ep_max: int = 4
    # 有效播放门槛（秒）
    valid_play_sec: int = 3
    # 周内节律
    weekend_lift: float = 1.18
    # 晚高峰（19:00-23:00）播放占比
    prime_time_share: float = 0.42
    # 分享率相对完播率的子线性系数（K 因子 < 1，自然衰减）
    share_rate_base: float = 0.012
    like_rate_base: float = 0.035
    comment_rate_base: float = 0.004
    # 广告
    ad_exposure_per_play: float = 1.15
    ad_ecpm_cny: float = 28.0
    ad_ctr: float = 0.032
    # 定价
    unlock_price_cny: float = 2.5
    member_price_cny: float = 19.9
    refund_rate: float = 0.018
    genres: tuple[str, ...] = field(default_factory=lambda: tuple(GENRE_WEIGHTS))

    def retention(self, day_n: int) -> float:
        """注册后第 day_n 天的回访概率。"""
        return min(1.0, self.retention_a * (day_n + 1) ** (-self.retention_b))
