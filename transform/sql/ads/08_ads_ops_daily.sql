-- layer: ads
-- name: ads_ops_daily
-- mode: daily
-- 运营集市：上新 / 推送 / 活动。与大盘指标放在一起看，才能区分"业务自然波动"和
-- "我们自己动了手"——这是异常归因的对照组，不是可有可无的配角。
SELECT
    DATE '{dt}' AS dt,
    o.action_type,
    o.drama_id,
    sum(o.new_drama_cnt)           AS new_drama_cnt,
    sum(o.push_sent_cnt)           AS push_sent_cnt,
    sum(o.push_arrive_cnt)         AS push_arrive_cnt,
    sum(o.activity_uv)             AS activity_uv,
    sum(o.activity_participate_uv) AS activity_participate_uv,
    any_value(o.ab_group)          AS ab_group
FROM dwd_fact_ops_action AS o
WHERE o.dt = DATE '{dt}'
GROUP BY 1, 2, 3
