# 红果短剧数据分析平台 · 常用操作
# Windows 无 make 时用：pwsh scripts/dev.ps1 <command>

.DEFAULT_GOAL := help
COMPOSE := docker compose

.PHONY: help up up-core down clean reset ps health logs topics gen seed rules transform gate reconcile lineage bench metrics snapshot validate ingest-templates collect agent web demo eval predict anomaly report coverage test lint ci

help:  ## 显示可用命令
	@echo "up        启动全栈（含 Airflow）"
	@echo "up-core   仅启动核心存储/队列（Kafka MinIO ClickHouse PG Redis）"
	@echo "down      停止容器（保留数据卷）"
	@echo "clean     停止并删除数据卷（不可恢复）"
	@echo "reset     删除本地数据湖与报告（不可恢复）"
	@echo "ps        查看容器状态"
	@echo "health    逐服务健康检查"
	@echo "topics    列出 Kafka topic"
	@echo "gen       生成 ODS 基线数据（默认截止今天，近30天/30万用户）"
	@echo "seed      一键数据准备：gen + transform + gate"
	@echo "rules     校验五条业务规律"
	@echo "transform 执行 DWD/DWS/ADS 分层加工"
	@echo "gate      数据质量门禁"
	@echo "reconcile 指标口径对账（DWD/DWS/ADS 逐日比对）"
	@echo "lineage   生成表级血缘"
	@echo "bench     查询性能基准（预聚合 vs 重算）"
	@echo "metrics   42 个指标可执行性校验"
	@echo "snapshot  打印核心指标快照"
	@echo "validate  校验指标字典"
	@echo "ingest-templates 生成真实数据导入模板（13 张 ODS 表）"
	@echo "collect   采集官网公开元数据 -> ods_drama/ods_episode（无登录态）"
	@echo "agent     自然语言问数（Agent，示例 q=\"最近7天各渠道的完播率\"）"
	@echo "web       启动对话工作台 http://127.0.0.1:8000"
	@echo "demo      一键演示：seed 后启动工作台"
	@echo "eval      跑 Golden Set 评测"
	@echo "predict   爆款预测（前3天表现 -> 后续一周是否进 Top10%）"
	@echo "anomaly   异常检测与维度归因"
	@echo "report    生成 30 天运营复盘报告（HTML）"
	@echo "coverage  测试覆盖率（核心模块门槛 70%）"
	@echo "test      运行测试"
	@echo "lint      代码风格检查"
	@echo "ci        validate + lint + coverage"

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

reset:  ## 删除本地数据湖/报告（不可恢复，谨慎）
	rm -rf data/lake artifacts reports
	@echo "本地数据已清空，执行 make seed 重建"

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

seed: gen transform gate  ## 一键数据准备：生成 + 分层加工 + 质量门禁
	@echo "数据已就绪，可执行 make demo"

rules:  ## 校验五条业务规律
	python -m datagen.cli rules --lake data/lake

transform:  ## 执行 DWD/DWS/ADS 分层加工
	python -m transform.cli run --lake data/lake

gate:  ## 数据质量门禁
	python -m transform.quality_cli gate --lake data/lake

reconcile:  ## 指标口径对账（DWD/DWS/ADS 逐日比对）
	python -m transform.quality_cli reconcile --lake data/lake

lineage:  ## 生成表级血缘
	python -m transform.quality_cli lineage --lake data/lake

bench:  ## 查询性能基准（预聚合 vs 重算）
	python scripts/bench_query.py --lake data/lake --runs 5 --out docs/perf.md

metrics:  ## 42 个指标可执行性校验
	python -m semantic.cli --lake data/lake --date 2026-01-30 --start 2026-01-24

snapshot:  ## 打印核心指标快照
	python scripts/metric_snapshot.py --lake data/lake

validate:  ## 校验指标字典
	python scripts/validate_metrics.py --summary

ingest-templates:  ## 生成真实数据导入模板
	python -m ingest.cli template --out ingest/templates

collect:  ## 采集官网公开元数据并落湖：make collect pages=3
	python -m collect.cli --out data/inbox --pages $(or $(pages),3) --max-episodes 100 --load --lake data/lake

agent:  ## 自然语言问数：make agent q="最近7天各渠道的完播率"
	python -m agent.cli --lake data/lake "$(q)"

web:  ## 启动对话工作台（SSE + 图表 + SQL 溯源）
	python -m api.server --lake data/lake --port 8000

demo:  ## 一键演示：数据就绪后启动工作台
	python -m api.server --lake data/lake --port 8000

eval:  ## Golden Set 评测（无密钥时临时取数用例自动跳过）
	python -m eval.run_eval --lake data/lake

predict:  ## 爆款预测：交叉验证 + 冷启动外推 + 消融
	python -m predict.cli --lake data/lake --out artifacts/hit_report.json

anomaly:  ## 异常检测与归因（默认扫核心 6 个指标）
	python -m anomaly.cli --lake data/lake

report:  ## 生成 30 天运营复盘报告
	python -m report.cli --lake data/lake --days 30 --out reports/latest.html

coverage:  ## 测试覆盖率（核心模块门槛 70%）
	python -m pytest tests -q --cov=agent --cov=anomaly --cov=api --cov=dashboards --cov=forecast --cov=report --cov=semantic --cov=eval --cov=transform --cov-report=term --cov-fail-under=70

test:  ## 运行测试
	python -m pytest tests -q

lint:  ## 代码风格
	python -m ruff check .
	python -m ruff format --check .

ci: validate lint coverage  ## 提交前全量校验
