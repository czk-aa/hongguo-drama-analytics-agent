-- layer: dwd
-- name: dwd_dim_drama
-- mode: snapshot
-- 剧集维表 SCD2：状态变更按时间段展开，is_current 标记当前有效版本。
-- 为什么要 SCD2：剧集下架会改变可播范围，若只存当前状态，历史播放数据回溯时会张冠李戴。
WITH timeline AS (
    SELECT
        drama_id,
        status,
        CAST(effective_from AS DATE) AS effective_from,
        lead(CAST(effective_from AS DATE)) OVER (
            PARTITION BY drama_id ORDER BY effective_from
        ) AS next_from
    FROM ods_drama_status_log
)
SELECT
    d.drama_id,
    d.drama_name,
    d.genre,
    d.episode_cnt,
    CAST(d.online_date AS DATE) AS online_date,
    d.producer,
    d.lead_actor,
    t.status,
    t.effective_from AS valid_from,
    coalesce(t.next_from - INTERVAL 1 DAY, DATE '9999-12-31')::DATE AS valid_to,
    CASE WHEN t.next_from IS NULL THEN 1 ELSE 0 END AS is_current
FROM ods_drama AS d
INNER JOIN timeline AS t ON t.drama_id = d.drama_id
ORDER BY d.drama_id, t.effective_from
