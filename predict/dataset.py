"""训练集构建：特征窗口与标签窗口严格分离。

    day 0 ~ day {feature_days-1}   特征（前 3 天表现）
    day {feature_days} ~ day {feature_days+label_days-1}   标签（后续播放是否进 Top10%）

标签不看特征窗口，特征也不看标签窗口，从构造上杜绝"用未来预测过去"。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd

from semantic.cli import _connect

FEATURE_COLUMNS = [
    "f_play_d1",
    "f_play_d2",
    "f_play_d3",
    "f_play_3d",
    "f_play_uv_3d",
    "f_finish_rate",
    "f_bounce_rate",
    "f_skip_rate",
    "f_interaction_3d",
    "f_binge_rate",
    "f_channel_cnt",
    "f_growth_d2",
    "f_growth_d3",
    "episode_cnt",
    "first_dow",
]

SQL_TEMPLATE = """
WITH first_play AS (
    SELECT drama_id, min(dt) AS first_dt
    FROM ads_content_drama_daily
    GROUP BY 1
),
base AS (
    SELECT
        a.drama_id,
        f.first_dt,
        date_diff('day', f.first_dt, a.dt) AS day_n,
        a.channel_id,
        a.play_cnt,
        a.play_uv,
        a.valid_play_cnt,
        a.finish_cnt,
        a.bounce_3s_cnt,
        a.skip_cnt,
        a.like_cnt,
        a.comment_cnt,
        a.share_cnt,
        a.binge_uv,
        a.view_uv
    FROM ads_content_drama_daily AS a
    INNER JOIN first_play AS f USING (drama_id)
),
agg AS (
    SELECT
        drama_id,
        first_dt,
        sum(play_cnt) FILTER (WHERE day_n = 0)                              AS f_play_d1,
        sum(play_cnt) FILTER (WHERE day_n = 1)                              AS f_play_d2,
        sum(play_cnt) FILTER (WHERE day_n = 2)                              AS f_play_d3,
        sum(play_cnt) FILTER (WHERE day_n BETWEEN 0 AND {fd_last})          AS f_play_3d,
        sum(play_uv) FILTER (WHERE day_n BETWEEN 0 AND {fd_last})           AS f_play_uv_3d,
        sum(finish_cnt) FILTER (WHERE day_n BETWEEN 0 AND {fd_last})
            / nullif(sum(valid_play_cnt) FILTER (WHERE day_n BETWEEN 0 AND {fd_last}), 0)
                                                                            AS f_finish_rate,
        sum(bounce_3s_cnt) FILTER (WHERE day_n BETWEEN 0 AND {fd_last})
            / nullif(sum(play_cnt) FILTER (WHERE day_n BETWEEN 0 AND {fd_last}), 0)
                                                                            AS f_bounce_rate,
        sum(skip_cnt) FILTER (WHERE day_n BETWEEN 0 AND {fd_last})
            / nullif(sum(valid_play_cnt) FILTER (WHERE day_n BETWEEN 0 AND {fd_last}), 0)
                                                                            AS f_skip_rate,
        sum(like_cnt + comment_cnt + share_cnt) FILTER (WHERE day_n BETWEEN 0 AND {fd_last})
                                                                            AS f_interaction_3d,
        sum(binge_uv) FILTER (WHERE day_n BETWEEN 0 AND {fd_last})
            / nullif(sum(view_uv) FILTER (WHERE day_n BETWEEN 0 AND {fd_last}), 0)
                                                                            AS f_binge_rate,
        count(DISTINCT channel_id) FILTER (WHERE play_cnt > 0 AND day_n BETWEEN 0 AND {fd_last})
                                                                            AS f_channel_cnt,
        {label_expr}
    FROM base
    GROUP BY 1, 2
)
SELECT
    g.drama_id,
    g.first_dt,
    d.drama_name,
    d.genre,
    d.episode_cnt,
    g.f_play_d1, g.f_play_d2, g.f_play_d3, g.f_play_3d,
    g.f_play_uv_3d, g.f_finish_rate, g.f_bounce_rate, g.f_skip_rate,
    g.f_interaction_3d, g.f_binge_rate, g.f_channel_cnt, g.label_play
FROM agg AS g
INNER JOIN dwd_dim_drama AS d
        ON d.drama_id = g.drama_id AND d.is_current = 1
WHERE date_diff('day', g.first_dt, DATE '{end_date}') >= {needed_days}
ORDER BY g.first_dt, g.drama_id
"""


def _latest_date(con) -> str:
    row = con.execute("SELECT max(dt) FROM ads_content_drama_daily").fetchone()
    if not row or row[0] is None:
        raise RuntimeError("ADS 层无数据，请先执行 transform --layer ads")
    value = row[0]
    return value.isoformat() if hasattr(value, "isoformat") else str(value)[:10]


def attach_features(df: pd.DataFrame) -> pd.DataFrame:
    """派生的比率特征：首日之后的衰减速度。分母 +1 防除零。"""
    out = df.copy()
    out["f_growth_d2"] = out["f_play_d2"] / (out["f_play_d1"] + 1)
    out["f_growth_d3"] = out["f_play_d3"] / (out["f_play_d1"] + 1)
    out["first_dow"] = pd.to_datetime(out["first_dt"]).dt.dayofweek
    for col in (
        "f_finish_rate",
        "f_bounce_rate",
        "f_skip_rate",
        "f_binge_rate",
        "f_play_d1",
        "f_play_d2",
        "f_play_d3",
    ):
        out[col] = out[col].fillna(0.0)
    return out


def assign_label(df: pd.DataFrame, top_ratio: float = 0.1) -> pd.DataFrame:
    """按标签窗口播放量取 Top10% 记为爆款。

    用分位数阈值而不是"第 k 名"，并列值不会被随机切断。
    """
    out = df.copy()
    threshold = out["label_play"].quantile(1 - top_ratio)
    out["label"] = (out["label_play"] >= threshold).astype(int)
    out.attrs["threshold"] = float(threshold)
    return out


def _run_sql(lake: str | Path, sql: str, con: Any | None = None) -> tuple[pd.DataFrame, str]:
    """执行特征 SQL。传入已有连接就复用（Agent 里避免重复注册视图）。"""
    own = con is None
    connection = con or _connect(Path(lake))
    try:
        end = _latest_date(connection)
        return connection.execute(sql).df(), end
    finally:
        if own:
            connection.close()


def _add_genre_dummies(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df["genre"] = df["genre"].fillna("未知")
    return pd.concat(
        [df, pd.get_dummies(df["genre"], prefix="genre", drop_first=True).astype(int)], axis=1
    )


def _label_expression(feature_days: int, label_days: int) -> str:
    return (
        f"sum(play_cnt) FILTER (WHERE day_n BETWEEN {feature_days} AND "
        f"{feature_days + label_days - 1}) AS label_play"
    )


def build_dataset(
    lake: str | Path,
    feature_days: int = 3,
    label_days: int = 7,
    top_ratio: float = 0.1,
    end_date: str | None = None,
    con: Any | None = None,
) -> pd.DataFrame:
    if feature_days < 2 or label_days < 1:
        raise ValueError("feature_days 至少 2 天，label_days 至少 1 天")
    sql = SQL_TEMPLATE.format(
        fd_last=feature_days - 1,
        label_expr=_label_expression(feature_days, label_days),
        needed_days=feature_days + label_days - 1,
        end_date="{end_date}",
    )
    if end_date:
        sql = sql.replace("{end_date}", end_date)
    else:
        # 先拿截止日再渲染：占位符保留到执行前，避免二次格式化误伤 SQL
        own = con is None
        connection = con or _connect(Path(lake))
        try:
            end_date = _latest_date(connection)
        finally:
            if own:
                connection.close()
        sql = sql.replace("{end_date}", end_date)

    df, end = _run_sql(lake, sql, con=con)
    if df.empty:
        raise RuntimeError("没有满足观察窗口的剧集，请缩短 feature_days/label_days")

    df = _add_genre_dummies(attach_features(df))
    df = assign_label(df, top_ratio=top_ratio)
    df.attrs.update(
        {
            "end_date": end_date or end,
            "feature_days": feature_days,
            "label_days": label_days,
            "needed_days": feature_days + label_days - 1,
            "top_ratio": top_ratio,
            "threshold": df.attrs.get("threshold"),
        }
    )
    return df


def build_inference_set(
    lake: str | Path,
    feature_days: int = 3,
    end_date: str | None = None,
    con: Any | None = None,
) -> pd.DataFrame:
    """推理集：只要特征窗口，不需要标签窗口——刚上线 3 天的剧也能打分。"""
    if feature_days < 2:
        raise ValueError("feature_days 至少 2 天")
    sql = SQL_TEMPLATE.format(
        fd_last=feature_days - 1,
        label_expr="CAST(NULL AS BIGINT) AS label_play",
        needed_days=feature_days - 1,
        end_date="{end_date}",
    )
    if end_date:
        sql = sql.replace("{end_date}", end_date)
    else:
        own = con is None
        connection = con or _connect(Path(lake))
        try:
            end_date = _latest_date(connection)
        finally:
            if own:
                connection.close()
        sql = sql.replace("{end_date}", end_date)

    df, end = _run_sql(lake, sql, con=con)
    if df.empty:
        return df

    df = _add_genre_dummies(attach_features(df))
    df.attrs.update(
        {
            "end_date": end_date or end,
            "feature_days": feature_days,
            "inference": True,
        }
    )
    return df


def feature_columns(df: pd.DataFrame) -> list[str]:
    """特征列 = 固定特征 + 题材哑变量；label/label_play 永不在其中。"""
    genres = [c for c in df.columns if c.startswith("genre_")]
    return [c for c in [*FEATURE_COLUMNS, *genres] if c in df.columns]
