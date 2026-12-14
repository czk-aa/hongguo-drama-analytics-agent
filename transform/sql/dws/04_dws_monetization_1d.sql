-- layer: dws
-- name: dws_monetization_1d
-- mode: daily
-- 变现主题日汇总（剧集粒度）。
-- 说明两点口径决策：
--   1) 广告收入不落在剧集上，按"有效播放占比"分摊到剧集——分摊而非编造，且总量守恒。
--   2) 退款单计入 refund_cny 但不进 revenue_cny，否则退款率恒为 0。
WITH pay AS (
    SELECT
        drama_id,
        count(DISTINCT user_id) FILTER (WHERE is_refund = 0)               AS pay_user_cnt,
        count(*) FILTER (WHERE is_refund = 0)                              AS pay_order_cnt,
        coalesce(sum(net_amount_cny), 0)                                   AS paid_revenue_cny,
        coalesce(sum(CASE WHEN is_refund = 1 THEN amount_cny ELSE 0 END), 0) AS refund_cny,
        count(*) FILTER (WHERE pay_type = 'unlock' AND is_refund = 0)      AS unlock_ep_cnt,
        count(*) FILTER (WHERE pay_type = 'member' AND is_refund = 0)      AS member_open_cnt,
        coalesce(sum(CASE WHEN is_pay_node_order = 1 THEN net_amount_cny ELSE 0 END), 0) AS pay_node_amount_cny,
        count(*) FILTER (WHERE is_pay_node_order = 1 AND is_refund = 0)    AS pay_node_order_cnt
    FROM dwd_fact_pay_order
    WHERE dt = DATE '{dt}'
    GROUP BY drama_id
),
first_pay AS (
    SELECT user_id, min(dt) AS first_pay_dt
    FROM dwd_fact_pay_order WHERE is_refund = 0 GROUP BY user_id
),
new_pay AS (
    SELECT p.drama_id, count(DISTINCT f.user_id) AS new_pay_user_cnt
    FROM first_pay AS f
    INNER JOIN dwd_fact_pay_order AS p
            ON p.user_id = f.user_id AND p.dt = f.first_pay_dt AND p.is_refund = 0
    WHERE f.first_pay_dt = DATE '{dt}'
    GROUP BY p.drama_id
),
plays AS (
    SELECT
        drama_id,
        any_value(genre)                                          AS genre,
        sum(is_valid_play)                                        AS valid_play_cnt,
        count(DISTINCT CASE WHEN is_valid_play = 1 THEN user_id END) AS active_uv
    FROM dwd_fact_play_event
    WHERE dt = DATE '{dt}'
    GROUP BY drama_id
),
node_reach AS (
    SELECT p.drama_id, count(DISTINCT p.user_id) AS member_expose_uv
    FROM dwd_fact_play_event AS p
    INNER JOIN dwd_dim_episode AS e
            ON e.drama_id = p.drama_id AND e.episode_no = p.episode_no
    WHERE p.dt = DATE '{dt}' AND e.is_pay_node = 1
    GROUP BY p.drama_id
),
ad_pool AS (
    SELECT
        coalesce(sum(revenue_cny), 0) AS ad_revenue_total
    FROM dwd_fact_ad_exposure WHERE dt = DATE '{dt}'
),
play_pool AS (
    SELECT coalesce(sum(valid_play_cnt), 0) AS valid_play_total FROM plays
)
SELECT
    DATE '{dt}' AS dt,
    pl.drama_id,
    coalesce(pl.genre, '其他') AS genre,
    pl.active_uv,
    pl.valid_play_cnt,
    coalesce(py.paid_revenue_cny, 0)
        + (SELECT ad_revenue_total FROM ad_pool) * pl.valid_play_cnt
          / nullif((SELECT valid_play_total FROM play_pool), 0) AS revenue_cny,
    (SELECT ad_revenue_total FROM ad_pool) * pl.valid_play_cnt
        / nullif((SELECT valid_play_total FROM play_pool), 0)   AS ad_revenue_cny,
    coalesce(py.refund_cny, 0)             AS refund_cny,
    coalesce(py.pay_user_cnt, 0)           AS pay_user_cnt,
    coalesce(np.new_pay_user_cnt, 0)       AS new_pay_user_cnt,
    coalesce(py.pay_order_cnt, 0)          AS pay_order_cnt,
    coalesce(py.unlock_ep_cnt, 0)          AS unlock_ep_cnt,
    coalesce(py.member_open_cnt, 0)        AS member_open_cnt,
    coalesce(nr.member_expose_uv, 0)       AS member_expose_uv,
    coalesce(py.pay_node_amount_cny, 0)    AS pay_node_amount_cny,
    coalesce(py.pay_node_order_cnt, 0)     AS pay_node_order_cnt
FROM plays AS pl
LEFT JOIN pay AS py      ON py.drama_id = pl.drama_id
LEFT JOIN new_pay AS np  ON np.drama_id = pl.drama_id
LEFT JOIN node_reach AS nr ON nr.drama_id = pl.drama_id
