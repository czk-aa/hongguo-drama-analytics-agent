# 红果短剧数据分析平台 · AI 智能体

一句话：把短剧的播放、增长、变现、投放数据做成**可审计的分层数仓 + 能问、能画、能归因、能预测、能出报告的分析智能体**。所有数字来自同一套指标语义层，问到哪都能点开 SQL 溯源。

> 数据为仿真实测：30 万用户 / 800 部剧 / 396 万播放事件 / 30 天（截止 2026-12-14）。生成器注入了集中度、留存衰减、付费卡点、渠道差异、周内节律五类业务规律，并有断言校验，不是随机数。

## 能力

| 能力 | 形态 | 关键指标 |
|---|---|---|
| 指标查询 | 自然语言 → 语义层取数 + 图表 + SQL 溯源 | 42 个指标、Golden Set 198/198 EX（200 条） |
| 口径问答 | 指标字典检索，答案带公式与口径 | 不调用模型记忆，可引用 |
| 临时取数 | LLM 生成 SQL → AST 只读校验 → 限量 | 危险 SQL 100% 拦截 |
| 爆款预测 | 前 3 天表现 → 是否进 Top10% | AUC / AP / Top-K 命中率 |
| 异常归因 | 规则 + 周内基线 MAD，按维度拆贡献 | 注入召回 60/60，日均误报 0.07 |
| 趋势预测 | 7/14/30 天点预测 + 80%/95% 区间 | DAU 回测 MAPE 0.5% |
| 主题看板 | 6 个（大盘/内容/增长/变现/投放/新剧预测） | 每块数字带 SQL |
| 异常告警 | 看板顶部告警条 + 归因 | 与问答同一判定 |
| 运营报告 | 一键导出 HTML/Markdown/JSON | 结论句必带本期数字 |
| 工程化 | 鉴权/行级隔离、监控指标、CI、覆盖率 | 263 测试，核心覆盖率 76% |

## 架构

```mermaid
flowchart LR
  G[生成器/导入器] --> ODS[ODS parquet]
  ODS --> DWD[DWD 明细]
  DWD --> DWS[DWS 汇总]
  DWS --> ADS[ADS 主题宽表]
  ADS --> Q[质量门禁/血缘]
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

技术栈：Python 3.13 + DuckDB/Parquet（替代 ClickHouse/Spark，单机可复现）+ FastAPI + LangGraph + SQLGlot + 轻量规则/统计模型；前端为 Vite + React + TypeScript + Tailwind + shadcn/ui + Magic UI + Recharts。没有 Docker 也能全链路跑通。

## 快速开始

```powershell
pip install -r requirements-dev.txt

# 1) 数据就绪：生成 -> 分层加工 -> 质量门禁
pwsh scripts/dev.ps1 seed

# 2) 前端构建（源码在 web/，构建产物已提交；改前端时才需要）
cd web
npm install
npm run build
cd ..

# 3) 启动工作台（http://127.0.0.1:8000/app/）
pwsh scripts/dev.ps1 demo
```

有 make 的环境等价命令：`make seed && make demo`。

常用入口：

- 对话工作台：`http://127.0.0.1:8000/app/`
- 带问题直达：`http://127.0.0.1:8000/app/?q=最近7天各渠道的完播率`
- 主题看板：`http://127.0.0.1:8000/app/dashboards#monetization`
- 旧版页面（回滚用）：`http://127.0.0.1:8000/legacy`、`/legacy/dashboards`
- 运营报告：`pwsh scripts/dev.ps1 report`（或页面右上角「导出报告」）
- 运行指标：`GET /api/metrics`（开启鉴权后需 admin 令牌）

## 新版前端（React SPA）

- 技术栈：Vite + React 19 + TypeScript + Tailwind CSS + shadcn/ui（Radix）+ Magic UI + Recharts。
- 源码在 `web/`，构建产物在 `api/static/web/`，运行期不需要 Node。
- 特性：SSE 流式阶段、亮/暗色主题、390px 响应式、KPI 骨架屏、图表 Resize 自适应、SQL 抽屉、SEO 友好的静态入口。
- 按需加载：路由、回答组件、SQL 抽屉均使用 `React.lazy` 拆包；首屏 JS 从约 960KB 降到约 408KB（gzip 约 141KB），Recharts 在问答/看板出现时才加载。
- 路由：`/app/`（工作台）、`/app/dashboards`（看板）；FastAPI 负责 SPA 回退，直接刷新子路由不会 404。

## 3 分钟演示脚本

1. 看板「变现」，区间切到「最近 30 天」：顶部异常告警 2 条（12-05/12-06 付费率下跌，含渠道归因），KPI 与趋势图。
2. 工作台问「最近7天各渠道的完播率」：语义层取数、折线/柱状图、SQL 溯源。
3. 问「为什么12月6日付费率跌了」：定位 1 条统计异常（-10.4%），给出渠道 Top3 变化。
4. 问「预测下周的日活」：7 天点预测 + 区间 + 回测 MAPE。
5. 问「预测下个月的投放ROI」：明确拒答（白名单外），不编数。
6. 点「导出报告」：HTML 报告含结论、KPI、内联 SVG 图、告警、预测、拆解表与质量门禁。

## 评测与实测数字

| 项目 | 结果 | 口径 |
|---|---|---|
| Golden Set EX | 198/198 = 100% | `python -m eval.run_eval --lake data/lake`（200 条，2 条 90 日 LTV 因窗口不足跳过） |
| 图表合法率 | 29/29 = 100% | vega-lite spec 结构校验 |
| 拒答质量 | 2/2 = 100% | 能力边界问题必须拒答且无编造数字 |
| 异常注入召回 | 60/60 = 100% | 下跌 30% / 上涨 40%，按日期命中 |
| 干净序列日均误报 | 0.07 | 30 天 × 6 指标，仅 2 条真实信号 |
| DAU 预测 MAPE | 0.5% | walk-forward 2 折 × 7 天 |
| 测试 / 覆盖率 | 263 passed / 76% | `make coverage`（门槛 70%） |

## 安全与行级隔离

设置环境变量 `API_KEYS` 后启用令牌（留空为本机演示模式）：

```powershell
$env:API_KEYS='{"tok-viewer":{"role":"viewer"},"tok-analyst":{"role":"analyst","channels":["1"]},"tok-admin":{"role":"admin"}}'
```

- 角色：`viewer` 看板/报告、`analyst` 加问答、`admin` 加 `/api/metrics`。
- 请求头 `X-API-Key: <token>`；浏览器可用 `?token=<token>` 种 Cookie。
- 渠道范围是**行级隔离**：查询强制 `channel_id IN (...)`；预测/归因/临时取数/报告等全站级能力直接拒绝，避免「假过滤」。

## 监控

`GET /api/metrics` 返回四组指标：请求总量/错误/分接口耗时、问答总量/按路由/延迟、各节点阶段耗时、LLM 调用次数/错误/token。内存环形缓冲，重启清零；字段稳定，后续可平移到 Prometheus exporter。

## 目录

```
agent/        LangGraph 状态机、路由、SQLGuard、语义取数、LLM 接入
semantic/     指标字典（42 个）与渲染器
transform/    分层加工、质量门禁、血缘
datagen/      仿真数据生成器（业务规律 + 断言）
ingest/       真实数据导入器（ODS 契约 13 表）
anomaly/      异常检测、维度归因、CLI
forecast/     趋势预测（趋势 × 星期因子 + 回测）
predict/      爆款预测（特征/标签/交叉验证/冷启动）
dashboards/   主题看板与告警区块
report/       运营报告（HTML/Markdown/JSON + SVG）
api/          FastAPI 工作台、鉴权、监控指标
eval/         Golden Set 与注入式异常评估
web/          新版 React SPA（Vite + shadcn/ui + Magic UI + Recharts）
tests/        263 条单元/集成测试
scripts/      dev.ps1、指标校验、快照
```

## 关键设计取舍

| 决策 | 为什么 | 代价 |
|---|---|---|
| DuckDB + Parquet 而非 ClickHouse/Spark | Windows 单机可复现，一条命令跑通全链路 | 无分布式与流式能力 |
| 路由用规则而非让 LLM 自由决定 | 路径可枚举、可断言、可回放 | 问法超出词表会归到拒答 |
| 比率指标从分子分母重聚合 | 直接平均会算错完播率/付费率 | 依赖指标模板可拆分子分母 |
| 预测用趋势 × 星期因子 | 可解释、毫秒级、可回测 | 不含外生事件（投放/上新） |
| 异常用规则 + MAD 双通道 | 规则抓突降、MAD 抓模式偏离 | 强周期指标需按周基线 |
| 报告图表服务端 SVG | 不依赖浏览器/Node，导出即所见 | 图表样式比前端渲染简单 |
| 行级隔离用白名单而非视图 | 真实改 SQL，测得到 | 只支持渠道维度 |

## 已知限制

- 数据是仿真的；真实数据只能通过 `ingest` 契约导入，没有爬虫。
- 前端为 React SPA（`/app`），旧版原生页面保留在 `/legacy`；未做登录页，令牌通过请求头或 `?token=` 传入。
- 指标预测只覆盖 6 个大盘指标白名单；剧集级与 ROI 类不做外推。
- 当前未接 Airflow 实际调度（有 Docker Compose 与 DAG 骨架），本地用脚本串行。
- Golden Set 200 条已覆盖 42 个指标与全部路由；90 日 LTV 类指标需要更长数据窗口，当前自动跳过。

## 开发

```powershell
pwsh scripts/dev.ps1 lint       # ruff check + format check
pwsh scripts/dev.ps1 test       # pytest
pwsh scripts/dev.ps1 coverage   # 覆盖率，门槛 70%
pwsh scripts/dev.ps1 ci         # 字典 + lint + 覆盖率
```

CI 见 `.github/workflows/ci.yml`：Ubuntu / Windows 双平台跑字典校验、lint、格式、测试与覆盖率门槛。
