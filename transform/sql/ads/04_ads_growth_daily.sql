-- layer: ads
-- name: ads_growth_daily
-- mode: daily
-- 增长集市：按 渠道 × 城市层级 × 设备 切分。
-- 注意 MAU 必须是"区间去重"而不是"日活相加"——这是最容易做错的指标之一。
WITH play AS (
    SELECT p.user_id, u.channel_id, u.city_tier, u.device_type
    FROM dwd_fact_play_event AS p
    INNER JOIN dwd_dim_user AS u ON u.user_id = p.user_id
    WHERE p.is_valid_play = 1
      AND p.dt BETWEEN DATE '{dt_start_30}' AND DATE '{dt}'
),
dau AS (
    SELECT u.channel_id, u.city_tier, u.device_type, count(DISTINCT p.user_id) AS dau
    FROM dwd_fact_play_event AS p
    INNER JOIN dwd_dim_user AS u ON u.user_id = p.user_id
    WHERE p.dt = DATE '{dt}' AND p.is_valid_play = 1
    GROUP BY 1, 2, 3
),
mau AS (
    SELECT channel_id, city_tier, device_type, count(DISTINCT user_id) AS mau
    FROM play GROUP BY 1, 2, 3
),
new_user AS (
    SELECT
        channel_id, city_tier, device_type,
        count(*)                                                   AS new_user_cnt,
        count(*) FILTER (WHERE channel_id = 3)                     AS share_new_user_cnt
    FROM dwd_dim_user WHERE register_date = DATE '{dt}'
    GROUP BY 1, 2, 3
),
sess AS (
    SELECT u.channel_id, u.city_tier, u.device_type,
           count(*)                        AS session_cnt,
           sum(s.duration_sec)             AS total_session_sec,
           count(DISTINCT s.user_id)       AS active_user_cnt
    FROM dwd_fact_session AS s
    INNER JOIN dwd_dim_user AS u ON u.user_id = s.user_id
    WHERE s.dt = DATE '{dt}'
    GROUP BY 1, 2, 3
),
share AS (
    SELECT u.channel_id, u.city_tier, u.device_type, count(*) AS share_cnt
    FROM dwd_fact_interaction AS i
    INNER JOIN dwd_dim_user AS u ON u.user_id = i.user_id
    WHERE i.dt = DATE '{dt}' AND i.interaction_type = 'share'
    GROUP BY 1, 2, 3
),
keys AS (
    SELECT channel_id, city_tier, device_type FROM dau
    UNION SELECT channel_id, city_tier, device_type FROM mau
    UNION SELECT channel_id, city_tier, device_type FROM new_user
    UNION SELECT channel_id, city_tier, device_type FROM sess
)
SELECT
    DATE '{dt}' AS dt,
    k.channel_id, k.city_tier, k.device_type,
    coalesce(d.dau, 0)                            AS dau,
    coalesce(m.mau, 0)                            AS mau,
    coalesce(n.new_user_cnt, 0)                   AS new_user_cnt,
    coalesce(s.active_user_cnt, 0)                AS active_user_cnt,
    coalesce(sh.share_cnt, 0)                     AS share_cnt,
    coalesce(n.share_new_user_cnt, 0)             AS share_new_user_cnt,
    coalesce(s.session_cnt, 0)                    AS session_cnt,
    coalesce(s.total_session_sec, 0)              AS total_session_sec
FROM keys AS k
LEFT JOIN dau AS d        ON d.channel_id = k.channel_id AND d.city_tier = k.city_tier AND d.device_type = k.device_type
LEFT JOIN mau AS m        ON m.channel_id = k.channel_id AND m.city_tier = k.city_tier AND m.device_type = k.device_type
LEFT JOIN new_user AS n   ON n.channel_id = k.channel_id AND n.city_tier = k.city_tier AND n.device_type = k.device_type
LEFT JOIN sess AS s       ON s.channel_id = k.channel_id AND s.city_tier = k.city_tier AND s.device_type = k.device_type
LEFT JOIN share AS sh     ON sh.channel_id = k.channel_id AND sh.city_tier = k.city_tier AND sh.device_type = k.device_type
