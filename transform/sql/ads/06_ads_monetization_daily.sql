-- layer: ads
-- name: ads_monetization_daily
-- mode: daily
-- 变现集市：付费收入来自订单，广告收入按有效播放占比分摊到剧集（总量守恒，不虚构）。
-- pay_type 默认 'all'：细分付费类型的口径需要额外字段，已列入 Backlog，不在此硬凑。
WITH ord AS (
    SELECT
        o.drama_id, u.channel_id, u.city_tier,
        count(DISTINCT o.user_id) FILTER (WHERE o.is_refund = 0)                AS pay_user_cnt,
        count(*) FILTER (WHERE o.is_refund = 0)                                 AS pay_order_cnt,
        coalesce(sum(o.net_amount_cny), 0)                                      AS paid_revenue_cny,
        coalesce(sum(CASE WHEN o.is_refund = 1 THEN o.amount_cny ELSE 0 END), 0) AS refund_cny,
        count(*) FILTER (WHERE o.pay_type = 'unlock' AND o.is_refund = 0)       AS unlock_ep_cnt,
        count(*) FILTER (WHERE o.pay_type = 'member' AND o.is_refund = 0)       AS member_open_cnt,
        coalesce(sum(CASE WHEN o.is_pay_node_order = 1 THEN o.net_amount_cny ELSE 0 END), 0) AS pay_node_amount_cny,
        count(*) FILTER (WHERE o.is_pay_node_order = 1 AND o.is_refund = 0)     AS pay_node_order_cnt
    FROM dwd_fact_pay_order AS o
    INNER JOIN dwd_dim_user AS u ON u.user_id = o.user_id
    WHERE o.dt = DATE '{dt}'
    GROUP BY 1, 2, 3
),
first_pay AS (
    SELECT user_id, min(dt) AS first_pay_dt
    FROM dwd_fact_pay_order WHERE is_refund = 0 GROUP BY user_id
),
new_pay AS (
    SELECT p.drama_id, u.channel_id, u.city_tier, count(DISTINCT f.user_id) AS new_pay_user_cnt
    FROM first_pay AS f
    INNER JOIN dwd_fact_pay_order AS p
            ON p.user_id = f.user_id AND p.dt = f.first_pay_dt AND p.is_refund = 0
    INNER JOIN dwd_dim_user AS u ON u.user_id = f.user_id
    WHERE f.first_pay_dt = DATE '{dt}'
    GROUP BY 1, 2, 3
),
plays AS (
    SELECT
        p.drama_id, u.channel_id, u.city_tier,
        any_value(p.genre)                                           AS genre,
        sum(p.is_valid_play)                                         AS valid_play_cnt,
        count(DISTINCT CASE WHEN p.is_valid_play = 1 THEN p.user_id END) AS active_uv
    FROM dwd_fact_play_event AS p
    INNER JOIN dwd_dim_user AS u ON u.user_id = p.user_id
    WHERE p.dt = DATE '{dt}'
    GROUP BY 1, 2, 3
),
node_reach AS (
    SELECT p.drama_id, u.channel_id, u.city_tier, count(DISTINCT p.user_id) AS member_expose_uv
    FROM dwd_fact_play_event AS p
    INNER JOIN dwd_dim_episode AS e
            ON e.drama_id = p.drama_id AND e.episode_no = p.episode_no
    INNER JOIN dwd_dim_user AS u ON u.user_id = p.user_id
    WHERE p.dt = DATE '{dt}' AND e.is_pay_node = 1
    GROUP BY 1, 2, 3
),
ad_pool AS (
    SELECT coalesce(sum(revenue_cny), 0) AS ad_total FROM dwd_fact_ad_exposure WHERE dt = DATE '{dt}'
),
play_pool AS (
    SELECT coalesce(sum(valid_play_cnt), 0) AS v FROM plays
)
SELECT
    DATE '{dt}' AS dt,
    pl.drama_id,
    coalesce(pl.genre, '其他')          AS genre,
    pl.channel_id,
    pl.city_tier,
    'all'                               AS pay_type,
    coalesce(o.paid_revenue_cny, 0)
        + (SELECT ad_total FROM ad_pool) * pl.valid_play_cnt
          / nullif((SELECT v FROM play_pool), 0)                    AS revenue_cny,
    (SELECT ad_total FROM ad_pool) * pl.valid_play_cnt
        / nullif((SELECT v FROM play_pool), 0)                      AS ad_revenue_cny,
    coalesce(o.refund_cny, 0)           AS refund_cny,
    coalesce(o.pay_user_cnt, 0)         AS pay_user_cnt,
    coalesce(n.new_pay_user_cnt, 0)     AS new_pay_user_cnt,
    coalesce(o.pay_order_cnt, 0)        AS pay_order_cnt,
    coalesce(o.unlock_ep_cnt, 0)        AS unlock_ep_cnt,
    coalesce(o.member_open_cnt, 0)      AS member_open_cnt,
    coalesce(r.member_expose_uv, 0)     AS member_expose_uv,
    coalesce(o.pay_node_amount_cny, 0)  AS pay_node_amount_cny,
    coalesce(o.pay_node_order_cnt, 0)   AS pay_node_order_cnt,
    pl.active_uv,
    pl.valid_play_cnt
FROM plays AS pl
LEFT JOIN ord AS o
       ON o.drama_id = pl.drama_id AND o.channel_id = pl.channel_id AND o.city_tier = pl.city_tier
LEFT JOIN new_pay AS n
       ON n.drama_id = pl.drama_id AND n.channel_id = pl.channel_id AND n.city_tier = pl.city_tier
LEFT JOIN node_reach AS r
       ON r.drama_id = pl.drama_id AND r.channel_id = pl.channel_id AND r.city_tier = pl.city_tier
