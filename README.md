# 红果短剧数据分析平台 · AI 智能体

[![CI](https://github.com/czk-aa/hongguo-drama-analytics-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/czk-aa/hongguo-drama-analytics-agent/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Tests](https://img.shields.io/badge/tests-316%20passed-brightgreen.svg)](#评测与实测数字)
[![React 19](https://img.shields.io/badge/React-19-61DAFB?logo=react&logoColor=white)](web)

一句话：把短剧的播放、增长、变现、投放数据做成**可审计的分层数仓 + 能问、能画、能归因、能预测、能出报告的分析智能体**。所有数字来自同一套指标语义层，问到哪都能点开 SQL 溯源。

> **⚠️ 关于数据来源（请先看这条）**
>
> 本项目**不含任何真实用户数据**。所有经营指标（播放事件、订单、会话、投放）均由 `datagen/` 仿真生成：
> 30 万用户 / 800 部剧 / 396 万播放事件 / 30 天。生成器按 5 条业务规律约束（流量集中度、留存衰减、
> 付费卡点、渠道差异、周内节律），每条规律都有断言校验（`python -m datagen.cli rules`）。
>
> 真实的播放/付费/投放数据属于平台内部埋点，**外部无法合法获取**，因此这里选择"用可控仿真数据
> 把整条数据链路跑通"，而不是伪造数据来源。要接入真实数据，走 `ingest` 契约导入（见
> [真实数据接入](#真实数据接入)），下游 DWD/DWS/ADS 无需改动。
>
> 另有一个例外：`collect/` 模块采集的**剧集维表**（剧名、题材、集数、上线时间、演员）来自红果官网
> 公开页面，是真实数据，可直接产出符合 `ingest` 契约的 CSV。

**目录**：[功能特性](#功能特性) · [架构](#架构) · [快速开始](#快速开始) · [使用示例](#使用示例) · [演示脚本](#3-分钟演示脚本) · [真实数据接入](#真实数据接入) · [评测](#评测与实测数字) · [安全](#安全与行级隔离) · [设计取舍](#关键设计取舍) · [贡献](#贡献) · [许可证](#许可证)

## 项目截图

| 对话工作台 | 主题看板 |
|---|---|
| ![对话工作台](docs/screenshots/workbench.png) | ![主题看板](docs/screenshots/dashboards.png) |

![登录页](docs/screenshots/login.png)

## 功能特性

| 能力 | 形态 | 关键指标 |
|---|---|---|
| 指标查询 | 自然语言 → 语义层取数 + 图表 + SQL 溯源 | 42 个指标、Golden Set 198/198 EX（200 条） |
| 口径问答 | 指标字典检索，答案带公式与口径 | 不调用模型记忆，可引用 |
| 临时取数 | LLM 生成 SQL → AST 只读校验 → 限量 | 危险 SQL 100% 拦截 |
| 爆款预测 | 前 3 天表现 → 是否进 Top10% | AUC / AP / Top-K 命中率 |
| 异常归因 | 规则 + 周内基线 MAD，按维度拆贡献 | 注入召回 60/60，日均误报 0.07 |
| 趋势预测 | 7/14/30 天点预测 + 80%/95% 区间 | DAU 回测 MAPE 0.5% |
| 主题看板 | 7 个（大盘/内容/短剧/增长/变现/投放/新剧预测） | 每块数字带 SQL |
| 异常告警 | 看板顶部告警条 + 归因 | 与问答同一判定 |
| 运营报告 | 一键导出 HTML/Markdown/JSON | 结论句必带本期数字 |
| 真实数据接入 | 13 张 ODS 契约 + 批量导入 + 接入演练 | 108.6 万行导入，门禁与对账全绿 |
| 公开元数据采集 | 官网 SSR → 符合 ODS 契约的 CSV | 120 部真实剧集，19 位 ID 零精度丢失 |
| 数据质量门禁 | 五类 18 条规则，失败阻断下游 | 18/18 通过 |
| 跨层指标对账 | DWD→DWS→ADS 逐日比对 7 条规则 | 7/7 通过，去重偏差有书面容差 |
| 查询性能 | 预聚合 + 分区裁剪 | 平均 9.5x（[实测](docs/perf.md)） |
| 工程化 | 鉴权/行级隔离、监控指标、CI、覆盖率 | 316 测试，核心覆盖率 75% |

## 架构

```mermaid
flowchart LR
  G[生成器/导入器] --> ODS[ODS parquet]
  ODS --> DWD[DWD 明细]
  DWD --> DWS[DWS 汇总]
  DWS --> ADS[ADS 主题宽表]
  ADS --> Q[质量门禁/对账/血缘]
  ADS --> SEM[指标语义层 42 指标]
  SEM --> AG[LangGraph 智能体]
  AG --> R[路由]
  R --> M[指标查询]
  R --> N[临时取数 + SQLGuard]
  R --> K[口径问答]
  R --> P[爆款预测]
  R --> A[异常检测/归因]
  R --> F[趋势预测]
  M & N & K & P & A & F --> C[图表] --> CR[自检] --> ANS[回答/SSE]
  AG --> API[FastAPI 工作台]
  API --> D[主题看板 / 告警]
  API --> RP[一键运营报告]
  API --> MT[/api/metrics 监控]
```

技术栈：Python 3.13 + DuckDB/Parquet（替代 ClickHouse/Spark，单机可复现）+ FastAPI + LangGraph + SQLGlot + 轻量规则/统计模型；前端为 Vite + React + TypeScript + Tailwind + shadcn/ui + Magic UI + 自研 SVG 图表。没有 Docker 也能全链路跑通。

## 环境要求

| 依赖 | 版本 | 用途 |
|---|---|---|
| Python | 3.11+（推荐 3.13） | 后端、数据处理、测试 |
| Node.js | 20+ | 仅修改 `web/` 前端时需要；运行期不需要 |
| PowerShell | 5.1 或 7+ | Windows 脚本入口；Linux/macOS 可用 `make` |

不依赖 Docker：DuckDB + Parquet 单机跑通全链路；`docker-compose.yml` 与 Airflow DAG 只是可选骨架。

## 快速开始

```powershell
git clone https://github.com/czk-aa/hongguo-drama-analytics-agent.git
cd hongguo-drama-analytics-agent
pip install -r requirements-dev.txt

# 一条命令：检查环境 -> 准备数据 -> 自检 -> 启动（http://127.0.0.1:8000/app/）
pwsh scripts/dev.ps1 bootstrap
```

想跳过首次数据生成：从 [Releases](https://github.com/czk-aa/hongguo-drama-analytics-agent/releases) 下载 `demo_lake.zip` 放进 `artifacts/`，`bootstrap` 会自动走恢复路径，几秒完成。

`bootstrap` 依次做四件事：校验 Python 3.11+ 与依赖 → 校验数据湖（不完整时优先从 `artifacts/demo_lake.zip` 恢复，没有快照才现场生成）→ 打印自检（数据截止 / 指标数 / 看板数 / 首屏体积）→ 启动工作台。

分步执行（等价）：

```powershell
pip install -r requirements-dev.txt
pwsh scripts/dev.ps1 seed      # 生成 -> 分层加工 -> 质量门禁
pwsh scripts/dev.ps1 demo      # 启动工作台
```

演示快照约 10 MB，只含 ADS/DWS/质量结果与 DWD 维度表（事实表不入包），用于换机器时秒级冷启动：

```powershell
pwsh scripts/dev.ps1 snapshot-pack      # 打包到 artifacts/demo_lake.zip
pwsh scripts/dev.ps1 snapshot-restore   # 另一台机器上恢复
pwsh scripts/dev.ps1 lake-verify        # 校验 4 张关键表是否齐全
```

前端只有改源码才需要 Node：`cd web; npm install; npm run build`（构建产物已提交，运行期不需要 Node）。

没有 PowerShell 7 时，把 `pwsh scripts/dev.ps1 <命令>` 换成 `powershell -File scripts/dev.ps1 <命令>` 即可（Windows 11 自带的 5.1 可用）。

常用入口：

- 对话工作台：`http://127.0.0.1:8000/app/`
- 带问题直达：`http://127.0.0.1:8000/app/?q=最近7天各渠道的完播率`
- 主题看板：`http://127.0.0.1:8000/app/dashboards#monetization`
- 登录页：`http://127.0.0.1:8000/app/login`（开启鉴权时未登录会自动跳转，登录后回到原地址）
- 运营报告：`pwsh scripts/dev.ps1 report`（或页面右上角「导出报告」）
- 运行指标：`GET /api/metrics`（开启鉴权后需 admin 令牌）

## 使用示例

**页面**：打开 `/app/` 点首屏演示脚本任意一条，或直接输入问题；`/app/dashboards` 切换 7 个主题看板，可切 7/14/30 天并导出报告；开启鉴权后访问 `/app/login` 用令牌登录。

**接口**

```bash
# 健康检查：数据截止日、指标数、是否接入模型
curl http://127.0.0.1:8000/api/health

# 流式问答（SSE）：stage 事件推送分析阶段，done 事件带回答、图表与 SQL
curl -N -X POST http://127.0.0.1:8000/api/ask \
  -H "Content-Type: application/json" \
  -d '{"question":"最近7天各渠道的完播率"}'

# 导出 7 天运营报告
curl -o report.html "http://127.0.0.1:8000/api/report?days=7&format=html"

# 开启鉴权后带令牌
curl -H "X-API-Key: tok-analyst" http://127.0.0.1:8000/api/dashboards
```

**Python 最小调用**

```python
import json

import requests

with requests.post(
    "http://127.0.0.1:8000/api/ask",
    json={"question": "预测下周的日活"},
    stream=True,
) as response:
    for line in response.iter_lines(decode_unicode=True):
        if line and line.startswith("data:"):
            payload = json.loads(line[5:])
            if "answer" in payload:
                print(payload["answer"])
```

## 前端（React SPA）

- 技术栈：Vite + React 19 + TypeScript + Tailwind CSS + shadcn/ui（Radix）+ Magic UI + 自研 SVG 图表（单调三次插值 + ResizeObserver，无图表库依赖）。
- 源码在 `web/`，构建产物在 `api/static/web/`，运行期不需要 Node。
- 特性：SSE 流式阶段、亮/暗色主题、390px 响应式、KPI 骨架屏、图表 Resize 自适应、SQL 抽屉、SEO 友好的静态入口。
- 按需加载：路由、回答组件、SQL 抽屉均使用 `React.lazy` 拆包；首屏 JS 约 411KB（gzip 约 142KB），登录页单独 8KB chunk，看板首开约 353KB（此前图表库单包就有 412KB）。图表支持悬停对比、80% 预测区间带与暗色主题。
- 登录与守卫：`/app/login` 为令牌登录页，登录态写 HttpOnly Cookie（7 天），`RequireSession` 负责未登录跳转与 `next` 回跳；页面右上角显示角色徽章与「退出」。
- 路由：`/app/`（工作台）、`/app/dashboards`（看板）、`/app/login`（登录）；FastAPI 负责 SPA 回退，直接刷新子路由不会 404。

## 3 分钟演示脚本

打开 `/app/`，首屏「演示脚本」按顺序点即可，每一步都有预期结果：

1. 最近7天各渠道的完播率 —— 5 个渠道横向柱图 + 口径与 SQL。
2. 为什么12月6日付费率跌了 —— 定位 1 条统计异常（-10.4%），给出渠道 Top3 贡献。
3. 预测下周的日活 —— 7 天点预测 + 80% 区间 + 回测 MAPE。
4. 找出最近7天播放量最高的5部剧 —— Top5 榜单 + 完整 SQL。
5. 完播率的统计口径是什么 —— 指标字典回答，不调用模型记忆。
6. 预测下个月的投放ROI —— 能力边界：明确拒答，不编数字。

再切到「主题看板 → 变现 → 最近 30 天」看两条异常告警与 KPI 趋势，点右上角「导出报告」拿到 HTML 复盘。

## 评测与实测数字

| 项目 | 结果 | 口径 |
|---|---|---|
| Golden Set EX | 198/198 = 100% | `python -m eval.run_eval --lake data/lake`（200 条，2 条 90 日 LTV 因窗口不足跳过） |
| 图表合法率 | 29/29 = 100% | vega-lite spec 结构校验 |
| 拒答质量 | 2/2 = 100% | 能力边界问题必须拒答且无编造数字 |
| 异常注入召回 | 60/60 = 100% | 下跌 30% / 上涨 40%，按日期命中 |
| 干净序列日均误报 | 0.07 | 30 天 × 6 指标，仅 2 条真实信号 |
| DAU 预测 MAPE | 0.5% | walk-forward 2 折 × 7 天 |
| 测试 / 覆盖率 | 316 passed / 75% | `make coverage`（门槛 70%） |
| 数据质量门禁 | 18/18 通过 | `make gate`（完整性/唯一性/合法性/一致性/及时性） |
| 跨层指标对账 | 7/7 通过 | `make reconcile`（DWD→DWS→ADS 逐日比对） |
| 接入对账 | 3/3 指标逐日一致 | `python -m scripts.ingest_rehearsal --fresh` |

### 查询性能实测

看板与 Agent 反复执行同一批聚合，所以做了预聚合：ADS 宽表 218,803 行 → 按
`(dt, genre, channel_id)` 预聚合后 1,050 行（**208x 压缩**），构建一次约 150 ms。
每项跑 5 次取中位数，首轮预热剔除：

| 查询 | 基线 (ms) | 预聚合后 (ms) | 提速 |
|---|---:|---:|---:|
| 完播率趋势（30 天按日） | 31.70 | 3.95 | **8.02x** |
| 题材 Top | 32.74 | 3.61 | **9.07x** |
| 题材 × 渠道交叉 | 41.06 | 3.69 | **11.13x** |
| 单日全站 KPI（看板首屏） | 46.82 | 4.84 | **9.67x** |

复跑：`make bench`（结果写入 [`docs/perf.md`](docs/perf.md)，含环境与数据量）。

> 踩过的坑：第一版"优化"是手写列清单、两阶段聚合、投影下推，实测只有 0.88x–1.11x——
> 因为 DuckDB 读 Parquet 本来就会做列裁剪与投影下推，这些属于**假优化**。
> 真正有效的是预聚合。所以这里给出的是可复现的测量，而不是拍脑袋的秒数。

## 安全与行级隔离

设置环境变量 `API_KEYS` 后启用令牌（留空为本机演示模式）：

```powershell
$env:API_KEYS='{"tok-viewer":{"role":"viewer"},"tok-analyst":{"role":"analyst","channels":["1"]},"tok-admin":{"role":"admin"}}'
```

- 角色：`viewer` 看板/报告、`analyst` 加问答、`admin` 加 `/api/metrics`。
- 登录：页面 `/app/login` 输入令牌 → `POST /api/auth/login` 写入 HttpOnly Cookie；也支持请求头 `X-API-Key: <token>` 与 `?token=<token>`。`GET /api/auth/session` 供前端守卫判断登录态，`POST /api/auth/logout` 清除 Cookie。
- 渠道范围是**行级隔离**：查询强制 `channel_id IN (...)`；预测/归因/临时取数/报告等全站级能力直接拒绝，避免「假过滤」。
- 前端按角色收敛入口：只读角色禁用提问与演示脚本，渠道令牌隐藏「导出报告」与「新剧预测」；后端仍是唯一权限边界，前端只提前提示。

## 真实数据接入

外部系统按 ODS 契约导出 CSV/JSON，导入器负责校验、分区落湖，之后与仿真数据走同一条 DWD/DWS/ADS 链路。

```powershell
python -m ingest.cli tables                      # 查看 13 张表的字段、主键、分区
python -m ingest.cli template --out ingest/templates   # 生成 CSV 模板
python -m ingest.cli validate --table ods_play_event --source data/inbox/play.csv   # 只校验
python -m ingest.cli load     --table ods_play_event --source data/inbox/play.csv   # 单表入湖
python -m ingest.cli load-dir --inbox data/inbox/sample --require-all               # 整批入湖
```

`load-dir` 会先校验目录内所有表，任何一张缺列/类型错/主键重复都整批不落湖，避免半批数据污染下游。

接入演练（用结构真实的样例 inbox 证明这条链路不是摆设）：

```powershell
python -m scripts.ingest_rehearsal --fresh
```

实测结果：13 张表 / 1,086,391 行导入 → 独立跑完分层 → 质量门禁与指标对账全绿 → 与主湖逐日对账（播放事件数、有效播放、DAU）完全一致。样例 inbox 由现有数据湖导出（`data/inbox/sample`，约 74MB），可随时用 `python scripts/export_ingest_sample.py --force` 重新生成。

边界：不含爬虫与登录态，也没有真实外部数据源；样例数据仍是仿真生成，但字段、类型、分区与契约一致，真实导出文件放进同一个 inbox 即可复用整条链路。

## 监控

`GET /api/metrics` 返回四组指标：请求总量/错误/分接口耗时、问答总量/按路由/延迟、各节点阶段耗时、LLM 调用次数/错误/token。内存环形缓冲，重启清零；字段稳定，后续可平移到 Prometheus exporter。

## 目录

```
agent/        LangGraph 状态机、路由、SQLGuard、语义取数、LLM 接入
semantic/     指标字典（42 个）与渲染器
transform/    分层加工、质量门禁、指标对账、血缘
datagen/      仿真数据生成器（业务规律 + 断言）
ingest/       真实数据导入器（ODS 契约 13 表）
collect/      官网公开元数据采集（产出符合 ODS 契约的 CSV）
anomaly/      异常检测、维度归因、CLI
forecast/     趋势预测（趋势 × 星期因子 + 回测）
predict/      爆款预测（特征/标签/交叉验证/冷启动）
dashboards/   主题看板与告警区块
report/       运营报告（HTML/Markdown/JSON + SVG）
api/          FastAPI 工作台、鉴权、监控指标
eval/         Golden Set 与注入式异常评估
web/          新版 React SPA（Vite + shadcn/ui + Magic UI + 自研 SVG 图表）
airflow/      每日调度 DAG（增量 → 加工 → 门禁 → 对账 → 自检）
docs/         截图、性能记录与文档资源
.github/      CI 工作流、Issue/PR 模板、Dependabot
tests/        316 条单元/集成测试
scripts/      dev.ps1、指标校验、性能基准、数据湖快照、接入样例与演练
```

## 关键设计取舍

| 决策 | 为什么 | 代价 |
|---|---|---|
| DuckDB + Parquet 而非 ClickHouse/Spark | Windows 单机可复现，一条命令跑通全链路 | 无分布式与流式能力 |
| 路由用规则而非让 LLM 自由决定 | 路径可枚举、可断言、可回放 | 问法超出词表会归到拒答 |
| 比率指标从分子分母重聚合 | 直接平均会算错完播率/付费率 | 依赖指标模板可拆分子分母 |
| 预测用趋势 × 星期因子 | 可解释、毫秒级、可回测 | 不含外生事件（投放/上新） |
| 异常用规则 + MAD 双通道 | 规则抓突降、MAD 抓模式偏离 | 强周期指标需按周基线 |
| 门禁与对账分成两道关 | 门禁查脏数据，对账查加工是否算错，只做前者会漏 | 多一次全量扫描 |
| 预聚合而非手写优化 SQL | 实测手写列裁剪只有 1.11x（DuckDB 已自动做），预聚合 9.5x | 预聚合表需随加工一起刷新 |
| 报告图表服务端 SVG | 不依赖浏览器/Node，导出即所见 | 图表样式比前端渲染简单 |
| 行级隔离用白名单而非视图 | 真实改 SQL，测得到 | 只支持渠道维度 |

## 已知限制

- **经营数据全部是仿真的**（播放/订单/会话/投放），真实数据只能通过 `ingest` 契约批量导入（已做契约级演练）。
  唯一真实的来源是 `collect/` 采集的剧集维表（剧名/题材/集数/上线时间/演员）。
  契约里 13 张表有 11 张是平台内部埋点，外部拿不到，这决定了本项目**无法**用真实数据算完播率、付费率等核心指标。
- 登录是令牌制而非账号体系：没有注册与找回，令牌由部署方通过 `API_KEYS` 下发，登录态为 7 天 HttpOnly Cookie。
- 指标预测只覆盖 6 个大盘指标白名单；剧集级与 ROI 类不做外推。
- 每日调度 DAG（`airflow/dags/hongguo_daily_pipeline.py`）已编写并通过本地链路验证，
  但**尚未在真实 Airflow 中运行过**；本地仍以脚本串行执行。
- 预聚合表覆盖题材/渠道维度；剧目级 Top 榜与城市/设备下钻仍回 ADS 宽表，未做进一步物化。
- Golden Set 200 条已覆盖 42 个指标与全部路由；90 日 LTV 类指标需要更长数据窗口，当前自动跳过。

## 开发

```powershell
pwsh scripts/dev.ps1 lint       # ruff check + format check
pwsh scripts/dev.ps1 test       # pytest
pwsh scripts/dev.ps1 coverage   # 覆盖率，门槛 70%
pwsh scripts/dev.ps1 gate       # 数据质量门禁（18 条）
pwsh scripts/dev.ps1 reconcile  # 跨层指标对账（7 条）
pwsh scripts/dev.ps1 bench      # 查询性能基准
pwsh scripts/dev.ps1 ci         # 字典 + lint + 覆盖率
```

CI 见 `.github/workflows/ci.yml`：Ubuntu / Windows 双平台跑字典校验、lint、格式、测试与覆盖率门槛。

## 贡献

欢迎 Issue、PR 与 Discussions。开始之前请先读 [CONTRIBUTING.md](CONTRIBUTING.md)：里面写了本地启动、常用命令、代码规范与提交约定（Conventional Commits）。前端改动需要重新构建并把 `api/static/web` 产物一起提交。

- Bug / 功能建议：[Issues](https://github.com/czk-aa/hongguo-drama-analytics-agent/issues)（有模板）
- 使用问题 / 方案讨论：[Discussions](https://github.com/czk-aa/hongguo-drama-analytics-agent/discussions)
- 安全问题：请按 [SECURITY.md](SECURITY.md) 私下报告
- 社区规范：[CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)

## 许可证

本项目以 [MIT License](LICENSE) 开源，Copyright (c) 2026 czk-aa。

数据为程序生成的仿真数据，不含任何真实用户信息；项目仅用于技术演示与学习。
