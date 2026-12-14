-- layer: ads
-- name: ads_content_episode_daily
-- mode: daily
-- 分集粒度集市：定位跳出点与集间衰减，avg_position_sec 是"用户在哪一秒走"的直接证据。
WITH ev AS (
    SELECT
        p.drama_id, p.episode_no, p.genre, p.user_id,
        p.is_valid_play, p.is_finish, p.position_end
    FROM dwd_fact_play_event AS p
    WHERE p.dt = DATE '{dt}'
),
agg AS (
    SELECT
        ev.drama_id, ev.episode_no,
        any_value(ev.genre)                                          AS genre,
        max(CASE WHEN e.is_pay_node = 1 THEN 1 ELSE 0 END)            AS is_pay_node,
        count(*)                                                     AS play_cnt,
        sum(ev.is_valid_play)                                        AS valid_play_cnt,
        sum(CASE WHEN ev.is_valid_play = 1 AND ev.is_finish = 1 THEN 1 ELSE 0 END) AS finish_cnt,
        sum(CASE WHEN ev.is_valid_play = 1 THEN ev.position_end ELSE 0 END)        AS total_watch_sec,
        avg(CASE WHEN ev.is_valid_play = 1 THEN ev.position_end END)  AS avg_position_sec
    FROM ev
    INNER JOIN dwd_dim_episode AS e
            ON e.drama_id = ev.drama_id AND e.episode_no = ev.episode_no
    GROUP BY 1, 2
),
churn AS (
    -- 流失：看完本集后，当日不再观看下一集的用户数（衡量"集尾钩子"是否有效）
    SELECT cur.drama_id, cur.episode_no, count(*) AS churn_uv
    FROM ev AS cur
    WHERE cur.is_valid_play = 1
      AND NOT EXISTS (
          SELECT 1 FROM ev AS nxt
          WHERE nxt.drama_id = cur.drama_id
            AND nxt.episode_no = cur.episode_no + 1
            AND nxt.user_id = cur.user_id
      )
    GROUP BY 1, 2
)
SELECT
    DATE '{dt}' AS dt,
    a.drama_id, a.episode_no, a.genre, a.is_pay_node,
    a.play_cnt, a.valid_play_cnt, a.finish_cnt,
    a.total_watch_sec,
    coalesce(a.avg_position_sec, 0) AS avg_position_sec,
    coalesce(c.churn_uv, 0)         AS churn_uv
FROM agg AS a
LEFT JOIN churn AS c ON c.drama_id = a.drama_id AND c.episode_no = a.episode_no
