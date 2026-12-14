-- layer: dwd
-- name: dwd_fact_interaction
-- mode: daily
-- 互动明细：点赞/评论/收藏/分享。互动率的分母统一是有效播放用户数，不在这里算比率。
SELECT
    i.event_id,
    i.user_id,
    i.drama_id,
    i.episode_no,
    i.interaction_type,
    CAST(i.event_time AS TIMESTAMP) AS event_time,
    CAST(i.dt AS DATE) AS dt
FROM ods_interaction AS i
WHERE CAST(i.dt AS DATE) = DATE '{dt}'
  AND i.user_id IS NOT NULL
QUALIFY row_number() OVER (PARTITION BY i.event_id ORDER BY i.event_time) = 1
