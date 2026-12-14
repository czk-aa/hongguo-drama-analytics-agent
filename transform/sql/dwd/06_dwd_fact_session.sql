-- layer: dwd
-- name: dwd_fact_session
-- mode: daily
-- 会话明细：一条观看链即一次会话。用于人均时长与人均会话次数，不参与内容指标。
SELECT
    s.session_id,
    s.user_id,
    s.drama_id,
    s.channel_id,
    CAST(s.start_time AS TIMESTAMP) AS start_time,
    CAST(s.duration_sec AS INTEGER) AS duration_sec,
    CAST(s.play_cnt AS INTEGER) AS play_cnt,
    CAST(s.dt AS DATE) AS dt
FROM ods_session AS s
WHERE CAST(s.dt AS DATE) = DATE '{dt}'
  AND s.duration_sec > 0
QUALIFY row_number() OVER (PARTITION BY s.session_id ORDER BY s.start_time) = 1
