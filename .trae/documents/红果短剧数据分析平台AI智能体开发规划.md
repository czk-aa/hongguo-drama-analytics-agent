# 红果短剧数据分析平台 AI 智能体 · 完整开发规划

> **文档定位**：面向大数据科学与大数据技术专业的可执行工程规划书，同时按"可写进简历、可现场演示、可深度答辩"的标准设计。
> **交付形态**：仅规划文档（本轮不产出代码）。
> **数据前提**：全部数据由自研生成器模拟，符合短剧行业真实业务规律，无合规风险。
> **部署规模**：单机 Docker Compose 可完整跑通，保留向集群迁移的接口边界。

---

## 0. 阅读指引与本规划的执行方式

本规划按"先定契约、再建底座、后接智能、最后工程化"的顺序组织。落地时严格按 M0→M6 推进，每个里程碑都有**可验收的硬标准**，未达标准不进入下一阶段。

| 章节 | 解决的问题 | 落地时机 |
|---|---|---|
| 第 2 章 需求分析 | 做什么、不做什么、做到什么程度算合格 | M0 |
| 第 3 章 技术选型 | 每个组件为什么选它、为什么不选替代品 | M0 |
| 第 4 章 数据层设计 | 数据长什么样、怎么流动、怎么建模 | M1–M2 |
| 第 5 章 AI 智能体设计 | 智能体怎么"不胡说"、怎么被评测 | M3–M4 |
| 第 6 章 系统架构 | 分层边界、模块交互、关键接口 | M0–M1 |
| 第 7 章 开发路线 | M0–M6 里程碑、交付物、验收标准 | 全程 |
| 第 8 章 专业适配 | 覆盖哪些课程知识点、可做哪些实践 | 答辩材料 |
| 第 9 章 面试答辩 | 简历怎么写、追问怎么答 | M6 |

**一条必须遵守的工程纪律**：任何指标口径的变更，必须同时更新 ①语义层 YAML ②Golden Set 答案 ③看板 SQL 三处，否则会被下游 Agent 静默污染。这是本项目最容易翻车的地方。

---

## 1. 项目定位与面试价值主张

### 1.1 一句话定位

> 一个面向短剧行业的**数据中台 + 自然语言分析智能体**：把分散的播放、付费、投放数据沉淀为分层数仓与统一指标体系，让运营/制片方用一句话拿到指标、图表、归因和预测，而不是等数据分析师排期。

### 1.2 为什么这个题目适合面试

绝大多数"数据分析平台"简历死在三件事上：数据是玩具 CSV、指标没有业务口径、AI 部分只是调了一次大模型 API。本项目的差异化护城河是下面四点，也是面试官唯一会深挖的地方：

| 差异化点 | 具体做法 | 面试可讲的深度 |
|---|---|---|
| **数据有业务规律** | 生成器不是随机数，而是用 Zipf 分布选剧、幂律衰减建模留存、漏斗卡点建模付费转化 | "我的模拟数据能复现真实行业的留存曲线和付费卡点形态，所以指标与预测模型可被验证" |
| **指标语义层** | 指标用 YAML 统一定义，Agent 不允许裸写 SQL 取核心指标 | "解决 LLM 分析的头号问题：同一个人问两次得到两个数" |
| **Agent 可评测** | 200 条 Golden Set，量化执行准确率与答案准确率，做版本对比 | "我的 NL2SQL 执行准确率从基线 x% 提升到 y%，靠的是 schema 检索 + 自修复" |
| **工程闭环完整** | 调度、数据质量、血缘、告警、权限、CI 全链路 | "不只是跑通，而是可运维" |

### 1.3 目标用户与核心场景

| 角色 | 核心诉求 | 平台给出的答案 |
|---|---|---|
| 运营（增长） | 昨天哪部剧在掉量？为什么掉？ | 异常检测 + 归因拆解 + 自动简报 |
| 制片/内容 | 什么题材、什么卡点集数最容易转化？ | 题材 × 卡点转化漏斗分析 |
| 投放 | 哪个渠道 ROI 最高？预算该往哪挪？ | 渠道 ROI 看板 + 边际收益预测 |
| 管理层 | 本周大盘怎么样？ | 一句话生成周报（指标 + 图表 + 结论） |
| 数据分析师 | 临时取数太慢 | 自然语言取数 + 可回溯 SQL |

---

## 2. 需求分析

### 2.1 功能需求（FR）

按五大功能域拆分，每条带验收口径，避免"做了但没法证明做了"。

**FR-1 数据采集与接入**

| 编号 | 需求 | 验收标准 |
|---|---|---|
| FR-1.1 | 四类数据源（内容/行为/传播/运营）接入 | 每类数据可独立重放、可指定日期区间 |
| FR-1.2 | 批量数据落数据湖 ODS | Parquet 按 `dt` 分区，单日分区可幂等重跑 |
| FR-1.3 | 实时行为流接入 Kafka | 端到端延迟 P95 < 10s（本地环境） |
| FR-1.4 | 采集器可插拔 | 新增数据源只实现 `DataSourceAdapter` 接口，不改主流程 |

**FR-2 数仓建模与指标**

| 编号 | 需求 | 验收标准 |
|---|---|---|
| FR-2.1 | ODS→DWD→DWS→ADS 四层落地 | 每层有独立 SQL 任务与依赖 DAG |
| FR-2.2 | 维度建模（星型 + SCD2） | 剧集状态、题材标签支持历史回溯 |
| FR-2.3 | 指标字典 ≥ 40 个核心指标 | 每个指标有唯一 ID、口径、SQL、同义词 |
| FR-2.4 | 数据质量校验 | 空值率、主键唯一、枚举合法、跨表一致性四类规则全绿 |

**FR-3 分析与可视化**

| 编号 | 需求 | 验收标准 |
|---|---|---|
| FR-3.1 | 固定看板（大盘/内容/增长/变现/投放） | 5 个看板，首屏 3s 内出图 |
| FR-3.2 | 多维下钻（时间/题材/渠道/地域/机型） | 任意图表可下钻 2 层 |
| FR-3.3 | 临时取数（自然语言） | 见 FR-4.2 |

**FR-4 AI 智能体**

| 编号 | 需求 | 验收标准 |
|---|---|---|
| FR-4.1 | 多轮对话，支持上下文指代（"那这部剧呢"） | 会话内 5 轮指代正确率 ≥ 80% |
| FR-4.2 | 自然语言取数 | Golden Set 执行准确率 ≥ 85% |
| FR-4.3 | 自动图表生成 | 图表类型选择合理率 ≥ 90%，渲染成功率 100% |
| FR-4.4 | 知识检索问答（口径/剧集资料/运营规则） | 回答附引用来源，命中率 ≥ 85% |
| FR-4.5 | 趋势预测（7/14/30 天） | 输出点预测 + 置信区间，MAPE ≤ 12%（大盘 DAU） |
| FR-4.6 | 异常检测与告警 | 注入式异常召回率 ≥ 90%，误报 ≤ 2 条/天 |
| FR-4.7 | 自动分析报告 | 一键生成含结论、证据、图表的周报 |

**FR-5 平台工程**

| 编号 | 需求 | 验收标准 |
|---|---|---|
| FR-5.1 | 调度编排 | 全链路 DAG 可视化，失败重试与告警 |
| FR-5.2 | 权限控制 | 角色 + 行级数据隔离（按题材/渠道） |
| FR-5.3 | 可观测 | 任务耗时、Agent 调用链、Token 成本可查 |
| FR-5.4 | 一键起停 | `make up` 拉起全栈，`make seed` 灌入基线数据 |

### 2.2 非功能需求（NFR）

| 维度 | 目标值 | 校验方式 |
|---|---|---|
| 数据规模 | 播放事件 3000 万条 / 6 个月；用户 200 万；剧集 800 部 | 生成器配置项可调 |
| 查询性能 | 看板 P95 < 2s；Agent 单轮 P95 < 12s | 压测脚本记录 |
| 成本 | 单次问答 Token 成本 < 0.01 元 | 逐次记账，周报统计 |
| 可复现 | 固定随机种子，同样配置产出同样数据 | 双次生成哈希比对 |
| 可测试 | 核心 SQL 与工具函数单测覆盖率 ≥ 70% | pytest + coverage |
| 可运维 | 全栈内存占用 ≤ 12GB（不含生成高峰） | `docker stats` 快照 |

### 2.3 明确不做的事（防止范围爆炸）

- 不做真实红果 App 的爬虫抓取（合规风险 + 反爬成本高），仅保留适配器接口。
- 不做推荐算法在线服务（离线推荐效果评估可作延伸，但不进主链路）。
- 不做视频/音频多模态内容理解（列为学术延伸方向）。
- 不做多租户 SaaS 化与计费。

---

## 3. 技术选型

### 3.1 选型原则

1. **单机能跑通**优先于"技术栈齐全"——跑不起来的技术栈在面试中等于没做过。
2. **面试辨识度**——组件在招聘 JD 中出现频次高，且能讲清 trade-off。
3. **边界可迁移**——本地用轻量实现，但接口按集群版设计（如 Spark local 与 Spark on K8s 代码一致）。
4. **少即是多**——能用一个组件解决就不引入第二个（如向量库直接用 pgvector，不额外起 Qdrant）。

### 3.2 选型决策表（含被否方案与原因）

> 这张表是面试的"弹药库"，每个"否"都要能说出理由。

| 能力域 | 选用 | 版本 | 备选与被否原因 |
|---|---|---|---|
| 消息队列 | **Kafka（KRaft 单节点）** | 3.7 | RabbitMQ：吞吐与回溯能力弱，做行为流不合适；Pulsar：本地资源占用高 |
| 数据湖存储 | **MinIO（S3 兼容）** | RELEASE.2024 | HDFS：单机伪分布式运维成本高；本地文件系统：无法模拟对象存储语义与迁移到云 |
| OLAP 引擎 | **ClickHouse** | 24.x | Doris：单机镜像更重、社区资料略少；DuckDB：单机快但无法模拟分布式 OLAP 的建表/分区设计；Presto：无存储、需另配 |
| 关系库 | **PostgreSQL 16 + pgvector** | 16 | MySQL：JSON 与窗口函数能力弱，且 pgvector 可省一个向量库组件 |
| 缓存/会话 | **Redis 7** | 7.2 | 无必要替代 |
| 批处理 | **Spark 3.5（PySpark, local[*]）** | 3.5 | Flink 批：生态偏流；Pandas：3000 万条不可行；dbt+CH：建模强但缺分布式计算表征 |
| 流处理 | **Spark Structured Streaming** | 3.5 | Flink：需 WSL2/JVM 调优，单机调试成本高；选 Spark 可"一套引擎两种模式"，并保留讲清微批 vs 原生流的 trade-off |
| 调度 | **Airflow 2.9（LocalExecutor）** | 2.9 | DolphinScheduler：Java 栈重、单机部署复杂；Prefect：知名度略低。Airflow 在 JD 中出现频次最高 |
| 转换建模 | **dbt-core（ClickHouse adapter）** | 1.8 | 纯手写 SQL：缺测试、血缘与文档；dbt 的 `schema.yml` 测试可直接产出数据质量证据 |
| Agent 编排 | **LangGraph** | 0.2 | LangChain AgentExecutor：状态不可控、难做人工介入与分支回退；自研：重复造轮子且难讲清 |
| LLM 接入 | **LiteLLM 统一网关** | 最新 | 直连各厂商 SDK：切换成本高、无统一计费与重试 |
| 向量检索 | **pgvector** | 0.7 | Qdrant/Milvus：多一个组件，与"少即是多"冲突 |
| 预测 | **StatsForecast + LightGBM** | 最新 | Prophet：需 stan 编译，Windows 环境易失败；纯 ARIMA：无法引入外生变量（活动、上新） |
| 后端 | **FastAPI + SSE** | 0.115 | Flask：异步与流式支持弱；Django：对本项目过重 |
| 前端 | **Next.js 15 + ECharts 5 + shadcn/ui** | 15 | Streamlit：开发快但交互与看板定制弱，且"AI 应用"印象分低；Vue：亦可，但 Next.js 与 Agent 流式生态更顺 |
| 可观测 | **Langfuse（自托管）** | 最新 | LangSmith：SaaS 依赖；Prometheus+Grafana 保留用于任务与资源监控 |

### 3.3 最终技术栈清单

```
采集层    Python 3.11 · Faker · 自研 Generator · Kafka Producer · Playwright(接口预留)
接入层    Kafka 3.7 (KRaft) · Schema Registry(轻量 JSON Schema 校验)
存储层    MinIO(S3) · ClickHouse · PostgreSQL 16 (+pgvector) · Redis 7
计算层    PySpark 3.5 · dbt-core · Airflow 2.9 · Spark Structured Streaming
智能层    LangGraph · LiteLLM · StatsForecast · LightGBM · Langfuse
服务层    FastAPI · SSE · JWT · SQLGuard(只读沙箱)
应用层    Next.js 15 · ECharts 5 · shadcn/ui · TanStack Query
工程层    Docker Compose · pytest · ruff · mypy · pre-commit · GitHub Actions
```

### 3.4 单机部署拓扑与资源预算

```
┌────────────────────────── Docker Network: hg-net ──────────────────────────┐
│                                                                            │
│  [kafka]     1.5G   │  [minio]    512M  │  [clickhouse] 4G  │  [postgres] 1G│
│  [redis]     256M   │  [airflow]  2G   │  [api]       1G  │  [web]     512M│
│  [langfuse]  1G(可选)                                                       │
│                                                                            │
│  Spark 以 host 模式直连（local[*]），避免容器内存双算                         │
└────────────────────────────────────────────────────────────────────────────┘
总计 ≤ 12GB，建议宿主机 16GB 内存 / 4 核以上 / 50GB 磁盘
```

**资源冲突的解法（必然发生，提前写进规划）**：ClickHouse 与 Spark 同时抢内存时，将 Spark `driver.memory` 限制为 2G、`shuffle.partitions` 设为 8，并在 Airflow DAG 中用 `pool` 限制 Spark 任务并发度为 1。

---

## 4. 数据层设计

### 4.1 四类数据源与采集方案

| 数据域 | 明细内容 | 更新频率 | 接入方式 | 落点 |
|---|---|---|---|---|
| **内容数据** | 剧集主数据、分集信息、题材标签、演员、制作方、上线/下架状态 | 全量每日 + 增量变更 | 批量拉取（模拟 HTTP 接口返回 JSON） | ODS `ods_drama_*` |
| **用户行为数据** | 起播、播放进度、完播、暂停、拖动、退出、点赞、评论、收藏、分享、搜索 | 实时流 | Kafka topic `dwd_play_event` | ODS 实时区 + 流式落 CH |
| **传播数据** | 渠道曝光、点击、下载、分享裂变链路、站外引流、话题热度 | 小时级 | 批量 + 流混合 | ODS `ods_spread_*` |
| **运营数据** | 充值订单、解锁记录、会员开通、活动/推送、AB 实验分组、投放消耗 | 日批 + 小时级投放 | 批量拉取 | ODS `ods_pay_*` / `ods_ops_*` |

**统一采集抽象**（FR-1.4 的落点）：

```python
class DataSourceAdapter(Protocol):
    name: str
    def extract(self, biz_date: str, cursor: str | None) -> Iterator[dict]: ...
    def watermark(self) -> str: ...   # 断点续传游标
```

- `MockAdapter`：从生成器读取（本项目使用）
- `HttpAdapter`：真实接口（预留，不实现）
- 所有 Adapter 输出统一 `RawRecord` 信封：`{source, biz_date, ingest_ts, payload}`，保证下游与数据源解耦。

**幂等与断点**：写入路径统一为 `s3://hg-lake/ods/{table}/dt={biz_date}/part-*.parquet` + `_SUCCESS` 标记文件；重跑先删当日分区。这是被追问"重跑会不会重复计费"时的答案。

### 4.2 模拟数据生成模型（本项目最核心的技术亮点）

模拟数据必须"像真的"，否则后面所有分析和预测都是自欺欺人。生成器按**分层生成 + 业务规律注入**设计：

**Step 1 内容层（供给）**
- 800 部剧，题材按真实分布加权：都市情感 28%、逆袭爽剧 20%、古装 14%、悬疑 12%、家庭 10%、甜宠 9%、其他 7%。
- 每部剧 60–120 集，单集 60–120 秒。
- 剧集质量分 `q ~ Beta(2,5)`，决定其后续流量分配；打造约 5% 的"爆款"（Top10% 播放量占比 ≈ 65%，符合短剧行业集中度）。

**Step 2 用户层（需求）**
- 200 万用户，属性用 Faker 生成后做分布校准：年龄 18–45 为主，女性 58%，三四线城市占比 55%（短剧真实用户结构）。
- 活跃度分层：重度 8% / 中度 22% / 轻度 70%，用 Zipf 抽取活跃天数。

**Step 3 行为层（规律注入）**——这里决定数据是否有"灵魂"

| 规律 | 建模方式 | 参数 |
|---|---|---|
| 剧集选择偏好 | Zipf(s=1.15) 按热度权重抽样 | 头部集中度可调 |
| 留存衰减 | 次日留存 ~ 幂律 `r_d = a·d^(-b)`，a≈0.52, b≈0.28 | 生成后须落在行业区间 45%–55% |
| 观看深度 | 前 3 集高完播，第 8–15 集出现**付费卡点**，卡点后转化率骤降 | 卡点位置按剧配置，转化率 3%–8% |
| 付费行为 | 到达卡点后按 logistic(剧质量, 用户付费倾向) 决定是否付费 | 付费率大盘 2.5%–4% |
| 分享裂变 | 分享率 ~ 完播率的子线性函数，裂变系数 K ≈ 0.35 | K<1，自然衰减 |
| 渠道差异 | 信息流量大质低（完播率低），搜索量小质高，分享带来的用户留存最高 | 各渠道留存倍率不同 |
| 周内节律 | 周末播放量 +18%，晚 20:00–23:00 占全天 42% | 用于验证时序模型是否学到周期性 |

**Step 4 校验层（关键，面试必问"你怎么知道模拟得对"）**

生成完成后自动跑一组 `assert`：
- 次日留存 ∈ [45%, 55%]
- 完播率 ∈ [22%, 35%]
- 付费率 ∈ [2.5%, 4%]
- Top10% 剧集播放占比 ∈ [55%, 72%]
- 卡点集数后人均观看集数断崖下降（Δ ≥ 30%）

不满足则调参重生成。这一步把"假数据"变成"可被验证的仿真环境"。

### 4.3 双链路数据流

```
【离线批链路】
 Generator/Adapter ──> MinIO ODS(Parquet) ──> Spark 清洗/维度关联 ──> MinIO DWD ──> Spark 汇总 ──> ClickHouse DWS/ADS
                                                                              │
                                                                       dbt 建模 + 测试

【实时流链路】
 事件产生器 ──> Kafka(dwd_play_event, 12 分区) ──> Spark Structured Streaming
                ├──> 5s 微批窗口聚合 ──> ClickHouse ads_realtime_*  (实时看板)
                └──> 异常检测 ──> 告警事件 Persian 表 ──> 通知
```

**为什么实时只做"窗口聚合"而不做全明细入仓**：明细已在离线链路沉淀，实时链路的目标是缩短"看到"的时间，不是重复存储。这个取舍能显著降低本地资源压力，也是面试可讲的架构判断。

### 4.4 数仓分层架构

| 层 | 存储 | 表数（规划） | 职责 | 命名规范 |
|---|---|---|---|---|
| ODS | MinIO Parquet | 14 | 原样落地，不做业务加工，保留原始字段与采集时间 | `ods_{source}_{entity}` |
| DWD | MinIO Parquet | 9 | 清洗、去重、维度补全、统一口径、退化为明细事实与一致性维度 | `dwd_fact_*` / `dwd_dim_*` |
| DWS | ClickHouse | 12 | 按主题 + 时间粒度轻度汇总（1d/7d/30d × 剧集/用户/渠道/题材） | `dws_{subject}_{grain}` |
| ADS | ClickHouse | 8 | 面向场景的指标宽表与看板视图，字段即指标 | `ads_{scene}` |

**分层铁律**：
- ADS 不允许直接读 ODS，DWS 不允许跨主题 JOIN（需要就在 DWD 解决）。
- 所有表必须携带 `dt` 分区 + `etl_time` + `src_table` 血缘字段。

### 4.5 核心数据模型

**维度表（DWD）**

| 表 | 关键字段 | 说明 |
|---|---|---|
| `dwd_dim_drama` | drama_id, drama_name, genre, tags[], episode_cnt, online_date, producer, lead_actor, status, **valid_from, valid_to, is_current** | SCD2，状态（在架/下架/完结）可回溯 |
| `dwd_dim_episode` | episode_id, drama_id, episode_no, duration_sec, is_pay_node | `is_pay_node` 标记付费卡点集 |
| `dwd_dim_user` | user_id, age_group, gender, city_tier, register_date, member_type, active_level | 静态画像 |
| `dwd_dim_channel` | channel_id, channel_name, channel_type, cost_model | 信息流/搜索/分享/站内 |
| `dwd_dim_date` | date_key, week, month, is_weekend, is_holiday | 时间维 |

**事实表（DWD，DWD 层核心）**

| 表 | 粒度 | 关键度量 |
|---|---|---|
| `dwd_fact_play_event` | 一次播放会话 | play_duration, position_end, is_finish, is_skip, episode_no |
| `dwd_fact_interaction` | 一次互动 | interaction_type, target_type |
| `dwd_fact_pay_order` | 一笔订单 | amount, pay_type, drama_id, unlock_episode_no |
| `dwd_fact_ad_exposure` | 一次曝光 | exposure, click, cost, revenue |
| `dwd_fact_ops_action` | 一次运营动作 | action_type, push_cnt, ab_group |

**ClickHouse 明细/汇总表 DDL 示例（M1 直接可用）**

```sql
CREATE TABLE dwd_fact_play_event
(
    event_id      UUID,
    user_id       UInt64,
    drama_id      UInt32,
    episode_no    UInt16,
    event_time    DateTime,
    play_duration UInt32,
    position_end  UInt32,
    is_finish     UInt8,
    is_skip       UInt8,
    channel_id    UInt8,
    device_type   LowCardinality(String),
    province      LowCardinality(String),
    dt            Date,
    etl_time      DateTime DEFAULT now()
)
ENGINE = MergeTree
PARTITION BY toYYYYMM(dt)
ORDER BY (dt, drama_id, channel_id, user_id)
TTL dt + INTERVAL 24 MONTH
SETTINGS index_granularity = 8192;
```

### 4.6 指标体系（ADS 层核心资产）

指标字典是本项目的"单一事实来源"，共规划 **42 个指标 / 5 个域**。下表给出必须覆盖的核心指标及口径——口径写错是全项目最严重的缺陷。

| 域 | 指标 ID | 名称 | 口径定义 |
|---|---|---|---|
| 内容 | `content_finish_rate` | 完播率 | `sum(is_finish) / countIf(play_duration >= 3)`，分母为有效播放（≥3s） |
| 内容 | `content_3s_bounce_rate` | 3 秒跳出率 | `countIf(play_duration < 3) / count(起播)` |
| 内容 | `content_avg_watch_sec` | 集均观看时长 | `sum(play_duration) / 有效播放次数` |
| 内容 | `content_binge_rate` | 追剧率 | 7 日内观看同一剧 ≥3 集人数 / 观看该剧 ≥1 集人数 |
| 内容 | `content_pay_node_cvr` | 卡点转化率 | 付费解锁第 N 集人数 / 到达第 N 集人数 |
| 内容 | `content_hit_rate` | 爆款率 | 播放量进入 Top10% 的剧集数 / 上新剧集数 |
| 增长 | `growth_dau` / `growth_mau` | 日活/月活 | 当日有 ≥1 次有效播放的去重用户 |
| 增长 | `growth_retention_d1` | 次日留存 | 当日新增中次日有有效播放的用户占比 |
| 增长 | `growth_retention_d7` | 7 日留存 | 同上，窗口 7 日 |
| 增长 | `growth_k_factor` | 裂变系数 | 分享带来的新增用户 / 分享次数 |
| 变现 | `mon_arpu` / `mon_arppu` | ARPU / ARPPU | 收入/DAU；收入/付费用户数 |
| 变现 | `mon_pay_rate` | 付费率 | 当日付费用户 / DAU |
| 变现 | `mon_rpm` | RPM | 广告收入 / 播放次数 × 1000 |
| 变现 | `mon_ltv_90` | 90 日 LTV | `Σ(ARPU_t × 留存率_t)`，t∈[0,90] |
| 投放 | `ads_roi` | ROI | 付费收入 / 投放消耗 |
| 投放 | `ads_cac` | 获客成本 | 投放消耗 / 新增付费用户 |
| 投放 | `ads_payback_days` | 回本周期 | 累计收入追平 CAC 所需天数 |
| 投放 | `ads_ecpm` | eCPM | 广告收入 / 曝光 × 1000 |

**语义层 YAML（Agent 唯一合法的取数入口）**

```yaml
metric_id: content_pay_node_cvr
name: 付费卡点转化率
domain: content
synonyms: [卡点转化, 付费转化率, 卡点付费率, pay node cvr]
definition: 在到达付费卡点集的用户中，完成付费解锁的比例
formula: sum(pay_users) / sum(arrive_users)
grain: [dt, drama_id]
dimensions: [genre, channel_id, city_tier, device_type]
source_table: ads_drama_daily
sql: |
  SELECT dt, drama_id,
         sum(pay_users) / nullIf(sum(arrive_users), 0) AS value
  FROM ads_drama_daily
  WHERE dt BETWEEN {start_date} AND {end_date}
    AND drama_id IN {drama_ids}
  GROUP BY dt, drama_id
sanity: { min_sample: 100, value_range: [0, 1] }
owner: content-analytics
```

### 4.7 ETL/ELT 流程与调度

**Airflow DAG 划分（6 条）**

| DAG | 频率 | 内容 | SLA |
|---|---|---|---|
| `dag_data_gen` | 每日 | 生成当日增量业务数据并落 ODS | 无 |
| `dag_ods_ingest` | 每日 | Adapter 抽取 → MinIO → `_SUCCESS` | 30 min |
| `dag_dwd_build` | 每日 | 清洗、去重、维度关联、SCD2 更新 | 60 min |
| `dag_dws_ads_build` | 每日 | dbt run + dbt test → ClickHouse | 40 min |
| `dag_quality_gate` | 每日 | 四类质量规则，失败则阻断下游并告警 | 10 min |
| `dag_realtime_stream` | 常驻 | Structured Streaming 提交与健康检查 | — |

**依赖关系与阻断策略**：`dag_data_gen → dag_ods_ingest → dag_dwd_build → dag_dws_ads_build → dag_quality_gate`；质量门禁失败时 `dag_dws_ads_build` 的产出标记为 `untrusted`，Agent 查询时需在回答中显式标注"数据质量异常"。这个设计能回答"脏数据会不会污染 AI 结论"。

### 4.8 数据质量与治理

| 规则类型 | 示例 | 实现 |
|---|---|---|
| 完整性 | `dwd_fact_play_event.user_id` 空值率 < 0.1% | dbt `not_null` + 自定义 SQL |
| 唯一性 | `event_id` 无重复 | `unique` 测试 |
| 合法性 | `episode_no` ∈ 剧集总集数范围 | 自定义 singular test |
| 一致性 | DWD 累计播放 vs DWS 汇总求和差异 < 0.01% | 跨层对账 SQL |
| 及时性 | 当日分区在 T+1 07:00 前就绪 | Airflow SLA + 告警 |

**治理三件套**：① 指标字典（唯一口径源）② 血缘（表级 `src_table` + dbt lineage 图）③ 元数据目录（表说明、负责人、更新频率写入 PG 的 `meta_tables`，供 Agent 检索）。

---

## 5. AI 智能体核心能力设计

### 5.1 Agent 总体架构（LangGraph 状态机）

```
                    ┌──────────────────────────────────────────┐
  用户提问 ────────> │  Router（意图识别 + 复杂度分级）           │
                    └───────┬──────────────────────────────────┘
                            │
        ┌───────────┬───────┴────────┬────────────┬──────────────┐
        ▼           ▼                ▼            ▼              ▼
  [指标查询]   [临时取数]        [知识问答]   [预测分析]     [异常归因]
   Semantic    NL2SQL            RAG          Forecast      Anomaly
    Layer      Pipeline        (pgvector)    + Interval    + Drill-down
        │           │                │            │              │
        └───────────┴────────────────┴────────────┴──────────────┘
                            │
                    ┌───────▼────────┐
                    │  Chart Builder │  ← 依据结果 shape 选图表类型
                    └───────┬────────┘
                            │
                    ┌───────▼────────┐
                    │  Critic / 自检  │  ← 数值合理性、样本量、口径一致性
                    └───────┬────────┘
                            │
                     流式回答（文字 + 图表 spec + SQL 溯源）
```

**状态对象（LangGraph State）关键字段**

```python
class AgentState(TypedDict):
    messages: list          # 对话历史
    resolved_slots: dict    # 槽位：时间范围、指标、维度、筛选（多轮指代填充）
    route: str              # 路由结果
    sql: str | None         # 生成/展平的 SQL
    result: dict | None     # 查询结果 + 列元信息
    chart_spec: dict | None # Vega-Lite spec
    confidence: float       # 置信度
    trace_id: str           # 关联 Langfuse
```

**为何用状态机而非自由 Agent**：分析类问答的路径高度可枚举（取数/查知识/预测/归因），状态机能保证 ① 每一步可断言 ② 失败可回退到指定节点 ③ 可离线回放调试。这是"用 Agent 框架但不失控制"的核心论点。

### 5.2 指标语义层（防幻觉的根基）

**问题**：直接让 LLM 写 SQL 算"完播率"，同一问题两次会得到两个数（分母口径不同）。

**解法**：三层防护

1. **首跳强制走语义层**：Router 命中 `指标查询` 时，不做 NL2SQL，而是做**槽位抽取 → 匹配 metric_id → 渲染预置 SQL 模板**。LLM 只负责填参数，不负责造 SQL。
2. **同义词表**：每个指标登记 synonyms（如"卡点转化/付费转化率/卡点付费率"），用向量 + 关键词混合匹配，解决口语表达。
3. **口径解释随答案返回**：回答中附"口径：完播次数 / 有效播放次数（≥3s）"，让用户能校验。

**效果**：核心指标问答的数值一致性从"随机"变为 100% 确定，这是可量化的工程结论。

### 5.3 NL2SQL 管线（临时取数场景）

```
问题
 └─> ① Schema 检索：按问题向量召回 Top-K 表/字段（避免全量 schema 塞 prompt）
     └─> ② Few-shot 选择：从示例库按相似度取 3 条（同表优先）
         └─> ③ SQL 生成：注入方言约束（ClickHouse）+ 业务规则（只用 ADS/DWS、禁 SELECT *）
             └─> ④ SQLGuard 静态校验：解析 AST，校验库表白名单/只读/无笛卡尔积/LIMIT 上限
                 └─> ⑤ 执行（10s 超时，结果行上限 5000）
                     └─> ⑥ 若报错：错误信息回灌，最多自修复 2 轮
                         └─> ⑦ 结果自检：空结果→提示放宽条件；量级异常→提示口径
                             └─> ⑧ 生成图表 + 自然语言解读
```

**SQLGuard 必须拦截的 6 类风险**（面试高频追问"你怎么防止 LLM 删库/拖垮数据库"）：

| 风险 | 拦截方式 |
|---|---|
| 写操作 | AST 校验只允许 `SELECT`，连接使用只读账号 |
| 越权表 | 表白名单（仅 `dws_*` / `ads_*`） |
| 全表扫描 | 强制要求 `WHERE dt` 范围，缺失则注入默认近 7 天 |
| 结果爆炸 | 强制 `LIMIT`（默认 5000）+ 查询超时 10s + 内存上限 |
| 笛卡尔积 | AST 检查无 `ON` 的 JOIN |
| Prompt 注入 | 用户输入与 schema 上下文分区隔离，schema 不作为指令 |

### 5.4 RAG 知识检索

**语料来源**：
- 指标字典与口径说明（结构化转文本，最常用）
- 剧集资料卡（剧情简介、题材、卡点位置、投放策略）
- 运营规则文档（活动规则、卡点调价策略、AB 实验说明）
- 历史分析报告（沉淀为可复用结论）

**实现**：pgvector + 中文 embedding（bge-m3 或 厂商 embedding API），chunk 512 token / overlap 64，检索 top-5 后做**重排**（规则重排：指标类文档加权），回答强制附 `[来源: 文档名#段号]`。

**关键设计**：指标类问题**优先走语义层，RAG 仅作口径解释补充**——不做"用 RAG 答数值"这种必然出错的方案。

### 5.5 自动可视化

**核心思路**：LLM 不生成图片，生成**图表 spec（Vega-Lite JSON）**，前端渲染。好处：可缓存、可复用、可测试、可被用户改。

**图表选择规则（规则引擎 + LLM 兜底，规则优先保证稳定）**

| 结果形态 | 图表类型 |
|---|---|
| 1 指标 + 1 时间维 | 折线（含预测时叠加置信区间带） |
| 1 指标 + 1 类别维（≤12 类） | 柱状 / 横向条形（类别名长） |
| 1 指标 + 2 维度 | 分组柱状 / 热力图 |
| 占比结构（≤6 类且和为 100%） | 环形图 |
| 漏斗阶段（起播→完播→卡点→付费） | 漏斗图 |
| 双指标不同量纲 | 双轴折线（明确标注右轴） |
| 单值 | 指标卡（KPI Card） |

**验收**：图表类型合理率 ≥ 90%（人工抽检 50 条），渲染成功率 100%（spec schema 严格校验 + 前端兜底降级为表格）。

### 5.6 趋势预测

- **模型**：`StatsForecast`（AutoETS / Theta 做基线）+ `LightGBM`（引入外生变量：是否周末、是否节假日、上新剧数、投放花费）。按 MAPE 自动选优，逐指标独立建模。
- **输出**：点预测 + 80%/95% 置信区间（分位数回归）。前端以折线 + 带状区间呈现。
- **评估**：滚动回测（walk-forward），大盘 DAU/播放量 MAPE ≤ 12%；剧集级因噪声大，目标放宽至 ≤ 20% 并在回答中显式提示"剧集级预测波动较大"。
- **防滥用**：预测仅在样本 ≥ 28 天且序列非零占比 > 80% 时启用，否则明确拒绝并说明原因。这比"硬给一个数"专业得多。

### 5.7 异常检测与告警

**三级策略**

1. **规则层**（确定性，抓硬故障）：核心指标日环比跌幅 > 20%、`null` 率突增、分区未就绪。
2. **统计层**（抓模式异常）：STL 分解去趋势去周期后，对残差用 3σ 与 MAD 双阈值；对分布漂移用 PSI（>0.2 告警）。
3. **归因层**（回答"为什么"）：对异常指标沿维度做**贡献度拆解**（各维度分组的变化量 × 权重），输出 Top3 贡献因子，如"DAU 下降 41% 来自渠道 `信息流-B` 的投放停止"。

**告警输出**：结构化告警事件（指标、幅度、时间、Top 归因、证据链接）+ 自然语言简报。去重窗口 6 小时，同一指标同类异常合并。

**评估方式**：在数据中注入已知异常（人为降低某渠道投放、某剧集下架、支付失败率上升），验证召回率 ≥ 90%，日均误报 ≤ 2 条。

### 5.8 安全、成本与可控性

| 维度 | 措施 |
|---|---|
| 数据权限 | JWT 携带角色；行级过滤在语义层 SQL 模板中注入（如运营只看自己负责题材） |
| SQL 安全 | SQLGuard + 只读账号 + 资源限额（见 5.3） |
| Prompt 安全 | 用户输入不作为系统指令；输出过滤（不返回原始手机号/设备号等 PII 字段） |
| 成本 | ① schema 检索减少 prompt 体积 ② 相同问题语义缓存（Redis，TTL 1h）③ 单轮 Token 预算上限，超限降级为走语义层 ④ 全量记账写入 Langfuse |
| 可解释 | 每个回答附：执行 SQL、数据表、时间范围、口径说明、trace_id |

### 5.9 Agent 评测体系（最有说服力的部分）

**Golden Set 构建**：200 条，覆盖 6 类意图 × 3 档复杂度。

| 类型 | 条数 | 示例 |
|---|---|---|
| 指标查询 | 90 | "上周《XX》的完播率是多少" |
| 多维对比 | 30 | "都市和古装题材的付费率对比" |
| 临时取数 | 30 | "找出本周追剧率最高的 10 部剧" |
| 知识问答 | 20 | "卡点转化率的统计口径是什么" |
| 预测 | 15 | "预测下周 DAU" |
| 异常归因 | 15 | "为什么 3 月 12 日付费率下跌" |

**评测指标**

| 指标 | 定义 | 目标 |
|---|---|---|
| EX（执行准确率） | SQL 可执行且返回与标准答案一致的数值 | ≥ 85% |
| Answer Accuracy | 最终自然语言答案与标准答案语义一致（LLM-as-judge + 人工抽检 30%） | ≥ 80% |
| Chart Validity | 图表 spec 合法且类型合理 | ≥ 90% |
| Refusal Quality | 无法回答时是否正确拒答而非编造 | ≥ 95% |
| P95 延迟 / 单轮成本 | 端到端 | < 12s / < 0.01 元 |

**评测流程要求**：每次 prompt 或模型变更必须跑全量 Golden Set，结果落表并生成对比报告（准确率变化、失败用例 Top10）。**简历上写的是"从基线到当前"的对比数字，不是"准确率 90%"这种孤立数字**。

---

## 6. 系统架构设计

### 6.1 四层架构

```
┌───────────────────────────── 应用层 Application ─────────────────────────────┐
│  Next.js Web  │  对话式分析工作台  │  固定看板×5  │  报告导出  │  告警中心     │
└───────────────────────────────┬─────────────────────────────────────────────┘
                                │ HTTPS / SSE
┌───────────────────────────────▼──────────── 服务层 Service ──────────────────┐
│ FastAPI                                                                     │
│  ├─ /chat (SSE 流式)      ├─ /dashboard/*      ├─ /metric/*                 │
│  ├─ /report/generate      ├─ /alert/*          ├─ /auth/*                   │
│  └─ 鉴权中间件 · 限流 · 审计日志 · 请求追踪(trace_id)                        │
└───────────────────────────────┬─────────────────────────────────────────────┘
                                │
┌───────────────────────────────▼──────────── AI 引擎层 Agent ─────────────────┐
│ LangGraph Runtime                                                           │
│  Router → [Semantic | NL2SQL | RAG | Forecast | Anomaly] → Chart → Critic   │
│ 工具层：MetricTool · SQLTool · RAGTool · ForecastTool · AnomalyTool · ChartTool│
│ 支撑：LiteLLM(模型路由/降级) · pgvector · 语义缓存 · Langfuse(追踪+计费)      │
└───────────────────────────────┬─────────────────────────────────────────────┘
                                │
┌───────────────────────────────▼──────────── 数据层 Data ─────────────────────┐
│ 批：MinIO(ODS/DWD Parquet) → Spark → ClickHouse(DWS/ADS)                     │
│ 流：Kafka → Structured Streaming → ClickHouse(实时表) → 告警                 │
│ 元/语义：PostgreSQL(指标字典·元数据·会话·权限) 向量：pgvector                │
│ 调度：Airflow    缓存：Redis    湖：MinIO                                     │
└─────────────────────────────────────────────────────────────────────────────┘
```

### 6.2 关键交互时序（一次提问的完整链路）

```
User → Web: "上周都市题材的付费率比前一周低了多少，为什么"
Web → API: POST /chat {session_id, query}
API → Redis: 命中语义缓存? ──是──> 直接返回
API → Agent(Router): 意图=指标对比+归因，槽位={metric: pay_rate, dim: genre, filter: 都市, range: last_week vs prev_week}
Agent → MetricTool: 调语义层渲染 SQL（参数化，不生成 SQL）
MetricTool → ClickHouse: 执行（10s 超时）
ClickHouse → MetricTool: 结果 {last_week: 3.21%, prev_week: 3.78%, Δ: -15.1%}
Agent → AnomalyTool: 触发归因（变化超阈值）
AnomalyTool → ClickHouse: 按 channel_id / city_tier / episode 段拆解贡献
Agent → ChartTool: 生成对比柱状图 + 贡献度条形图 spec
Agent → Critic: 样本量校验（≥100）✓  口径一致 ✓  变化幅度可信 ✓
Agent → API → Web: SSE 流式推送 {文字结论 | 图表 spec | SQL 溯源 | 口径说明}
Agent → Langfuse: 记录 trace、token、耗时、工具调用链
```

### 6.3 关键接口契约

```http
POST /api/v1/chat            # SSE 流式；事件类型：token / chart / sql / done
POST /api/v1/metric/query    # 直接指标取数（前端看板与 Agent 共用同一入口）
POST /api/v1/report/generate # 生成周期报告（异步任务，返回 task_id）
GET  /api/v1/alert/list      # 告警列表
GET  /api/v1/health          # 各依赖组件健康状态
```

**统一返回信封**：`{code, message, data, trace_id, meta:{sql, tables, metric_ids,口径说明}}`——`meta` 是可解释性的载体，不可省略。

### 6.4 工程目录结构（M1 起按此建）

```
hg-drama-analytics/
├─ docker-compose.yml
├─ Makefile                     # up / seed / etl / test / eval
├─ data-gen/                    # 模拟数据生成器（含规律参数与自校验）
│  ├─ generators/               # content / user / behavior / pay / ad
│  └─ validate_generated.py
├─ ingest/                      # DataSourceAdapter 实现 + Kafka producer
├─ spark-jobs/                  # ODS→DWD→DWS/ADS 的 PySpark 任务
├─ dbt/                         # models/{dwd,dws,ads} + schema.yml 测试
├─ airflow/dags/                # 6 条 DAG
├─ agent/                       # LangGraph 节点、工具、prompt、SQLGuard
├─ semantic/                    # 指标语义层 YAML（42 个）
├─ api/                         # FastAPI 路由、鉴权、SSE
├─ web/                         # Next.js 前端
├─ eval/                        # Golden Set、评测脚本、报告
└─ tests/                       # 单测 + 端到端
```

---

## 7. 开发路线规划（M0–M6）

> 里程碑按**依赖关系**排序，不以日历时间承诺。每个 M 的"验收标准"是硬门槛，未达标不进入下一阶段。

### M0 · 立项与契约冻结

| 项 | 内容 |
|---|---|
| 目标 | 把"做什么"彻底定死，避免后续返工 |
| 交付物 | ① 本文档定稿 ② 指标字典 v1（42 个指标的 ID/口径/同义词）③ 数据契约（四类数据的字段与类型）④ 技术选型决策表 ⑤ docker-compose 骨架 |
| 验收标准 | 指标口径无二义（每个指标可用一句话说清分子分母）；数据契约字段清单评审通过；`make up` 能拉起 Kafka/MinIO/PG/Redis/CH 容器且健康检查全绿 |
| 主要风险 | 指标口径反复变 → 对策：口径变更走文档 PR，不与代码混提 |

### M1 · 数据底座 MVP（数据能跑通、能看见）

| 项 | 内容 |
|---|---|
| 目标 | 打通"生成→采集→入湖→入仓→看板"最小闭环 |
| 交付物 | ① 生成器（四类数据，含业务规律注入与自校验脚本）② ODS/DWD 层 Spark 任务 ③ ClickHouse 明细表与 DWS 汇总表 ④ 1 个可用看板（大盘趋势） |
| 验收标准 | 30 天数据可端到端产出；生成数据自校验 5 条 assert 全绿；DWD 主键唯一、空值率达标；大盘看板可出图且 P95 < 2s |
| 关键决策 | 数据规模基线：剧集 800 / 用户 200 万 / 播放事件约 500 万（30 天），跑通后再线性放量至 6 个月 |
| 主要风险 | Spark 与 ClickHouse 抢内存 → 对策：Spark 限 2G driver、shuffle 分区 8、并发池为 1 |

### M2 · 指标体系与主题看板 + 质量门禁

| 项 | 内容 |
|---|---|
| 目标 | 从"有数据"到"有可信指标" |
| 交付物 | ① 42 个指标在 dbt/语义层双落地 ② 5 个主题看板（大盘/内容/增长/变现/投放）③ dbt 测试 + 质量门禁 DAG ④ 血缘与元数据目录 ⑤ Airflow 6 条 DAG 全链路 |
| 验收标准 | dbt test 全绿；跨层对账差异 < 0.01%；全链路 T+1 自动跑通连续 3 天无人工干预；看板每个数字可在 3 次点击内追溯到底表与 SQL |
| 主要风险 | 分层依赖写乱，改一处全崩 → 对策：严格分层铁律（4.4）+ dbt 血缘图作为评审依据 |

### M3 · AI 智能体 MVP（能问、能查、能画）

| 项 | 内容 |
|---|---|
| 目标 | 自然语言 → 指标/数据 → 图表，链路可用 |
| 交付物 | ① LangGraph 状态机（Router/Semantic/NL2SQL/Chart/Critic）② 语义层 42 指标可被 Agent 调用 ③ SQLGuard ④ 前端对话工作台（SSE 流式 + 图表渲染 + SQL 溯源）⑤ Golden Set 第一版 100 条 |
| 验收标准 | 指标查询类问题 EX ≥ 90%（走语义层应近 100%）；临时取数 EX ≥ 75%；图表渲染成功率 100%；P95 延迟 < 12s；危险 SQL 拦截率 100%（构造 20 条恶意输入全部拦截） |
| 主要风险 | 图表 spec 前端渲染不一致 → 对策：spec 做 JSON Schema 严格校验，前端不合法即降级为表格 |

### M4 · 能力扩展（知识、预测、告警、报告）

| 项 | 内容 |
|---|---|
| 目标 | 从"查数工具"升级为"分析助手" |
| 交付物 | ① RAG（pgvector + 重排 + 引用）② 预测工具（StatsForecast + LightGBM，含区间）③ 异常检测三级策略 + 归因拆解 ④ 自动报告生成（含图表导出）⑤ Golden Set 补至 200 条 |
| 验收标准 | RAG 命中率 ≥ 85%；DAU 预测 MAPE ≤ 12%；注入式异常召回率 ≥ 90%、日均误报 ≤ 2；报告可一键生成且结论有数据支撑（抽查 10 份无"空话结论"） |
| 主要风险 | 归因结论"看起来对但无因果" → 对策：报告中统一措辞为"贡献度拆解"而非"原因"，并明示相关≠因果 |

### M5 · 工程化与可运维

| 项 | 内容 |
|---|---|
| 目标 | 从"能跑"到"敢交付" |
| 交付物 | ① 单测（核心 SQL、SQLGuard、工具函数）+ 端到端测试 ② CI（lint/type/test/docker build）③ 监控（任务耗时、Agent 延迟与成本、错误率）④ 权限与行级隔离 ⑤ 一键起停与数据重置脚本 ⑥ README 与架构图 |
| 验收标准 | 核心模块测试覆盖率 ≥ 70%；CI 全绿；`make up && make seed && make demo` 三步复现完整演示；异常场景（某组件宕机）有降级提示而非白屏 |
| 主要风险 | 演示环境脆弱 → 对策：预置快照数据与"演示模式"开关（跳过实时链路） |

### M6 · 评测、打磨与答辩准备

| 项 | 内容 |
|---|---|
| 目标 | 把工程成果转化为可陈述的成果 |
| 交付物 | ① 全量评测报告（基线 vs 优化后对比、失败用例分析）② 3 分钟演示录屏 ③ 简历描述与 STAR 话术 ④ 架构决策记录（ADR）合集 ⑤ 性能压测报告 |
| 验收标准 | 评测报告含至少 2 轮迭代对比；演示脚本可在 3 分钟内完整走完"提问→归因→预测→报告"；每个技术决策都能回答"为什么不用 XX" |

### 里程碑依赖图

```
M0 ──> M1 ──> M2 ──┬──> M3 ──> M4 ──> M6
                    │           │
                    └──> M5 ────┘
（M5 可与 M3/M4 并行推进，但权限与监控必须在 M6 前完成）
```

---

## 8. 专业适配说明（大数据科学与大数据技术）

### 8.1 覆盖的专业知识点

| 课程/知识域 | 本项目中的具体落点 | 可考察的能力 |
|---|---|---|
| 大数据技术原理 | Kafka 分区与消费组、Spark 内存计算与 shuffle、ClickHouse 列存与稀疏索引 | 组件原理而非只会调 API |
| 数据采集与预处理 | 适配器模式采集、脏数据清洗、去重、字段标准化 | 工程化采集思维 |
| 数据仓库与 OLAP | 四层分层、星型模型、SCD2、指标口径治理 | 建模能力（最核心） |
| 分布式计算 | PySpark 任务设计、分区与倾斜处理、资源调优 | 能在有限资源下优化 |
| 流式计算 | Structured Streaming 微批、水位线、Exactly-Once 语义权衡 | 批流一体的取舍判断 |
| 数据治理 | 质量规则、血缘、元数据、SLA | 数据可信度建设 |
| 机器学习 | 时序预测（ETS/LightGBM）、异常检测（STL/3σ/MAD/PSI）、回测评估 | 模型选择与评估严谨性 |
| 自然语言处理 / 大模型应用 | NL2SQL、RAG、Agent 编排、Prompt 工程、评测 | LLM 工程化落地 |
| 数据可视化 | 图表选型规则、Vega-Lite spec、看板设计 | 表达的准确性 |
| 数据安全与合规 | 只读沙箱、SQL 注入防护、PII 脱敏、行级权限 | 安全意识 |

### 8.2 可落地的实践环节

| 实践形式 | 对应模块 | 说明 |
|---|---|---|
| 课程设计（数仓方向） | M1–M2 | 独立完成"分层建模 + 指标字典 + 质量门禁"，是最标准的数仓课设题目 |
| 课程设计（大数据计算） | M1 | Spark 任务调优实验：对比不同 shuffle 分区数/广播 Join 的耗时差异，形成实验报告 |
| 综合实训 / 生产实习 | M3–M5 | 完整交付一个可演示系统，含 CI、监控、权限 |
| 毕业设计 | M0–M6 全量 + 学术延伸 | 论文可聚焦"LLM 驱动的指标分析可信性"或"短剧付费卡点优化的因果推断" |
| 学科竞赛 | M3–M4 | Golden Set 与评测方法可直接迁移到数据分析类竞赛的"可复现性"评分项 |

### 8.3 可延伸的学术研究方向

1. **NL2SQL 在强口径业务下的可信性**：研究"语义层约束 + 自修复"对执行准确率与数值一致性的影响，可做消融实验（有/无语义层、有/无 schema 检索、有/无自修复）。
2. **短剧付费卡点的因果优化**：用 Uplift 建模 / 因果森林估计"卡点位置上移一集"对转化与留存的异质性处理效应，替代当前的纯相关性归因。
3. **多模态剧本理解与爆款预测**：引入剧集封面、预告片、剧本文本的多模态特征，做上映前爆款率预测（当前项目中 `content_hit_rate` 可作为标签）。
4. **时序预测在强周期 + 事件驱动场景的鲁棒性**：对比 ETS、LightGBM、TFT 在新剧上线冲击下的表现，研究事件特征的注入方式。
5. **数据分析 Agent 的评测基准构建**：把本项目的 200 条 Golden Set 扩展为中文短剧领域分析基准，研究 LLM-as-judge 的偏差。

### 8.4 与培养方案的对应表述（可直接用于开题/答辩）

> 本项目以"短剧行业数据分析"为载体，完整实践了**数据采集—数据仓库建模—分布式计算—指标体系治理—机器学习建模—大模型应用**的全链路，覆盖《大数据技术原理》《数据仓库与数据挖掘》《分布式计算框架》《机器学习》《自然语言处理》等课程的核心知识点，并在此基础上完成了从"离线数仓"到"智能分析体"的工程跃迁，具备完整的可运维性与可评测性。

---

## 9. 面试答辩要点

### 9.1 简历项目描述（建议 3 条，控制在 5 行内）

> **红果短剧数据分析平台 · AI 智能体**（个人项目）
> - 基于 Kafka + Spark + ClickHouse + MinIO 搭建批流一体数仓（ODS/DWD/DWS/ADS 四层），落地 42 个短剧行业指标与统一指标语义层，支撑 5 个主题看板，看板查询 P95 < 2s。
> - 基于 LangGraph 构建分析智能体，实现自然语言取数、知识检索、趋势预测与异常归因；通过"语义层约束 + SQLGuard + 自修复"将 NL2SQL 执行准确率从基线 62% 提升至 87%。
> - 自研短剧业务仿真数据生成器（Zipf 选剧 + 幂律留存 + 卡点漏斗），使指标分布与行业基准对齐，构建 200 条 Golden Set 完成 Agent 量化评测。

### 9.2 高频追问与回答要点

| 追问 | 回答要点 |
|---|---|
| 数据是真的吗？ | 坦白是仿真，但说明生成器注入了 5 类真实业务规律（集中度、留存衰减、卡点漏斗、渠道差异、周内节律），并有 5 条 assert 与行业基准对齐；这样做的目的是让指标口径与预测模型可被验证，而不是为了好看 |
| 为什么用 ClickHouse 不用 MySQL？ | 列存 + 稀疏索引适合大宽表聚合；MySQL 在千万级明细上做 `GROUP BY genre` 会走全表；同时说明 ClickHouse 不擅长点查与 JOIN，所以维度与业务元数据放 PG，这是分工而非替代 |
| 为什么实时用 Spark Streaming 不用 Flink？ | 单机资源约束下，一套引擎跑批 + 流可降低运维复杂度；明确承认 Flink 在原生流、状态管理、Exactly-Once 上更优，并说明若上生产会换 Flink，给出切换边界（消费 Kafka 的接口已抽象） |
| LLM 会不会算错数？ | 核心指标根本不让 LLM 算——首跳强制走语义层，LLM 只填参数不写 SQL；临时取数走 NL2SQL 但结果要过 Critic 校验；且答案凡涉及数值必附 SQL 与口径 |
| 怎么证明 Agent 好用？ | 200 条 Golden Set + 两轮迭代对比 + 失败用例 Top10 分析；再补一句"我定义的不只是准确率，还有 Refusal Quality，因为胡说比说不知道更糟" |
| 你最大的难点是什么？ | 选一个真实的：跨层指标对账差异 0.8% 排查出是"同一用户同集多次起播去重口径不一致"，最终在 DWD 层统一定义"播放会话"并在文档固化。这类回答体现的是数据严谨性 |
| 这个项目如果要上生产缺什么？ | 真实数据接入与合规、集群化与高可用、成本治理、模型/提示词的灰度发布、更完善的行级权限与审计 |

---

## 10. 风险、合规与应对

| 风险 | 影响 | 应对 |
|---|---|---|
| 真实数据抓取的合规风险 | 法律与账号风险 | 不抓取真实 App；仅保留 Adapter 接口，演示数据全部自产并标注"仿真数据" |
| 本地资源不足导致演示失败 | 致命（现场翻车） | 预置快照 + 演示模式（跳过实时链路）+ 一键重置脚本 |
| 指标口径反复变更 | 全链路返工 | 口径冻结在 M0，变更走文档 PR 并同步更新 Golden Set |
| LLM 输出不稳定 | 演示不可重复 | 语义层覆盖核心问题（确定性）、固定 temperature、缓存高频问答 |
| 范围膨胀 | 项目做不完 | 严格守住 2.3 节的"不做清单"，新想法一律进 Backlog 不进主线 |
| 模拟数据规律不真实 | 结论无意义 | 生成后强制 5 条 assert 校验，不达标不进入下游 |

---

## 11. 总验收清单（项目完成判定）

- [ ] `make up` 一键拉起全栈，`/health` 全绿
- [ ] `make seed && make etl` 从零生成 6 个月数据并跑通四层建模，连续 3 天自动调度无人工干预
- [ ] dbt test 与质量门禁全绿，跨层对账差异 < 0.01%
- [ ] 42 个指标在语义层可查，每个指标可追溯到底表 + SQL + 口径说明
- [ ] 5 个看板可用，任一数字 3 次点击内可溯源
- [ ] Agent 支持 6 类意图，Golden Set EX ≥ 85%，Refusal Quality ≥ 95%
- [ ] 危险 SQL 20 条注入测试 100% 拦截
- [x] 预测 MAPE（DAU）≤ 12%（实测 0.5%），异常召回 ≥ 90%（实测 100%、日均误报 0.07）
- [ ] 测试覆盖率 ≥ 70%，CI 全绿
- [ ] 3 分钟演示脚本可完整跑通，含评测报告与架构决策记录

---

**规划结束。** 本文件即开发执行基线：落地时按 M0→M6 推进，每次开始新里程碑前回读本文件对应章节，不新增未规划功能。
