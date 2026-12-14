-- layer: ads
-- name: ads_content_drama_daily
-- mode: daily
-- 内容指标集市：剧集日粒度宽表，ADS 所有内容指标的唯一取数入口。
-- 维度统一取自用户维表（渠道/城市层级/设备），与变现、增长表保持同一口径，
-- 避免"内容表按播放渠道、变现表按用户渠道"这种跨表口径打架。
WITH ev AS (
    SELECT
        p.drama_id, p.genre, u.channel_id, u.city_tier, u.device_type,
        p.user_id, p.episode_no, p.is_valid_play, p.is_finish,
        p.is_bounce, p.is_skip, p.play_duration
    FROM dwd_fact_play_event AS p
    INNER JOIN dwd_dim_user AS u ON u.user_id = p.user_id
    WHERE p.dt = DATE '{dt}'
),
agg AS (
    SELECT
        drama_id, genre, channel_id, city_tier, device_type,
        count(*)                                                             AS play_cnt,
        sum(is_valid_play)                                                   AS valid_play_cnt,
        sum(CASE WHEN is_valid_play = 1 AND is_finish = 1 THEN 1 ELSE 0 END) AS finish_cnt,
        sum(is_bounce)                                                       AS bounce_3s_cnt,
        sum(CASE WHEN is_valid_play = 1 THEN play_duration ELSE 0 END)       AS total_watch_sec,
        count(DISTINCT CASE WHEN is_valid_play = 1 THEN user_id END)         AS play_uv,
        sum(is_skip)                                                         AS skip_cnt
    FROM ev
    GROUP BY 1, 2, 3, 4, 5
),
inter AS (
    SELECT
        i.drama_id, u.channel_id, u.city_tier, u.device_type,
        count(*) FILTER (WHERE i.interaction_type = 'like')    AS like_cnt,
        count(*) FILTER (WHERE i.interaction_type = 'comment') AS comment_cnt,
        count(*) FILTER (WHERE i.interaction_type = 'share')   AS share_cnt
    FROM dwd_fact_interaction AS i
    INNER JOIN dwd_dim_user AS u ON u.user_id = i.user_id
    WHERE i.dt = DATE '{dt}'
    GROUP BY 1, 2, 3, 4
),
win7 AS (
    SELECT
        p.drama_id, u.channel_id, u.city_tier, u.device_type,
        count(DISTINCT p.user_id) AS view_uv
    FROM dwd_fact_play_event AS p
    INNER JOIN dwd_dim_user AS u ON u.user_id = p.user_id
    WHERE p.dt BETWEEN DATE '{dt_start_7}' AND DATE '{dt}' AND p.is_valid_play = 1
    GROUP BY 1, 2, 3, 4
),
binge AS (
    SELECT drama_id, channel_id, city_tier, device_type, count(*) AS binge_uv
    FROM (
        SELECT p.drama_id, u.channel_id, u.city_tier, u.device_type, p.user_id
        FROM dwd_fact_play_event AS p
        INNER JOIN dwd_dim_user AS u ON u.user_id = p.user_id
        WHERE p.dt BETWEEN DATE '{dt_start_7}' AND DATE '{dt}' AND p.is_valid_play = 1
        GROUP BY 1, 2, 3, 4, 5
        HAVING count(DISTINCT p.episode_no) >= 3
    )
    GROUP BY 1, 2, 3, 4
),
hit AS (
    -- 爆款 = 截至当日累计播放进入全站 Top10%，用累计而非当日，避免"今天推得多就算爆款"
    SELECT drama_id, CASE WHEN rn <= greatest(1, total * 0.1) THEN 1 ELSE 0 END AS is_hit
    FROM (
        SELECT drama_id,
               row_number() OVER (ORDER BY c DESC) AS rn,
               count(*) OVER ()                    AS total
        FROM (
            SELECT drama_id, count(*) AS c
            FROM dwd_fact_play_event
            WHERE dt <= DATE '{dt}' AND is_valid_play = 1
            GROUP BY 1
        )
    )
)
SELECT
    DATE '{dt}' AS dt,
    a.drama_id, a.genre, a.channel_id, a.city_tier, a.device_type,
    a.play_cnt, a.valid_play_cnt, a.finish_cnt, a.bounce_3s_cnt,
    a.total_watch_sec, a.play_uv, a.skip_cnt,
    coalesce(i.like_cnt, 0)    AS like_cnt,
    coalesce(i.comment_cnt, 0) AS comment_cnt,
    coalesce(i.share_cnt, 0)   AS share_cnt,
    coalesce(b.binge_uv, 0)    AS binge_uv,
    coalesce(w.view_uv, 0)     AS view_uv,
    coalesce(h.is_hit, 0)      AS is_hit
FROM agg AS a
LEFT JOIN inter AS i
       ON i.drama_id = a.drama_id AND i.channel_id = a.channel_id
      AND i.city_tier = a.city_tier AND i.device_type = a.device_type
LEFT JOIN win7 AS w
       ON w.drama_id = a.drama_id AND w.channel_id = a.channel_id
      AND w.city_tier = a.city_tier AND w.device_type = a.device_type
LEFT JOIN binge AS b
       ON b.drama_id = a.drama_id AND b.channel_id = a.channel_id
      AND b.city_tier = a.city_tier AND b.device_type = a.device_type
LEFT JOIN hit AS h ON h.drama_id = a.drama_id
