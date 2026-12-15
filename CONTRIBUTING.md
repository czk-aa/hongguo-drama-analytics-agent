# 贡献指南

感谢你愿意花时间改进这个项目。下面是最短路径：把项目跑起来、改对地方、提一个能被快速评审的 PR。

## 环境要求

| 依赖 | 版本 | 说明 |
|---|---|---|
| Python | 3.11+（CI 用 3.13） | 后端、数据处理、测试 |
| Node.js | 20+ | 仅修改 `web/` 前端时需要 |
| PowerShell | 5.1 或 7+ | Windows 脚本入口；Linux/macOS 可用 `make` |

## 本地启动

```powershell
git clone https://github.com/czk-dot/hongguo-drama-analytics-agent.git
cd hongguo-drama-analytics-agent
pwsh scripts/dev.ps1 bootstrap      # 检查依赖 -> 准备数据 -> 自检 -> 启动
```

没有 PowerShell 7 时用 `powershell -File scripts/dev.ps1 bootstrap`；想手动分步执行见 [README 快速开始](README.md#快速开始)。

首次没有演示快照时会现场生成数据（约 1–3 分钟）；也可以从 [Releases](https://github.com/czk-dot/hongguo-drama-analytics-agent/releases) 下载 `demo_lake.zip` 放进 `artifacts/`，`bootstrap` 会自动走恢复路径。

## 常用命令

```powershell
pwsh scripts/dev.ps1 test        # pytest
pwsh scripts/dev.ps1 lint        # ruff check + format check
pwsh scripts/dev.ps1 coverage    # 覆盖率，门槛 70%
pwsh scripts/dev.ps1 eval        # Golden Set 评测
pwsh scripts/dev.ps1 report      # 生成运营报告
pwsh scripts/dev.ps1 ingest-rehearsal   # 真实数据接入演练
```

前端：

```powershell
cd web
npm install
npm run build      # 产物输出到 api/static/web（已入库，改完必须一起提交）
npm run typecheck
```

> `api/static/web` 是刻意入库的构建产物，保证克隆后不需要 Node 也能直接跑。修改 `web/` 后请重新构建并提交产物，否则运行期仍是旧界面。

## 代码规范

- Python：`ruff check` + `ruff format`，行宽 100；新增函数写类型标注，注释解释「为什么」而不是「做了什么」。
- 前端：TypeScript 严格模式，组件放在 `web/src/components`，数据访问统一走 `web/src/lib/api.ts`。
- 数据与密钥：不要提交 `data/`、`artifacts/`、`.env`；本地示例见 [.env.example](.env.example)。
- 提交信息遵循 [Conventional Commits](https://www.conventionalcommits.org/zh-hans/)：

```
feat(agent): 新增指标同比环比路由
fix(web): 修复看板切换时骨架屏不消失
docs: 补充接入演练说明
chore(ci): 升级 setup-python
```

常用 scope：`agent`、`api`、`web`、`ingest`、`transform`、`semantic`、`dashboards`、`report`、`eval`、`ci`、`docs`。

## 提 PR 之前

1. `pwsh scripts/dev.ps1 lint` 与 `pwsh scripts/dev.ps1 test` 必须通过。
2. 改了前端就跑 `npm run build`，并确认 `api/static/web` 的变更一起提交。
3. 改了指标口径或 SQL，补一条 Golden Set 或单元测试。
4. 在 PR 描述里写清：改了什么、为什么改、怎么验证的（命令或截图）。

CI 会在 Ubuntu 与 Windows 上跑字典校验、lint、测试与覆盖率门槛，两边都绿再请求评审。

## 分支与 PR

- 从 `master` 切功能分支：`feat/xxx`、`fix/xxx`、`docs/xxx`。
- 一个 PR 只做一件事；避免混入无关的格式化改动。
- 提交前请先 rebase 到最新 `master`，保持历史线性。

## 反馈与讨论

- Bug 与功能建议：用 [Issues](https://github.com/czk-dot/hongguo-drama-analytics-agent/issues) 里的模板。
- 使用问题、方案讨论：到 [Discussions](https://github.com/czk-dot/hongguo-drama-analytics-agent/discussions)。
- 安全问题：请按 [SECURITY.md](SECURITY.md) 私下报告，不要公开开 Issue。

## 许可证

提交贡献即表示同意以 [MIT License](LICENSE) 授权你的改动。
