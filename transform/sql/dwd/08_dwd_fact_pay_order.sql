-- layer: dwd
-- name: dwd_fact_pay_order
-- mode: daily
-- 付费订单事实：退款单保留但不计入净收入，是否退款用 is_refund 标记，
-- 而不是在明细层直接过滤——否则退款率将永远算不出来。
SELECT
    o.order_id,
    o.user_id,
    o.drama_id,
    o.episode_no,
    CAST(o.order_time AS TIMESTAMP) AS order_time,
    CAST(o.amount_cny AS DOUBLE) AS amount_cny,
    o.pay_type,
    CAST(o.is_pay_node_order AS TINYINT) AS is_pay_node_order,
    o.status,
    CASE WHEN o.status = 'refunded' THEN 1 ELSE 0 END AS is_refund,
    CASE WHEN o.status = 'paid' THEN o.amount_cny ELSE 0 END AS net_amount_cny,
    CAST(o.dt AS DATE) AS dt
FROM ods_pay_order AS o
WHERE CAST(o.dt AS DATE) = DATE '{dt}'
  AND o.amount_cny > 0
QUALIFY row_number() OVER (PARTITION BY o.order_id ORDER BY o.order_time) = 1
