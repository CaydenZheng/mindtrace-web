# 贡献指南

感谢你对 MindTrace（日迹）感兴趣！这是一个日记 + AI 的反思引导工具——你写下思考，AI 做你的镜子。

## 快速上手

- **Docker 一键跑起来**：见 [README](README.md)「快速开始」，几分钟即可体验
- **本地开发**：见 [README](README.md)「本地开发」，需要 Node 20+ 与 Python 3.11

## 你可以怎么贡献

| 方式        | 说明                                                                               |
| ----------- | ---------------------------------------------------------------------------------- |
| 🐛 报告 Bug | 使用 [Bug 模板](.github/ISSUE_TEMPLATE/bug_report.md)，附上复现步骤与后端日志      |
| 💡 功能建议 | 使用 [功能建议模板](.github/ISSUE_TEMPLATE/feature_request.md)，说明动机与验收标准 |
| 🔧 提交代码 | 见下方流程                                                                         |

## 提交代码流程

1. **Fork 并创建分支**：`git checkout -b feat/xxx`（一个逻辑一个分支）
2. **小步提交**：一个逻辑一个 commit，message 格式 `type: 简述`（type: feat/fix/docs/refactor/chore/test）
3. **必跑校验**（全部通过再提交）：

```bash
# 后端
cd backend && python -m py_compile $(find . -name '*.py' -not -path '*__pycache__*')
cd backend && python -m pytest -q

# 前端
npx tsc --noEmit
npx vitest run
```

4. **提交 PR**：使用 [PR 模板](.github/pull_request_template.md)，说明改动内容与验证结果

> 仓库已配置 pre-commit（prettier → tsc → vitest → py_compile → pytest），本地提交时自动拦截未过校验的改动。

## AI 相关改动须知（本项目的核心风险区）

MindTrace 的 AI 行为由模板 + 解析 + 参数三层构成，改动必须三同步，否则会导致 AI 功能整体降级：

- **改模板**（`backend/ai/prompts/`）：同步 `variables` 列表 + 版本号 +1 + 更新 golden tests——标准工序见 [`skills/edit-prompt.md`](skills/edit-prompt.md)
- **改输出格式**：同步 `backend/ai/harness.py` 的解析/评估（历史教训：格式不匹配曾导致 100% 走兜底）
- **改调用参数**（max_tokens/thinking/effort）：对照 [`skills/tune-ai-params.md`](skills/tune-ai-params.md) 的定档表；五主功能默认值改 `TOKEN_LIMITS`（可被用户设置覆盖）
- **新增 AI 功能**：按 [`skills/add-ai-feature.md`](skills/add-ai-feature.md) 全链路走一遍
- 所有 AI 调用统一走 `backend/ai/client.py` 的 `call_ai_with_retry`，禁止绕过

## 行为规范

- 不向已废弃边界添加新功能（废弃路由/模型清单见 `docs/项目说明.md`）
- `docs/` 仅白名单文件入库（`项目说明.md` / `标准开发须知.md` / `ai功能.md` / `PRD.md`），其余一律不提交
- `.env*`、`*.db`、`*.pyc` 永不提交
