-- layer: dws
-- name: dws_growth_1d
-- mode: daily
-- 增长大盘日汇总。MAU 用 30 日滚动去重，不能把日活相加（这是最典型的"可加性陷阱"）。
WITH play AS (
    SELECT user_id, dt FROM dwd_fact_play_event WHERE is_valid_play = 1
),
dau AS (
    SELECT count(DISTINCT user_id) AS dau FROM play WHERE dt = DATE '{dt}'
),
mau AS (
    SELECT count(DISTINCT user_id) AS mau
    FROM play WHERE dt BETWEEN DATE '{dt_start_30}' AND DATE '{dt}'
),
new_user AS (
    SELECT count(*) AS new_user_cnt FROM dwd_dim_user WHERE register_date = DATE '{dt}'
),
sess AS (
    SELECT coalesce(sum(play_cnt), 0)          AS session_cnt,
           coalesce(sum(duration_sec), 0)      AS total_session_sec
    FROM dwd_fact_session WHERE dt = DATE '{dt}'
),
share AS (
    SELECT count(*) AS share_cnt FROM dwd_fact_interaction
    WHERE dt = DATE '{dt}' AND interaction_type = 'share'
),
share_new AS (
    SELECT coalesce(sum(share_new_user_cnt), 0) AS share_new_user_cnt
    FROM ods_spread WHERE CAST(dt AS DATE) = DATE '{dt}'
)
SELECT
    DATE '{dt}' AS dt,
    (SELECT dau FROM dau)                                          AS dau,
    (SELECT mau FROM mau)                                          AS mau,
    (SELECT new_user_cnt FROM new_user)                            AS new_user_cnt,
    (SELECT session_cnt FROM sess)                                 AS session_cnt,
    (SELECT total_session_sec FROM sess)                           AS total_session_sec,
    (SELECT share_cnt FROM share)                                  AS share_cnt,
    (SELECT share_new_user_cnt FROM share_new)                     AS share_new_user_cnt
