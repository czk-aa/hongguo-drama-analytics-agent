-- layer: dws
-- name: dws_content_drama_1d
-- mode: daily
-- 内容主题日汇总：剧集粒度。追剧率需要 7 日窗口，因此这里跨分区回看 7 天，
-- 但只输出 {dt} 当天的切片，保证每天分区自洽、可单日重跑。
WITH win AS (
    SELECT drama_id, user_id, episode_no, dt, genre, is_valid_play, is_finish,
           is_bounce, is_skip, play_duration
    FROM dwd_fact_play_event
    WHERE dt BETWEEN DATE '{dt_start_7}' AND DATE '{dt}'
),
daily AS (
    SELECT
        drama_id,
        any_value(genre)                                   AS genre,
        count(*)                                           AS play_cnt,
        sum(is_valid_play)                                 AS valid_play_cnt,
        sum(CASE WHEN is_valid_play = 1 AND is_finish = 1 THEN 1 ELSE 0 END) AS finish_cnt,
        sum(is_bounce)                                     AS bounce_3s_cnt,
        sum(CASE WHEN is_valid_play = 1 THEN play_duration ELSE 0 END)       AS total_watch_sec,
        count(DISTINCT CASE WHEN is_valid_play = 1 THEN user_id END)         AS play_uv,
        sum(is_skip)                                       AS skip_cnt
    FROM win
    WHERE dt = DATE '{dt}'
    GROUP BY drama_id
),
view7 AS (
    SELECT drama_id, count(DISTINCT user_id) AS view_uv
    FROM win WHERE is_valid_play = 1 GROUP BY drama_id
),
binge AS (
    -- 口径严格对齐指标字典：7 日内观看该剧 ≥3 集 / 观看 ≥1 集。
    -- 短剧本就是强连看场景（单集 1-2 分钟），这个比率天然偏高，属正常形态。
    SELECT drama_id, count(*) AS binge_uv
    FROM (
        SELECT drama_id, user_id
        FROM win WHERE is_valid_play = 1
        GROUP BY drama_id, user_id
        HAVING count(DISTINCT episode_no) >= 3
    ) GROUP BY drama_id
),
inter AS (
    SELECT
        drama_id,
        count(*) FILTER (WHERE interaction_type = 'like')    AS like_cnt,
        count(*) FILTER (WHERE interaction_type = 'comment') AS comment_cnt,
        count(*) FILTER (WHERE interaction_type = 'collect') AS collect_cnt,
        count(*) FILTER (WHERE interaction_type = 'share')   AS share_cnt
    FROM dwd_fact_interaction
    WHERE dt = DATE '{dt}'
    GROUP BY drama_id
)
SELECT
    DATE '{dt}'            AS dt,
    d.drama_id,
    d.genre,
    d.play_cnt,
    d.valid_play_cnt,
    d.finish_cnt,
    d.bounce_3s_cnt,
    d.total_watch_sec,
    d.play_uv,
    d.skip_cnt,
    coalesce(v.view_uv, 0)  AS view_uv,
    coalesce(b.binge_uv, 0) AS binge_uv,
    coalesce(i.like_cnt, 0)    AS like_cnt,
    coalesce(i.comment_cnt, 0) AS comment_cnt,
    coalesce(i.collect_cnt, 0) AS collect_cnt,
    coalesce(i.share_cnt, 0)   AS share_cnt
FROM daily AS d
LEFT JOIN view7 AS v ON v.drama_id = d.drama_id
LEFT JOIN binge AS b ON b.drama_id = d.drama_id
LEFT JOIN inter AS i ON i.drama_id = d.drama_id
