## 变更说明

<!-- 这个 PR 做了什么，为什么需要它 -->

## 关联 Issue

<!-- Closes #123 / Refs #456 -->

## 变更类型

- [ ] feat：新功能
- [ ] fix：缺陷修复
- [ ] perf：性能优化
- [ ] refactor：重构（不改变行为）
- [ ] docs：文档
- [ ] test：测试
- [ ] chore / ci / build：工程化

## 影响范围

<!-- 例如：语义层指标口径、Agent 路由、看板趋势图、鉴权、接入契约 -->

## 自测清单

- [ ] `pwsh scripts/dev.ps1 lint` 通过
- [ ] `pwsh scripts/dev.ps1 test` 通过（新逻辑已补测试）
- [ ] 改了 `web/` 已执行 `npm run build`，`api/static/web` 产物一并提交
- [ ] 改了指标口径/SQL，已补 Golden Set 或单测
- [ ] 涉及界面变更时附截图（亮色 + 暗色或 390px 更佳）

## 验证方式

<!-- 贴命令、截图或复现步骤，方便评审直接验证 -->

## 检查项

- [ ] 提交信息符合 Conventional Commits
- [ ] 没有提交 `data/`、`.env`、`artifacts/` 或任何密钥
- [ ] 没有无关的格式化改动
