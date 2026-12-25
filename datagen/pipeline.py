"""生成主流程：维表 → 逐日事实 → 传播/投放/运营聚合落 ODS。

为什么逐日生成而不是一次性生成：30 天约 500 万播放事件，全量驻留内存会到 GB 级，
而按天落盘后内存峰值只与单日量级相关。这也是 Drop-into-lake 的标准做法。
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import date

import numpy as np
import pandas as pd

from datagen.config import BusinessRules, ScaleConfig
from datagen.entities import (
    build_channels,
    build_drama_status_log,
    build_dramas,
    build_users,
    date_range,
)
from datagen.events import (
    build_availability,
    build_ops_action,
    generate_campaign_cost,
    generate_day,
)
from datagen.writer import ParquetLake

DIM_TABLES = ("ods_channel", "ods_drama", "ods_episode", "ods_user", "ods_drama_status_log")
FACT_TABLES = (
    "ods_play_event",
    "ods_session",
    "ods_interaction",
    "ods_pay_order",
    "ods_ad_exposure",
    "ods_spread",
    "ods_campaign_cost",
    "ods_ops_action",
)


@dataclass
class GenStats:
    days: int = 0
    rows: dict[str, int] = field(default_factory=dict)
    elapsed_sec: float = 0.0

    @property
    def total_events(self) -> int:
        return sum(self.rows.get(t, 0) for t in ("ods_play_event",))

    def as_dict(self) -> dict:
        return {"days": self.days, "rows": self.rows, "elapsed_sec": round(self.elapsed_sec, 1)}


def _new_users_by_channel(
    users: pd.DataFrame, days: list[date], channel_cnt: int = 6
) -> dict[date, np.ndarray]:
    """每日各渠道新增用户数（一次性预聚合，避免逐日扫描用户表）。"""
    reg = users["register_date"].to_numpy()
    ch = users["channel_id"].to_numpy()
    out: dict[date, np.ndarray] = {}
    for d in days:
        mask = reg == d
        out[d] = np.bincount(ch[mask], minlength=channel_cnt)[:channel_cnt]
    return out


def _spread(
    day: date,
    ad_exposure: pd.DataFrame,
    interaction: pd.DataFrame,
    channel_by_uid: np.ndarray,
    new_users: np.ndarray,
    pay_user_channels: np.ndarray,
) -> pd.DataFrame:
    """传播数据：外部平台视角的曝光/点击/新增/分享汇总。"""
    n_ch = 6
    exposure = np.bincount(ad_exposure["channel_id"].to_numpy(), minlength=n_ch)[:n_ch]
    click = np.bincount(
        ad_exposure.loc[ad_exposure["is_click"] == 1, "channel_id"].to_numpy(), minlength=n_ch
    )[:n_ch]

    share_mask = interaction["interaction_type"] == "share"
    share_uid = interaction.loc[share_mask, "user_id"].to_numpy()
    share_cnt = (
        np.bincount(channel_by_uid[share_uid - 1], minlength=n_ch)[:n_ch]
        if share_uid.size
        else np.zeros(n_ch, dtype=np.int64)
    )

    new_pay = np.bincount(pay_user_channels, minlength=n_ch)[:n_ch]
    rows = []
    for cid in range(1, n_ch):
        rows.append(
            {
                "dt": day,
                "channel_id": cid,
                "exposure_cnt": int(exposure[cid]),
                "click_cnt": int(click[cid]),
                "new_user_cnt": int(new_users[cid]),
                "share_cnt": int(share_cnt[cid]),
                # 分享链路的自传播：只有社交分享渠道产生分享拉新
                "share_new_user_cnt": int(new_users[cid] * 0.62) if cid == 3 else 0,
                "new_pay_user_cnt": int(new_pay[cid]),
            }
        )
    return pd.DataFrame(rows)


def run_generation(
    cfg: ScaleConfig,
    br: BusinessRules,
    lake: ParquetLake,
    clean: bool = True,
    write_dims: bool = True,
    write_facts: bool = True,
) -> GenStats:
    """生成一批仿真数据。

    ``write_dims`` / ``write_facts`` 用于日增量场景：
    维表（剧、用户、渠道）是**整体 snapshot 覆盖写**，且内容随 cfg 的日期窗口重新随机，
    所以增量补数时必须 ``write_dims=False``，否则会把历史维表改写成新的一批，
    导致已落盘的事实数据挂在"不存在的剧"上。事实表按 dt 分区覆盖写，可安全逐日追加。
    """
    stats = GenStats()
    t0 = time.perf_counter()
    rng = np.random.default_rng(cfg.seed)

    if clean:
        lake.clear_layer("ods")

    # ---------- 1. 维表 ----------
    dramas, episodes, drama_weight, quality, pay_node = build_dramas(rng, cfg, br)
    users, user_channel, level_mult, pay_propensity = build_users(rng, cfg, br)
    status_log = build_drama_status_log(rng, dramas, cfg)
    channels = build_channels()

    for name, frame in (
        ("ods_channel", channels),
        ("ods_drama", dramas),
        ("ods_episode", episodes),
        ("ods_user", users),
        ("ods_drama_status_log", status_log),
    ):
        if write_dims:
            stats.rows[name] = lake.write("ods", name, frame, dt=None)
        else:
            stats.rows[name] = 0

    # 分集时长按"剧集下标"组织（0 基），与选剧时的 0 基索引对齐
    ep_durations = [
        grp.sort_values("episode_no")["duration_sec"].to_numpy()
        for _, grp in episodes.groupby("drama_id", sort=True)
    ]

    # ---------- 2. 逐日事实 ----------
    days = date_range(cfg)
    avail = build_availability(status_log, days, cfg.drama_cnt)
    new_by_day = _new_users_by_channel(users, days)
    channel_by_uid = user_channel
    paid_flags = np.zeros(cfg.user_cnt, dtype=bool)
    # 每个用户固定一部"常追剧"，一天内不重新抽签，保证跨天追更是连续行为
    fav_drama = rng.choice(cfg.drama_cnt, size=cfg.user_cnt, p=drama_weight).astype(np.int32)
    online_ord = dramas["online_date"].map(date.toordinal).to_numpy()

    for i, d in enumerate(days):
        day_frames = generate_day(
            rng=rng,
            cfg=cfg,
            br=br,
            day=d,
            dramas=dramas,
            ep_durations=ep_durations,
            pay_node=pay_node,
            quality=quality,
            drama_weight=drama_weight,
            avail_row=avail[i],
            fav_drama=fav_drama,
            users=users,
            level_mult=level_mult,
            pay_propensity=pay_propensity,
            paid_flags=paid_flags,
        )
        dt = d.isoformat()
        if not day_frames:
            continue

        if not write_facts:
            stats.days = i + 1
            continue

        for name, frame in day_frames.items():
            stats.rows[name] = stats.rows.get(name, 0) + lake.write("ods", name, frame, dt)

        pay_ch = channel_by_uid[day_frames["ods_pay_order"]["user_id"].to_numpy() - 1]
        spread = _spread(
            d,
            day_frames["ods_ad_exposure"],
            day_frames["ods_interaction"],
            channel_by_uid,
            new_by_day[d],
            pay_ch,
        )
        stats.rows["ods_spread"] = stats.rows.get("ods_spread", 0) + lake.write(
            "ods", "ods_spread", spread, dt
        )

        cost = generate_campaign_cost(rng, cfg, br, d, spread)
        stats.rows["ods_campaign_cost"] = stats.rows.get("ods_campaign_cost", 0) + lake.write(
            "ods", "ods_campaign_cost", cost, dt
        )

        launch_cnt = int(np.sum(online_ord <= d.toordinal()) - np.sum(online_ord < d.toordinal()))
        ops = build_ops_action(rng, cfg, br, d, launch_cnt)
        stats.rows["ods_ops_action"] = stats.rows.get("ods_ops_action", 0) + lake.write(
            "ods", "ods_ops_action", ops, dt
        )

        stats.days = i + 1

    stats.elapsed_sec = time.perf_counter() - t0
    return stats
