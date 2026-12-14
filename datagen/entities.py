"""维表实体生成：剧集、分集、用户、剧集状态变更日志、渠道。

两条重要约定：
  1. `quality` / `pay_propensity` / `active_level` 属于"生成器内部参数"，**不写入 ODS**。
     否则下游分析可以直接用它们解释一切，等于给模型泄题。
  2. 剧集状态用变更日志（`ods_drama_status_log`）表达，而不是只存当前状态，
     这样 DWD 层才能做出真正可回溯的 SCD2 维表。
"""

from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pandas as pd

from datagen.config import (
    CHANNELS,
    CITY_TIER_WEIGHTS,
    GENRE_WEIGHTS,
    PROVINCES,
    BusinessRules,
    ScaleConfig,
)

DRAMA_PREFIX = {
    "都市情感": ["重生之", "离婚后我", "隐婚", "总裁的", "她的"],
    "逆袭爽剧": ["开局", "我在", "闪婚后", "退婚后我", "三年后我"],
    "古装": ["长安", "宫墙", "将军", "画中", "凤鸣"],
    "悬疑": ["第七个", "深夜", "失踪的", "疑案", "沉默的"],
    "家庭伦理": ["我妈", "老宅", "归来", "一家人", "外婆的"],
    "甜宠": ["暗恋", "心动", "竹马", "新婚", "初恋"],
    "其他": ["那年", "远方", "归途", "旧梦", "人间"],
}
DRAMA_SUFFIX = ["火了", "逆袭了", "的秘密", "不好惹", "翻盘了", "认出我", "上位记", "求放过"]
PRODUCERS = ["星光短剧", "橙子影业", "次元工坊", "麦浪传媒", "九州短剧", "微光文化", "青柚影视"]
ACTORS = ["林晚", "陈默", "苏念", "顾寒", "沈知", "许棠", "江野", "温言", "陆星", "何夕"]


def _weighted_choice(rng: np.random.Generator, mapping: dict[str, float], size: int) -> np.ndarray:
    keys = list(mapping)
    probs = np.array([mapping[k] for k in keys], dtype=float)
    probs = probs / probs.sum()
    return rng.choice(len(keys), size=size, p=probs).astype(np.int8)


def build_channels() -> pd.DataFrame:
    """渠道维表：静态配置，落 ODS 供 DWD 关联。"""
    return pd.DataFrame(
        {
            "channel_id": np.array([c.channel_id for c in CHANNELS], dtype=np.int8),
            "channel_name": [c.name for c in CHANNELS],
            "channel_type": [c.channel_type for c in CHANNELS],
            "volume_weight": np.array([c.volume_weight for c in CHANNELS], dtype=np.float32),
        }
    )


def drama_popularity_weights(
    rng: np.random.Generator, n: int, s: float, noise: float
) -> np.ndarray:
    """按排名构造幂律热度权重。

    先给每部剧抽一个质量分决定排名，再用 rank^-s 赋权并叠加对数正态扰动。
    这样既有"爆款集中"的形态，又不会出现完全由排名决定的机械分布。
    """
    quality = rng.beta(2.0, 5.0, size=n)
    order = np.argsort(-quality)
    rank = np.empty(n, dtype=np.int64)
    rank[order] = np.arange(1, n + 1)
    weight = rank.astype(float) ** (-s)
    weight *= rng.lognormal(mean=0.0, sigma=noise, size=n)
    return quality, weight / weight.sum()


def build_dramas(
    rng: np.random.Generator, cfg: ScaleConfig, br: BusinessRules
) -> tuple[pd.DataFrame, pd.DataFrame, np.ndarray, np.ndarray]:
    """返回 (剧集维表, 分集维表, 剧集热度权重, 剧集质量分)。"""
    n = cfg.drama_cnt
    quality, weight = drama_popularity_weights(rng, n, br.zipf_s, br.zipf_noise)

    genre_idx = _weighted_choice(rng, GENRE_WEIGHTS, n)
    genres = list(GENRE_WEIGHTS)
    genre_names = [genres[i] for i in genre_idx]

    episode_cnt = rng.integers(60, 121, size=n).astype(np.int16)
    # 上线日期分布在统计窗口前 120 天到窗口结束前 5 天
    online_offsets = rng.integers(-120, max(1, cfg.days - 5), size=n)
    online_dates = [cfg.start_date + timedelta(days=int(o)) for o in online_offsets]

    drama_ids = np.arange(1, n + 1, dtype=np.int32)
    names = []
    for i in range(n):
        g = genre_names[i]
        prefix = DRAMA_PREFIX[g][rng.integers(0, len(DRAMA_PREFIX[g]))]
        suffix = DRAMA_SUFFIX[rng.integers(0, len(DRAMA_SUFFIX))]
        names.append(f"{prefix}{suffix}")

    dramas = pd.DataFrame(
        {
            "drama_id": drama_ids,
            "drama_name": [f"{nm}·{i + 1:03d}" for i, nm in enumerate(names)],
            "genre": genre_names,
            "episode_cnt": episode_cnt,
            "online_date": online_dates,
            "producer": [PRODUCERS[i % len(PRODUCERS)] for i in rng.integers(0, 7, size=n)],
            "lead_actor": [ACTORS[i % len(ACTORS)] for i in rng.integers(0, 10, size=n)],
        }
    )
    dramas["online_date"] = pd.to_datetime(dramas["online_date"]).dt.date

    # 付费卡点：每部剧一个，落在行业常见区间
    pay_node = rng.integers(br.pay_node_min, br.pay_node_max + 1, size=n).astype(np.int16)

    ep_rows_drama: list[np.ndarray] = []
    ep_rows_no: list[np.ndarray] = []
    ep_rows_dur: list[np.ndarray] = []
    ep_rows_node: list[np.ndarray] = []
    for i in range(n):
        cnt = int(episode_cnt[i])
        nos = np.arange(1, cnt + 1, dtype=np.int16)
        ep_rows_drama.append(np.full(cnt, drama_ids[i], dtype=np.int32))
        ep_rows_no.append(nos)
        ep_rows_dur.append(rng.integers(60, 121, size=cnt).astype(np.int16))
        ep_rows_node.append((nos == pay_node[i]).astype(np.int8))

    drama_col = np.concatenate(ep_rows_drama)
    no_col = np.concatenate(ep_rows_no)
    episodes = pd.DataFrame(
        {
            "episode_id": drama_col.astype(np.int64) * 1000 + no_col.astype(np.int64),
            "drama_id": drama_col,
            "episode_no": no_col,
            "duration_sec": np.concatenate(ep_rows_dur),
            "is_pay_node": np.concatenate(ep_rows_node),
        }
    )
    return dramas, episodes, weight, quality, pay_node


def build_drama_status_log(
    rng: np.random.Generator, dramas: pd.DataFrame, cfg: ScaleConfig
) -> pd.DataFrame:
    """剧集状态变更日志（SCD2 的原料）。

    状态机：在架 -> (完结 | 下架) -> 复审中 -> 在架（少量剧目会二次上架）。
    """
    rows: list[dict] = []
    window_end = cfg.end_date
    for row in dramas.itertuples(index=False):
        start = max(row.online_date, cfg.start_date - timedelta(days=cfg.lookback_days))
        rows.append(
            {
                "drama_id": int(row.drama_id),
                "status": "在架",
                "effective_from": start,
                "change_reason": "首次上架",
            }
        )
        if start > window_end:
            continue
        # 15% 的剧会在窗口内状态变化
        if rng.random() < 0.15:
            gap = int(rng.integers(3, max(4, (window_end - start).days + 1)))
            changed = start + timedelta(days=min(gap, max(1, (window_end - start).days)))
            new_status = "下架" if rng.random() < 0.6 else "完结"
            rows.append(
                {
                    "drama_id": int(row.drama_id),
                    "status": new_status,
                    "effective_from": changed,
                    "change_reason": "合规复审" if new_status == "下架" else "全剧完结",
                }
            )
            if new_status == "下架" and rng.random() < 0.5:
                back = changed + timedelta(days=min(2, max(1, (window_end - changed).days)))
                rows.append(
                    {
                        "drama_id": int(row.drama_id),
                        "status": "在架",
                        "effective_from": back,
                        "change_reason": "复审通过重新上架",
                    }
                )
    log = pd.DataFrame(rows)
    log["effective_from"] = pd.to_datetime(log["effective_from"]).dt.date
    return log.sort_values(["drama_id", "effective_from"]).reset_index(drop=True)


def build_users(
    rng: np.random.Generator, cfg: ScaleConfig, br: BusinessRules
) -> tuple[pd.DataFrame, np.ndarray, np.ndarray, np.ndarray]:
    """返回 (用户维表, 渠道ID数组, 活跃层级倍率, 付费倾向)。

    活跃层级与付费倾向是内部参数，不进 ODS。
    """
    n = cfg.user_cnt
    tiers = list(CITY_TIER_WEIGHTS)
    city_idx = _weighted_choice(rng, CITY_TIER_WEIGHTS, n)
    prov_names = [p for p, _ in PROVINCES]
    prov_probs = np.array([w for _, w in PROVINCES], dtype=float)
    prov_probs = prov_probs / prov_probs.sum()
    prov_idx = rng.choice(len(prov_names), size=n, p=prov_probs)

    channel_ids = np.array([c.channel_id for c in CHANNELS], dtype=np.int8)
    channel_weights = np.array([c.volume_weight for c in CHANNELS], dtype=float)
    channel_weights = channel_weights / channel_weights.sum()
    user_channel = rng.choice(channel_ids, size=n, p=channel_weights).astype(np.int8)

    # 活跃分层：重度 8% / 中度 22% / 轻度 70%
    level_idx = rng.choice(3, size=n, p=[0.70, 0.22, 0.08])
    raw_mult = np.array([0.55, 1.10, 2.20], dtype=np.float32)[level_idx]
    # 归一化：保证全站平均留存严格等于留存曲线的期望值，而不是被分层结构压低
    mean_mult = float(np.dot(np.array([0.70, 0.22, 0.08]), np.array([0.55, 1.10, 2.20])))
    level_mult = (raw_mult / mean_mult).astype(np.float32)

    reg_offsets = rng.integers(-cfg.lookback_days, cfg.days, size=n)
    register_dates = [cfg.start_date + timedelta(days=int(o)) for o in reg_offsets]

    ages = np.clip(rng.normal(28, 7, size=n), 18, 55).astype(np.int8)
    gender = np.where(rng.random(n) < 0.58, "女", "男")
    device = np.where(rng.random(n) < 0.72, "Android", "iOS")
    member = np.where(rng.random(n) < 0.08, "会员", "非会员")

    users = pd.DataFrame(
        {
            "user_id": np.arange(1, n + 1, dtype=np.int32),
            "age": ages,
            "gender": gender,
            "city_tier": [tiers[i] for i in city_idx],
            "province": [prov_names[i] for i in prov_idx],
            "device_type": device,
            "register_date": register_dates,
            "member_type": member,
            "channel_id": user_channel,
        }
    )
    users["register_date"] = pd.to_datetime(users["register_date"]).dt.date

    pay_propensity = rng.beta(2.0, 8.0, size=n).astype(np.float32)
    return users, user_channel, level_mult, pay_propensity


def build_channel_quality_maps() -> tuple[np.ndarray, np.ndarray]:
    """返回按 channel_id 索引的 质量倍率 / 留存倍率 数组（长度 6，索引 0 占位）。"""
    q = np.ones(6, dtype=np.float32)
    r = np.ones(6, dtype=np.float32)
    for c in CHANNELS:
        q[c.channel_id] = c.quality_mult
        r[c.channel_id] = c.retention_mult
    return q, r


def date_range(cfg: ScaleConfig) -> list[date]:
    return [date.fromordinal(cfg.start_date.toordinal() + i) for i in range(cfg.days)]
