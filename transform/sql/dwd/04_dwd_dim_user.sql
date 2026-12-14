-- layer: dwd
-- name: dwd_dim_user
-- mode: snapshot
-- 用户维表：年龄段在此固化，避免每个看板各写一套 CASE WHEN 导致口径不一致
SELECT
    user_id,
    age,
    gender,
    city_tier,
    province,
    device_type,
    CAST(register_date AS DATE) AS register_date,
    member_type,
    channel_id,
    CASE
        WHEN age < 24 THEN '18-23'
        WHEN age < 30 THEN '24-29'
        WHEN age < 36 THEN '30-35'
        WHEN age < 42 THEN '36-41'
        ELSE '42+'
    END AS age_group
FROM ods_user
