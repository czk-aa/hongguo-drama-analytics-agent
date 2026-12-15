# 更新日志

本项目遵循 [语义化版本](https://semver.org/lang/zh-CN/)，变更记录格式参考 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)。

## [Unreleased]

## [1.0.0] - 2026-12-15

首个可用版本：从仿真数据到可审计问答、看板、报告与接入演练的完整闭环。

### Added

- **数据层**：30 天仿真数据生成器（30 万用户 / 800 部剧 / 396 万播放事件，注入集中度、留存衰减、付费卡点、渠道差异、周内节律五类业务规律与断言）；ODS → DWD → DWS → ADS 分层加工、质量门禁与表级血缘。
- **语义层**：42 个指标字典（口径、公式、分子分母、同义词），比率指标从分子分母重聚合。
- **智能体**：LangGraph 状态机，路由支持指标查询、临时取数、口径问答、爆款预测、异常归因、趋势预测与能力边界拒答；SQLGuard 基于 AST 只读校验；回答附 SQL 溯源与自检结论。
- **分析能力**：异常检测（规则 + 周内基线 MAD）与维度归因、趋势预测（7/14/30 天 + 80%/95% 区间 + 回测）、爆款预测（5 折交叉验证 + 冷启动说明）。
- **服务层**：FastAPI 工作台（SSE 流式阶段推送）、6 个主题看板与异常告警、HTML/Markdown/JSON 运营报告、令牌鉴权与渠道行级隔离、运行指标。
- **前端**：Vite + React 19 + TypeScript + Tailwind + shadcn/ui + Magic UI，自研 SVG 图表（折线/面积/柱状/预测区间带），亮暗主题、390px 响应式、React.lazy 拆包、骨架屏、SQL 抽屉。
- **登录**：`/app/login` 令牌登录页，HttpOnly Cookie 会话，路由守卫与 `next` 回跳，按角色收敛前端入口（只读禁用提问、渠道令牌隐藏报告与预测）。
- **真实数据接入**：13 张 ODS 表契约、模板生成、单表校验/落湖、整批导入（任一表失败整批不落湖）、接入演练脚本与入库样例。
- **工程化**：264→282 项测试、覆盖率门槛 70%、ruff、Ubuntu/Windows 双平台 CI、Docker Compose 与 Airflow DAG 骨架、`bootstrap` 一键启动、10MB 演示数据快照。

### Changed

- 前端由原生页面整体重写为 React SPA，删除旧版 `/legacy` 入口，FastAPI 统一负责 SPA 回退与短链跳转。
- 图表库由 Recharts 换为自研 SVG 组件，看板首开减少约 410KB 下载。
- 登录态改为全局 SessionProvider，守卫、页头与页面共用一次会话请求。

### Fixed

- 预测回答中「实际」与「预测」两条线在预测区间重叠、tooltip 出现重复数值的问题。
- 渠道令牌仍能看到「导出报告」与「新剧预测」入口、点了才报 403 的体验问题。
- 看板「新剧预测」在无模型时的空状态与深链回退。

### Performance

- 路由、回答组件、SQL 抽屉、登录页按需加载，首屏 JS 约 411KB（gzip 约 142KB）。
- 图表改为 ResizeObserver 自适应 + 单调三次插值，移除图表库依赖。

### Docs

- README 重写：能力矩阵、架构图、快速开始、演示脚本、评测数字、设计取舍与已知限制。
- 新增贡献指南、行为准则、安全策略、Issue/PR 模板与更新日志。

### Tests

- `282 passed`，覆盖率 75%（门槛 70%）；Golden Set 198/198、异常注入召回 60/60、DAU 回测 MAPE 0.5%、接入演练逐日对账一致。

[Unreleased]: https://github.com/czk-dot/hongguo-drama-analytics-agent/compare/v1.0.0...HEAD
[1.0.0]: https://github.com/czk-dot/hongguo-drama-analytics-agent/releases/tag/v1.0.0
