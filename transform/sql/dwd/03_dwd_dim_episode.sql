-- layer: dwd
-- name: dwd_dim_episode
-- mode: snapshot
-- 分集维表：把题材与卡点标记冗余进来，避免每次分析都回维度表 JOIN 两次
SELECT
    e.episode_id,
    e.drama_id,
    e.episode_no,
    e.duration_sec,
    e.is_pay_node,
    d.genre
FROM ods_episode AS e
INNER JOIN ods_drama AS d ON d.drama_id = e.drama_id
ORDER BY e.drama_id, e.episode_no
