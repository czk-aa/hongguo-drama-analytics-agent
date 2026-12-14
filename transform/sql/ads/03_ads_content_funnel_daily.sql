-- layer: ads
-- name: ads_content_funnel_daily
-- mode: daily
-- 剧集转化漏斗：起播 → 3秒 → 完播首集 → 到达卡点 → 付费解锁。
-- 这张表是"卡点转化率"的唯一来源，漏斗层数少一层都会让口径对不上。
WITH ev AS (
    SELECT p.drama_id, p.genre, p.user_id, p.episode_no, p.is_valid_play, p.dt
    FROM dwd_fact_play_event AS p
    WHERE p.dt BETWEEN DATE '{dt_start_7}' AND DATE '{dt}'
),
node AS (
    SELECT drama_id, min(episode_no) AS node_ep
    FROM dwd_dim_episode WHERE is_pay_node = 1 GROUP BY 1
),
first_ep AS (
    SELECT
        e.drama_id,
        any_value(e.genre) AS genre,
        count(DISTINCT e.user_id) AS launch_uv,
        count(DISTINCT CASE WHEN e.is_valid_play = 1 THEN e.user_id END) AS play3s_uv,
        count(DISTINCT CASE WHEN e.episode_no = 1 AND e.is_valid_play = 1 THEN e.user_id END) AS finish1_uv
    FROM ev AS e
    WHERE e.dt = DATE '{dt}'
    GROUP BY 1
),
node_reach AS (
    SELECT
        e.drama_id,
        count(DISTINCT e.user_id) AS reach_pay_node_uv
    FROM ev AS e
    INNER JOIN node AS n ON n.drama_id = e.drama_id
    WHERE e.dt = DATE '{dt}' AND e.episode_no >= n.node_ep AND e.is_valid_play = 1
    GROUP BY 1
),
pay AS (
    SELECT drama_id, count(DISTINCT user_id) AS pay_unlock_uv
    FROM dwd_fact_pay_order
    WHERE dt = DATE '{dt}' AND is_refund = 0 AND is_pay_node_order = 1
    GROUP BY 1
),
repeat_user AS (
    SELECT drama_id, count(*) AS repeat_uv
    FROM (
        SELECT drama_id, user_id
        FROM ev WHERE is_valid_play = 1
        GROUP BY 1, 2 HAVING count(DISTINCT episode_no) >= 3
    )
    GROUP BY 1
)
SELECT
    DATE '{dt}' AS dt,
    f.drama_id,
    f.genre,
    f.launch_uv,
    f.play3s_uv,
    f.finish1_uv,
    coalesce(n.reach_pay_node_uv, 0)          AS reach_pay_node_uv,
    coalesce(p.pay_unlock_uv, 0)              AS pay_unlock_uv,
    coalesce(r.repeat_uv, 0)                  AS repeat_uv
FROM first_ep AS f
LEFT JOIN node_reach AS n ON n.drama_id = f.drama_id
LEFT JOIN pay AS p        ON p.drama_id = f.drama_id
LEFT JOIN repeat_user AS r ON r.drama_id = f.drama_id
GROUP BY f.drama_id, f.genre, f.launch_uv, f.play3s_uv, f.finish1_uv,
         n.reach_pay_node_uv, p.pay_unlock_uv, r.repeat_uv
