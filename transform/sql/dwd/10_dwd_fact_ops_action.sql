-- layer: dwd
-- name: dwd_fact_ops_action
-- mode: daily
-- 运营动作事实：异常归因时的"对照组"——大盘波动先要排除是不是我们自己发的推送/活动。
SELECT
    o.action_type,
    o.drama_id,
    CAST(o.new_drama_cnt AS INTEGER) AS new_drama_cnt,
    CAST(o.push_sent_cnt AS BIGINT) AS push_sent_cnt,
    CAST(o.push_arrive_cnt AS BIGINT) AS push_arrive_cnt,
    CAST(o.activity_uv AS INTEGER) AS activity_uv,
    CAST(o.activity_participate_uv AS INTEGER) AS activity_participate_uv,
    o.ab_group,
    CAST(o.dt AS DATE) AS dt
FROM ods_ops_action AS o
WHERE CAST(o.dt AS DATE) = DATE '{dt}'
