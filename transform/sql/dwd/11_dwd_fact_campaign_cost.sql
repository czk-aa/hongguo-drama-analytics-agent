-- layer: dwd
-- name: dwd_fact_campaign_cost
-- mode: daily
-- 投放消耗事实：渠道 ROI 的分母。归因收入来自 dwd_fact_pay_order，不在此表重复存储。
SELECT
    c.channel_id,
    c.campaign_id,
    CAST(c.spend_cny AS DOUBLE) AS spend_cny,
    CAST(c.new_pay_user_cnt AS INTEGER) AS new_pay_user_cnt,
    CAST(c.revenue_cny AS DOUBLE) AS attributed_revenue_cny,
    CAST(c.dt AS DATE) AS dt
FROM ods_campaign_cost AS c
WHERE CAST(c.dt AS DATE) = DATE '{dt}'
  AND c.spend_cny >= 0
