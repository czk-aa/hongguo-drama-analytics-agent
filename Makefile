# 红果短剧数据分析平台 · 常用操作
# Windows 无 make 时用：pwsh scripts/dev.ps1 <command>

.DEFAULT_GOAL := help
COMPOSE := docker compose

.PHONY: help up up-core down clean ps health logs topics validate test lint ci

help:  ## 显示可用命令
	@echo "up        启动全栈（含 Airflow）"
	@echo "up-core   仅启动核心存储/队列（Kafka MinIO ClickHouse PG Redis）"
	@echo "down      停止容器（保留数据卷）"
	@echo "clean     停止并删除数据卷（不可恢复）"
	@echo "ps        查看容器状态"
	@echo "health    逐服务健康检查"
	@echo "topics    列出 Kafka topic"
	@echo "validate  校验指标字典"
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

validate:  ## 校验指标字典
	python scripts/validate_metrics.py --summary

test:  ## 运行测试
	python -m pytest tests -q

lint:  ## 代码风格
	python -m ruff check scripts tests
	python -m ruff format --check scripts tests

ci: validate lint test  ## 提交前全量校验
