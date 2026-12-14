-- ClickHouse 初始化：分层库
-- ods/dwd 落在 MinIO(Parquet)，此处分出 dws/ads 与实时区

CREATE DATABASE IF NOT EXISTS dws;   -- 轻度汇总（主题 + 时间粒度）
CREATE DATABASE IF NOT EXISTS ads;   -- 指标集市（看板与 Agent 唯一取数入口）
CREATE DATABASE IF NOT EXISTS rt;    -- 实时窗口聚合区（Structured Streaming 写入）

COMMENT ON DATABASE ads IS 'ADS 指标集市：仅此层对 Agent 开放查询';
COMMENT ON DATABASE dws IS 'DWS 轻度汇总：供 ADS 加工，不直接对外';
COMMENT ON DATABASE rt  IS '实时区：5s 微批窗口结果，TTL 7 天';
