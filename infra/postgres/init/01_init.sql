-- PostgreSQL 初始化：向量检索扩展 + Airflow 独立库 + 平台元数据 schema
-- 仅在卷首次初始化时执行（pg-data 已存在则跳过）

-- 1) 向量检索（M4 RAG 使用）
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pg_trgm;

-- 2) Airflow 独立数据库（与应用库隔离，避免调度元数据污染数仓配置）
CREATE DATABASE airflow;

-- 3) 平台元数据分区
CREATE SCHEMA IF NOT EXISTS meta;      -- 表目录、血缘、数据质量结果
CREATE SCHEMA IF NOT EXISTS semantic;  -- 指标字典入库、同义词、口径版本
CREATE SCHEMA IF NOT EXISTS agent;     -- 会话、trace、Golden Set、评测结果

COMMENT ON SCHEMA meta IS '表目录 / 血缘 / 数据质量结果';
COMMENT ON SCHEMA semantic IS '指标字典与口径版本，YAML 为唯一事实来源，此库为查询加速副本';
COMMENT ON SCHEMA agent IS 'Agent 会话、调用追踪、评测集与评测结果';
