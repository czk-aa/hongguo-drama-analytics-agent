# 红果短剧数据分析平台 · 常用操作
# Windows 无 make 时用：pwsh scripts/dev.ps1 <command>

.DEFAULT_GOAL := help
COMPOSE := docker compose

.PHONY: help up up-core down clean ps health logs topics gen rules transform gate lineage metrics snapshot validate ingest-templates agent web eval predict anomaly test lint ci

help:  ## 显示可用命令
	@echo "up        启动全栈（含 Airflow）"
	@echo "up-core   仅启动核心存储/队列（Kafka MinIO ClickHouse PG Redis）"
	@echo "down      停止容器（保留数据卷）"
	@echo "clean     停止并删除数据卷（不可恢复）"
	@echo "ps        查看容器状态"
	@echo "health    逐服务健康检查"
	@echo "topics    列出 Kafka topic"
	@echo "gen       生成 ODS 基线数据（默认截止今天，近30天/30万用户）"
	@echo "rules     校验五条业务规律"
	@echo "transform 执行 DWD/DWS/ADS 分层加工"
	@echo "gate      数据质量门禁"
	@echo "lineage   生成表级血缘"
	@echo "metrics   42 个指标可执行性校验"
	@echo "snapshot  打印核心指标快照"
	@echo "validate  校验指标字典"
	@echo "ingest-templates 生成真实数据导入模板（13 张 ODS 表）"
	@echo "agent     自然语言问数（Agent，示例 q=\"最近7天各渠道的完播率\"）"
	@echo "web       启动对话工作台 http://127.0.0.1:8000"
	@echo "eval      跑 Golden Set 评测"
	@echo "predict   爆款预测（前3天表现 -> 后续一周是否进 Top10%）"
	@echo "anomaly   异常检测与维度归因"
	@echo "test      运行测试"
	@echo "lint      代码风格检查"
	@echo "ci        validate + lint + test"

up:  ## 启动全栈
	$(COMPOSE) up -d
	@echo "Airflow: http://localhost:8080 (admin/admin)  MinIO Console: http://localhost:9001"

up-core:  ## 仅启动核心组件
	$(COMPOSE) up -d kafka minio clickhouse postgres redis kafka-init minio-init

down:  ## 停止容器
	$(COMPOSE) down

clean:  ## 停止并清空数据卷
	$(COMPOSE) down -v
	@echo "数据卷已删除，下次 up 会重新初始化 PG 与 ClickHouse"

ps:  ## 容器状态
	$(COMPOSE) ps

health:  ## 健康检查
	$(COMPOSE) ps --format "table {{.Name}}\t{{.Status}}"

logs:  ## 跟踪日志（可加 s=kafka）
	$(COMPOSE) logs -f --tail=100 $(s)

topics:  ## Kafka topic 列表
	$(COMPOSE) exec kafka /opt/kafka/bin/kafka-topics.sh --bootstrap-server kafka:9092 --list

gen:  ## 生成 ODS 基线数据
	python -m datagen.cli gen --days 30 --users 300000 --dramas 800 --lake data/lake

rules:  ## 校验五条业务规律
	python -m datagen.cli rules --lake data/lake

transform:  ## 执行 DWD/DWS/ADS 分层加工
	python -m transform.cli run --lake data/lake

gate:  ## 数据质量门禁
	python -m transform.quality_cli gate --lake data/lake

lineage:  ## 生成表级血缘
	python -m transform.quality_cli lineage --lake data/lake

metrics:  ## 42 个指标可执行性校验
	python -m semantic.cli --lake data/lake --date 2026-01-30 --start 2026-01-24

snapshot:  ## 打印核心指标快照
	python scripts/metric_snapshot.py --lake data/lake

validate:  ## 校验指标字典
	python scripts/validate_metrics.py --summary

ingest-templates:  ## 生成真实数据导入模板
	python -m ingest.cli template --out ingest/templates

agent:  ## 自然语言问数：make agent q="最近7天各渠道的完播率"
	python -m agent.cli --lake data/lake "$(q)"

web:  ## 启动对话工作台（SSE + 图表 + SQL 溯源）
	python -m api.server --lake data/lake --port 8000

eval:  ## Golden Set 评测（无密钥时临时取数用例自动跳过）
	python -m eval.run_eval --lake data/lake

predict:  ## 爆款预测：交叉验证 + 冷启动外推 + 消融
	python -m predict.cli --lake data/lake --out artifacts/hit_report.json

anomaly:  ## 异常检测与归因（默认扫核心 6 个指标）
	python -m anomaly.cli --lake data/lake

test:  ## 运行测试
	python -m pytest tests -q

lint:  ## 代码风格
	python -m ruff check agent anomaly api dashboards datagen eval ingest predict semantic scripts tests transform
	python -m ruff format --check agent anomaly api dashboards datagen eval ingest predict semantic scripts tests transform

ci: validate lint test  ## 提交前全量校验
