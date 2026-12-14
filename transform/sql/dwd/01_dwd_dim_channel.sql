-- layer: dwd
-- name: dwd_dim_channel
-- mode: snapshot
-- 渠道一致性维表：只保留稳定属性，volume_weight 属于生成器参数，不外泄到分析层
SELECT
    channel_id,
    channel_name,
    channel_type
FROM ods_channel
ORDER BY channel_id
