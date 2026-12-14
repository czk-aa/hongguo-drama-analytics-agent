-- layer: dws
-- name: dws_ops_1d
-- mode: daily
-- 运营与供给日汇总：上新 / 推送 / 活动。异常归因必须先看这张表，
-- 否则很容易把"我们自己发了推送"误判成"内容变好了"。
SELECT
    DATE '{dt}' AS dt,
    action_type,
    sum(new_drama_cnt)                AS new_drama_cnt,
    sum(push_sent_cnt)                AS push_sent_cnt,
    sum(push_arrive_cnt)              AS push_arrive_cnt,
    sum(activity_uv)                  AS activity_uv,
    sum(activity_participate_uv)      AS activity_participate_uv,
    any_value(ab_group)               AS ab_group
FROM dwd_fact_ops_action
WHERE dt = DATE '{dt}'
GROUP BY action_type
