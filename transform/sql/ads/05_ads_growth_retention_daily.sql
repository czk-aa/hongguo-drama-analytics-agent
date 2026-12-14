-- layer: ads
-- name: ads_growth_retention_daily
-- mode: full
-- 留存矩阵（契约中唯一的全量重建表）：同期群跨天，无法按单日切片独立计算。
-- 两种同期群都要出：
--   new = 按注册日划分（用于新增留存、渠道质量对比）
--   all = 按首次活跃日划分（用于 LTV 累加，字典里的 LTV 指标依赖它）
WITH u AS (
    SELECT user_id, CAST(register_date AS DATE) AS register_date, channel_id
    FROM dwd_dim_user
),
act AS (
    SELECT DISTINCT user_id, dt FROM dwd_fact_play_event WHERE is_valid_play = 1
),
first_act AS (
    SELECT user_id, min(dt) AS first_dt FROM act GROUP BY 1
),
cohort_new AS (
    SELECT register_date AS cohort_date, channel_id, count(*) AS cohort_uv
    FROM u GROUP BY 1, 2
),
obs_new AS (
    SELECT u.register_date AS cohort_date, u.channel_id,
           date_diff('day', u.register_date, a.dt) AS day_n,
           count(DISTINCT u.user_id) AS retained_uv
    FROM u
    INNER JOIN act AS a
            ON a.user_id = u.user_id
           AND a.dt >= u.register_date
           AND a.dt <= u.register_date + 30
    GROUP BY 1, 2, 3
),
cohort_all AS (
    SELECT f.first_dt AS cohort_date, u.channel_id, count(*) AS cohort_uv
    FROM first_act AS f
    INNER JOIN u ON u.user_id = f.user_id
    GROUP BY 1, 2
),
obs_all AS (
    SELECT f.first_dt AS cohort_date, u.channel_id,
           date_diff('day', f.first_dt, a.dt) AS day_n,
           count(DISTINCT u.user_id) AS retained_uv
    FROM first_act AS f
    INNER JOIN act AS a
            ON a.user_id = f.user_id
           AND a.dt >= f.first_dt
           AND a.dt <= f.first_dt + 30
    INNER JOIN u ON u.user_id = f.user_id
    GROUP BY 1, 2, 3
)
SELECT DATE '{dt}' AS dt, o.cohort_date, 'new' AS cohort_type, o.day_n, o.channel_id,
       c.cohort_uv, o.retained_uv,
       o.retained_uv::DOUBLE / nullif(c.cohort_uv, 0) AS retention_rate
FROM obs_new AS o
INNER JOIN cohort_new AS c
        ON c.cohort_date = o.cohort_date AND c.channel_id = o.channel_id

UNION ALL

SELECT DATE '{dt}' AS dt, o.cohort_date, 'all' AS cohort_type, o.day_n, o.channel_id,
       c.cohort_uv, o.retained_uv,
       o.retained_uv::DOUBLE / nullif(c.cohort_uv, 0) AS retention_rate
FROM obs_all AS o
INNER JOIN cohort_all AS c
        ON c.cohort_date = o.cohort_date AND c.channel_id = o.channel_id
