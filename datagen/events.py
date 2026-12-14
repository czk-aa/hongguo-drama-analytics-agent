"""行为事件生成：播放、会话、互动、付费、广告曝光。

核心是"一条观看链路"的建模：
    用户 -> 选剧(Zipf) -> 从第几集开始 -> 连看几集 -> 撞上付费卡点 -> 付费或流失

链路一旦撞上卡点且未付费就中断，这正是短剧行业"第 8-15 集断崖"的成因，也是本仿真
数据最有说服力的地方。所有环节都用 numpy 批量展开，避免逐事件 Python 循环。
"""

from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd

from datagen.config import CHANNELS, BusinessRules, ScaleConfig
from datagen.entities import build_channel_quality_maps

# 分时权重：早高峰、午间小高峰、晚 19-23 点占全天约 42%
HOUR_WEIGHTS = np.array(
    [
        0.4,
        0.2,
        0.15,
        0.1,
        0.1,
        0.15,
        0.4,
        0.9,
        1.2,
        1.0,
        0.95,
        1.1,
        1.6,
        1.3,
        1.0,
        0.95,
        1.0,
        1.2,
        1.7,
        2.6,
        3.4,
        3.6,
        3.1,
        1.8,
    ],
    dtype=float,
)
HOUR_WEIGHTS = HOUR_WEIGHTS / HOUR_WEIGHTS.sum()

PLAY_COLUMNS = [
    "event_id",
    "user_id",
    "drama_id",
    "episode_no",
    "event_time",
    "play_duration",
    "position_end",
    "is_finish",
    "is_skip",
    "channel_id",
    "device_type",
    "province",
]
SESSION_COLUMNS = [
    "session_id",
    "user_id",
    "drama_id",
    "channel_id",
    "start_time",
    "duration_sec",
    "play_cnt",
]
INTERACTION_COLUMNS = [
    "event_id",
    "user_id",
    "drama_id",
    "episode_no",
    "event_time",
    "interaction_type",
]
PAY_COLUMNS = [
    "order_id",
    "user_id",
    "drama_id",
    "episode_no",
    "order_time",
    "amount_cny",
    "pay_type",
    "is_pay_node_order",
    "status",
]
AD_COLUMNS = ["exposure_id", "user_id", "channel_id", "event_time", "is_click", "revenue_cny"]


def build_availability(status_log: pd.DataFrame, dates: list[date], drama_cnt: int) -> np.ndarray:
    """返回 (天数, 剧集数) 布尔矩阵：当日是否在架。

    用状态变更日志逐日推进，而不是只看当前状态——这样"下架后重新上架"的剧在
    断更期间不会产生播放，符合真实业务。
    """
    mat = np.zeros((len(dates), drama_cnt + 1), dtype=bool)
    grouped = [
        (int(drama_id), grp.sort_values("effective_from"))
        for drama_id, grp in status_log.groupby("drama_id")
    ]
    for i, day in enumerate(dates):
        for drama_id, grp in grouped:
            eff = grp[grp["effective_from"] <= day]
            if not eff.empty and eff.iloc[-1]["status"] == "在架":
                mat[i, drama_id] = True
    return mat[:, 1:]


def _active_mask(
    rng: np.random.Generator,
    br: BusinessRules,
    day: date,
    register_ordinals: np.ndarray,
    level_mult: np.ndarray,
    channel_ret: np.ndarray,
    user_channel: np.ndarray,
) -> np.ndarray:
    """当日活跃用户。新注册用户当日必然活跃，老用户按幂律留存概率回访。"""
    age = day.toordinal() - register_ordinals
    eligible = age >= 0
    if not eligible.any():
        return np.zeros_like(eligible)

    a = np.clip(age, 0, None).astype(float)
    p = br.retention_a * (a + 1.0) ** (-br.retention_b)
    p = p * level_mult * channel_ret[user_channel]
    p = np.where(a == 0, 1.0, np.minimum(p, 0.95))
    return (rng.random(p.shape[0]) < p) & eligible


def _expand_chains(chain_len: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """把"每条链看几集"展开成逐事件的 (链索引, 链内偏移)。"""
    total = int(chain_len.sum())
    chain_idx = np.repeat(np.arange(chain_len.shape[0]), chain_len)
    offsets = np.arange(total) - np.repeat(np.cumsum(chain_len) - chain_len, chain_len)
    return chain_idx, offsets


def _times(rng: np.random.Generator, day: date, n: int) -> np.ndarray:
    """按分时权重生成时间戳（向量化，避免 5 万次 datetime 构造）。"""
    hours = rng.choice(24, size=n, p=HOUR_WEIGHTS)
    minutes = rng.integers(0, 60, size=n)
    base = np.datetime64(day, "D")
    stamps = base + hours.astype("timedelta64[h]") + minutes.astype("timedelta64[m]")
    return stamps.astype("datetime64[s]")


def generate_day(
    rng: np.random.Generator,
    cfg: ScaleConfig,
    br: BusinessRules,
    day: date,
    dramas: pd.DataFrame,
    ep_durations: list[np.ndarray],
    pay_node: np.ndarray,
    quality: np.ndarray,
    drama_weight: np.ndarray,
    avail_row: np.ndarray,
    fav_drama: np.ndarray,
    users: pd.DataFrame,
    level_mult: np.ndarray,
    pay_propensity: np.ndarray,
    paid_flags: np.ndarray,
) -> dict[str, pd.DataFrame]:
    """生成单日全部事实数据。"""
    n_drama = len(dramas)
    channel_qual, channel_ret = build_channel_quality_maps()
    # 渠道留存倍率归一化：保证渠道加权平均为 1，不整体抬高或压低留存曲线
    chan_w = np.zeros(6, dtype=np.float32)
    for c in CHANNELS:
        chan_w[c.channel_id] = c.volume_weight
    channel_ret = channel_ret / float((channel_ret * chan_w).sum())

    user_channel = users["channel_id"].to_numpy()
    register_ordinals = users["register_date"].map(date.toordinal).to_numpy()
    active = _active_mask(rng, br, day, register_ordinals, level_mult, channel_ret, user_channel)
    active_idx = np.flatnonzero(active)
    if active_idx.size == 0:
        return {}

    # --- 1. 选剧：仅在架剧集参与，按幂律热度抽样 ---
    w = np.where(avail_row, drama_weight, 0.0)
    if w.sum() <= 0:
        return {}
    w = w / w.sum()

    chains_per_user = 1 + (rng.random(active_idx.size) < 0.32).astype(np.int8)
    chain_user = np.repeat(active_idx, chains_per_user)
    n_chain = chain_user.size

    chain_drama = rng.choice(n_drama, size=n_chain, p=w).astype(np.int32)
    # 剧集黏性：真实短剧用户会连续几天追同一部剧，而不是每天随机换。
    # 少了这一层，追剧率会低到 1%，明显不符合行业形态。
    follow = rng.random(n_chain) < 0.55
    fav = fav_drama[chain_user]
    chain_drama = np.where(follow & avail_row[np.minimum(fav, n_drama - 1)], fav, chain_drama)
    chain_drama = chain_drama.astype(np.int32)
    chain_quality = quality[chain_drama]

    # --- 2. 起始集与连看集数 ---
    episode_cnt = dramas["episode_cnt"].to_numpy().astype(np.int32)
    ep_total = episode_cnt[chain_drama]
    start_at_1 = rng.random(n_chain) < 0.72
    start_ep = np.where(
        start_at_1, 1, np.clip(rng.integers(2, 16, size=n_chain), 1, ep_total)
    ).astype(np.int32)

    base_len = 5.0 * level_mult[chain_user] * channel_qual[user_channel[chain_user]]
    base_len = base_len * (0.75 + 0.5 * chain_quality)
    chain_len = 1 + rng.poisson(np.clip(base_len, 0.5, 40))
    chain_len = np.maximum(np.minimum(chain_len, ep_total - start_ep + 1), 1).astype(np.int32)

    ev_chain, ev_off = _expand_chains(chain_len)
    ev_user = chain_user[ev_chain]
    ev_drama = chain_drama[ev_chain]
    ev_ep = start_ep[ev_chain] + ev_off
    ev_node = pay_node[ev_drama]

    # --- 3. 付费卡点：链条上首个到达卡点的事件即"决策点" ---
    node_hits = np.flatnonzero(ev_ep >= ev_node)
    first_node_off = np.full(n_chain, np.iinfo(np.int32).max, dtype=np.int32)
    if node_hits.size:
        best = np.full(n_chain, node_hits.size, dtype=np.int64)
        np.minimum.at(best, ev_chain[node_hits], ev_off[node_hits])
        has_node = best < node_hits.size
        first_node_off[has_node] = best[has_node]

    has_node_chain = first_node_off < np.iinfo(np.int32).max
    already_paid = paid_flags[chain_user]
    cvr = rng.uniform(br.pay_cvr_min, br.pay_cvr_max, size=n_chain)
    cvr = cvr * (0.6 + 1.6 * pay_propensity[chain_user]) * (0.7 + 0.9 * chain_quality)
    will_pay = has_node_chain & ~already_paid & (rng.random(n_chain) < np.clip(cvr, 0.0, 0.6))

    # 未付费的链在卡点处截断；部分用户可用"免费券/看广告解锁"多看 1-3 集，
    # 否则断崖会比真实业务夸张（真实断崖是"跌一半"，不是"跌到没有"）
    free_extra = np.where(
        ~will_pay & has_node_chain,
        (rng.random(n_chain) < br.free_unlock_share).astype(np.int32)
        * rng.integers(br.free_unlock_ep_min, br.free_unlock_ep_max, size=n_chain),
        0,
    )
    cutoff = np.where(
        will_pay, chain_len - 1, np.minimum(first_node_off + free_extra, chain_len - 1)
    )
    keep = ev_off <= cutoff[ev_chain]
    ev_user, ev_drama, ev_ep = ev_user[keep], ev_drama[keep], ev_ep[keep]
    ev_chain, ev_off = ev_chain[keep], ev_off[keep]
    if ev_user.size == 0:
        return {}

    # --- 4. 观看时长与完播 ---
    ep_dur = np.empty(ev_drama.size, dtype=np.int32)
    for drama_idx in np.unique(ev_drama):
        durs = ep_durations[int(drama_idx)]
        mask = ev_drama == drama_idx
        ep_dur[mask] = durs[np.clip(ev_ep[mask] - 1, 0, durs.size - 1)]

    p_finish = (
        0.25
        * channel_qual[user_channel[ev_user]]
        * (0.7 + 0.7 * quality[ev_drama])
        * (0.85 + 0.3 * rng.random(ev_user.size))
    )
    p_finish = np.clip(p_finish, 0.05, 0.85)
    p_bounce = np.clip(0.30 * (1.0 - channel_qual[user_channel[ev_user]] * 0.5), 0.03, 0.4)

    u = rng.random(ev_user.size)
    is_finish = (u < p_finish).astype(np.int8)
    is_bounce = (u >= p_finish) & (rng.random(ev_user.size) < p_bounce)

    factor = rng.uniform(0.15, 0.92, size=ev_user.size)
    play_duration = np.where(
        is_finish == 1,
        ep_dur,
        np.where(
            is_bounce, rng.integers(1, 3, size=ev_user.size), (ep_dur * factor).astype(np.int32)
        ),
    ).astype(np.int32)
    play_duration = np.maximum(play_duration, 1)
    is_skip = ((is_finish == 0) & (rng.random(ev_user.size) < 0.18)).astype(np.int8)

    event_time = _times(rng, day, ev_user.size)
    seq = np.arange(ev_user.size)
    uid = users["user_id"].to_numpy()[ev_user]
    did = dramas["drama_id"].to_numpy()[ev_drama]

    play = pd.DataFrame(
        {
            "event_id": [f"{day:%Y%m%d}-{i:09d}" for i in seq],
            "user_id": uid,
            "drama_id": did,
            "episode_no": ev_ep.astype(np.int16),
            "event_time": event_time,
            "play_duration": play_duration,
            "position_end": play_duration,
            "is_finish": is_finish,
            "is_skip": is_skip,
            "channel_id": user_channel[ev_user].astype(np.int8),
            "device_type": users["device_type"].to_numpy()[ev_user],
            "province": users["province"].to_numpy()[ev_user],
        }
    )

    # --- 5. 会话：一条观看链即一次会话 ---
    live_chains, inv = np.unique(ev_chain, return_inverse=True)
    sess_play_cnt = np.bincount(inv, minlength=live_chains.size).astype(np.int32)
    sess_duration = np.bincount(inv, weights=play_duration, minlength=live_chains.size).astype(
        np.int32
    )
    session = pd.DataFrame(
        {
            "session_id": [f"{day:%Y%m%d}-s{i:09d}" for i in range(live_chains.size)],
            "user_id": uid[np.searchsorted(ev_chain, live_chains)],
            "drama_id": did[np.searchsorted(ev_chain, live_chains)],
            "channel_id": play["channel_id"].to_numpy()[np.searchsorted(ev_chain, live_chains)],
            "start_time": event_time[np.searchsorted(ev_chain, live_chains)],
            "duration_sec": sess_duration,
            "play_cnt": sess_play_cnt,
        }
    )

    # --- 6. 互动：只在完播事件上发生，比率随剧集质量放大 ---
    q = quality[ev_drama]
    finish_mask = is_finish == 1
    inter_frames = []
    cursor = 0
    for itype, prob in (
        ("like", br.like_rate_base * (0.6 + 1.4 * q)),
        ("comment", br.comment_rate_base * (0.5 + 2.0 * q)),
        ("collect", br.comment_rate_base * (0.8 + 1.5 * q)),
        ("share", br.share_rate_base * (0.4 + 2.2 * q)),
    ):
        sel = np.flatnonzero(finish_mask & (rng.random(ev_user.size) < prob))
        if sel.size == 0:
            continue
        inter_frames.append(
            pd.DataFrame(
                {
                    "event_id": [f"{day:%Y%m%d}-i{cursor + k:09d}" for k in range(sel.size)],
                    "user_id": uid[sel],
                    "drama_id": did[sel],
                    "episode_no": ev_ep[sel].astype(np.int16),
                    "event_time": event_time[sel],
                    "interaction_type": itype,
                }
            )
        )
        cursor += sel.size

    interaction = (
        pd.concat(inter_frames, ignore_index=True)
        if inter_frames
        else pd.DataFrame(columns=INTERACTION_COLUMNS)
    )

    # --- 7. 付费订单：本日决定付费的链各产生 1 笔 ---
    pay_chain = np.flatnonzero(will_pay)
    if pay_chain.size:
        pu = chain_user[pay_chain]
        is_member = rng.random(pay_chain.size) < 0.18
        refunded = rng.random(pay_chain.size) < br.refund_rate
        pay_order = pd.DataFrame(
            {
                "order_id": [f"{day:%Y%m%d}-o{k:09d}" for k in range(pay_chain.size)],
                "user_id": users["user_id"].to_numpy()[pu],
                "drama_id": dramas["drama_id"].to_numpy()[chain_drama[pay_chain]],
                "episode_no": np.minimum(
                    start_ep[pay_chain] + first_node_off[pay_chain], ep_total[pay_chain]
                ).astype(np.int16),
                "order_time": _times(rng, day, pay_chain.size),
                "amount_cny": np.where(is_member, br.member_price_cny, br.unlock_price_cny).astype(
                    np.float32
                ),
                "pay_type": np.where(is_member, "member", "unlock"),
                "is_pay_node_order": np.ones(pay_chain.size, dtype=np.int8),
                "status": np.where(refunded, "refunded", "paid"),
            }
        )
        paid_flags[pu] = True
    else:
        pay_order = pd.DataFrame(columns=PAY_COLUMNS)

    # --- 8. 广告曝光：变现侧，约 55% 播放触发 ---
    ad_sel = np.flatnonzero(rng.random(ev_user.size) < 0.55)
    n_ad = ad_sel.size
    ad_exposure = pd.DataFrame(
        {
            "exposure_id": [f"{day:%Y%m%d}-a{k:09d}" for k in range(n_ad)],
            "user_id": uid[ad_sel],
            "channel_id": user_channel[ev_user[ad_sel]].astype(np.int8),
            "event_time": event_time[ad_sel],
            "is_click": (rng.random(n_ad) < br.ad_ctr).astype(np.int8),
            "revenue_cny": np.full(n_ad, br.ad_ecpm_cny / 1000.0, dtype=np.float32),
        }
    )

    return {
        "ods_play_event": play,
        "ods_session": session,
        "ods_interaction": interaction,
        "ods_pay_order": pay_order,
        "ods_ad_exposure": ad_exposure,
    }


def generate_campaign_cost(
    rng: np.random.Generator,
    cfg: ScaleConfig,
    br: BusinessRules,
    day: date,
    spread: pd.DataFrame,
) -> pd.DataFrame:
    """投放消耗：按渠道的曝光与新增用户反推消耗，保证 ROI 落在合理区间。

    这里用"倒推"而不是独立随机：先有渠道侧的新增量，再乘单位获客成本，这样
    ROI = 归因收入 / 消耗 才不会出现荒谬值（这是纯随机生成最常见的败笔）。
    """
    if spread.empty:
        return pd.DataFrame(
            columns=[
                "dt",
                "channel_id",
                "campaign_id",
                "spend_cny",
                "new_pay_user_cnt",
                "revenue_cny",
            ]
        )
    rows = []
    for row in spread.itertuples(index=False):
        # 单位获客成本：搜索意图最强最贵，社交裂变最便宜（按新客计）
        cac = {1: 2.1, 2: 3.6, 3: 0.9, 4: 1.7, 5: 2.4}.get(int(row.channel_id), 2.0)
        cac *= rng.uniform(0.85, 1.18)
        spend = round(float(row.new_user_cnt) * cac, 2)
        # 归因收入按"新客首周价值"估算：付费贡献 + 广告变现贡献。
        # 与 ARPU×活跃天数 同量级，这样 ROI 才会落在 0.5~1.1 的真实区间，
        # 而不是随机造出一个 0.05 或 8.0 的荒谬值。
        arppu = rng.uniform(2.0, 5.5)
        revenue = round(float(row.new_pay_user_cnt) * arppu + float(row.new_user_cnt) * 0.85, 2)
        for campaign in range(1, 3):
            rows.append(
                {
                    "dt": day,
                    "channel_id": int(row.channel_id),
                    "campaign_id": int(row.channel_id) * 100 + campaign,
                    "spend_cny": round(spend / 2, 2),
                    "new_pay_user_cnt": round(row.new_pay_user_cnt / 2),
                    "revenue_cny": round(revenue / 2, 2),
                }
            )
    return pd.DataFrame(rows)


def build_ops_action(
    rng: np.random.Generator, cfg: ScaleConfig, br: BusinessRules, day: date, launch_cnt: int
) -> pd.DataFrame:
    """运营动作：上新、推送、活动。用于给异常归因提供"我们自己的动作"对照组。"""
    push_sent = int(rng.integers(120_000, 260_000))
    rows = [
        {
            "dt": day,
            "action_type": "launch",
            "drama_id": 0,
            "new_drama_cnt": int(launch_cnt),
            "push_sent_cnt": 0,
            "push_arrive_cnt": 0,
            "activity_uv": 0,
            "activity_participate_uv": 0,
            "ab_group": "none",
        },
        {
            "dt": day,
            "action_type": "push",
            "drama_id": 0,
            "new_drama_cnt": 0,
            "push_sent_cnt": push_sent,
            "push_arrive_cnt": int(push_sent * rng.uniform(0.86, 0.95)),
            "activity_uv": 0,
            "activity_participate_uv": 0,
            "ab_group": "none",
        },
    ]
    if rng.random() < 0.45:
        uv = int(rng.integers(40_000, 180_000))
        rows.append(
            {
                "dt": day,
                "action_type": "activity",
                "drama_id": 0,
                "new_drama_cnt": 0,
                "push_sent_cnt": 0,
                "push_arrive_cnt": 0,
                "activity_uv": uv,
                "activity_participate_uv": int(uv * rng.uniform(0.12, 0.28)),
                "ab_group": "B" if rng.random() < 0.5 else "A",
            }
        )
    return pd.DataFrame(rows)
