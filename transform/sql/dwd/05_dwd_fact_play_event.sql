-- layer: dwd
-- name: dwd_fact_play_event
-- mode: daily
-- 播放明细事实：去重、剔除非法分集、派生有效播放 / 跳出标记。
-- 有效播放口径（≥3 秒）是全站唯一来源，任何"人均播放"必须用 is_valid_play 过滤。
SELECT
    p.event_id,
    p.user_id,
    p.drama_id,
    p.episode_no,
    e.genre,
    CAST(p.event_time AS TIMESTAMP) AS event_time,
    CAST(p.play_duration AS INTEGER) AS play_duration,
    CAST(p.position_end AS INTEGER) AS position_end,
    CAST(p.is_finish AS TINYINT) AS is_finish,
    CAST(p.is_skip AS TINYINT) AS is_skip,
    p.channel_id,
    p.device_type,
    p.province,
    CASE WHEN p.play_duration >= 3 THEN 1 ELSE 0 END AS is_valid_play,
    CASE WHEN p.play_duration < 3 THEN 1 ELSE 0 END AS is_bounce,
    CAST(p.dt AS DATE) AS dt
FROM ods_play_event AS p
INNER JOIN dwd_dim_episode AS e
        ON e.drama_id = p.drama_id AND e.episode_no = p.episode_no
WHERE CAST(p.dt AS DATE) = DATE '{dt}'
  AND p.user_id IS NOT NULL
  AND p.play_duration > 0
QUALIFY row_number() OVER (PARTITION BY p.event_id ORDER BY p.event_time) = 1
