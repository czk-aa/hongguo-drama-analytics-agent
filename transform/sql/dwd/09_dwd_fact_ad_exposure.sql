-- layer: dwd
-- name: dwd_fact_ad_exposure
-- mode: daily
-- 广告曝光事实（变现侧）：eCPM 与 CTR 的分母，不与"投放消耗"混为一谈。
SELECT
    a.exposure_id,
    a.user_id,
    a.channel_id,
    CAST(a.event_time AS TIMESTAMP) AS event_time,
    CAST(a.is_click AS TINYINT) AS is_click,
    CAST(a.revenue_cny AS DOUBLE) AS revenue_cny,
    CAST(a.dt AS DATE) AS dt
FROM ods_ad_exposure AS a
WHERE CAST(a.dt AS DATE) = DATE '{dt}'
  AND a.revenue_cny >= 0
QUALIFY row_number() OVER (PARTITION BY a.exposure_id ORDER BY a.event_time) = 1
