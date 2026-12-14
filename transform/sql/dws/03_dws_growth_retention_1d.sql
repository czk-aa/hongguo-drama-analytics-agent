-- layer: dws
-- name: dws_growth_retention_1d
-- mode: full
-- 留存矩阵：唯一需要全量重建的表，因为同期群跨天，无法按单日切片独立计算。
-- cohort_type='new' 表示以注册日划分的同期群；retention_rate 保留原始比率供 LTV 累加。
WITH u AS (
    SELECT user_id, CAST(register_date AS DATE) AS register_date FROM dwd_dim_user
),
act AS (
    SELECT DISTINCT user_id, dt FROM dwd_fact_play_event WHERE is_valid_play = 1
),
cohort AS (
    SELECT register_date AS cohort_date, count(*) AS cohort_uv FROM u GROUP BY 1
),
obs AS (
    SELECT
        u.register_date AS cohort_date,
        date_diff('day', u.register_date, a.dt) AS day_n,
        count(DISTINCT u.user_id) AS retained_uv
    FROM u
    INNER JOIN act AS a
            ON a.user_id = u.user_id
           AND a.dt >= u.register_date
           AND a.dt <= u.register_date + 30
    GROUP BY 1, 2
)
SELECT
    DATE '{dt}'                       AS dt,
    o.cohort_date,
    'new'                             AS cohort_type,
    o.day_n,
    c.cohort_uv,
    o.retained_uv,
    o.retained_uv::DOUBLE / nullif(c.cohort_uv, 0) AS retention_rate
FROM obs AS o
INNER JOIN cohort AS c ON c.cohort_date = o.cohort_date
ORDER BY o.cohort_date, o.day_n
