-- layer: ads
-- name: ads_traffic_daily
-- mode: daily
-- 投放集市：消耗来自投放账单，收入来自归因，广告收入来自变现侧——三者严格分开，
-- 混在一起就会出现"用广告收入算 ROI"这种口径事故。
WITH cost AS (
    SELECT
        channel_id, campaign_id,
        sum(spend_cny)               AS spend_cny,
        sum(new_pay_user_cnt)        AS new_pay_user_cnt,
        sum(attributed_revenue_cny)  AS revenue_cny
    FROM dwd_fact_campaign_cost
    WHERE dt = DATE '{dt}'
    GROUP BY 1, 2
),
new_user AS (
    SELECT channel_id, count(*) AS new_user_cnt
    FROM dwd_dim_user WHERE register_date = DATE '{dt}'
    GROUP BY 1
),
ad AS (
    SELECT
        channel_id,
        count(*)         AS exposure_cnt,
        sum(is_click)    AS click_cnt,
        sum(revenue_cny) AS ad_revenue_cny
    FROM dwd_fact_ad_exposure
    WHERE dt = DATE '{dt}'
    GROUP BY 1
)
SELECT
    DATE '{dt}' AS dt,
    c.channel_id,
    c.campaign_id,
    c.spend_cny,
    c.revenue_cny,
    c.new_pay_user_cnt,
    coalesce(nu.new_user_cnt, 0)  AS new_user_cnt,
    coalesce(a.exposure_cnt, 0)   AS exposure_cnt,
    coalesce(a.click_cnt, 0)      AS click_cnt,
    coalesce(a.ad_revenue_cny, 0) AS ad_revenue_cny
FROM cost AS c
LEFT JOIN new_user AS nu ON nu.channel_id = c.channel_id
LEFT JOIN ad AS a        ON a.channel_id = c.channel_id
