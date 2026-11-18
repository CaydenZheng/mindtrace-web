# AGENTS.md — MindTrace 开发指南（agent 版）

> 给 AI 编程工具（Cursor / Claude Code / Codex 等）的项目上下文。自动读取，按此执行。
> 版本：2026-08-05

## 1. 项目一句话

**MindTrace（日迹）**：日记 + AI 反思引导工具。用户写下思考记录，AI 以「镜子」角色（不评判、不建议）通过提问帮用户看清自己。
技术栈：FastAPI + SQLAlchemy 后端（`backend/`）｜ Next.js 16 + TypeScript 前端（`src/`）｜ 数据库**仅 SQLite**（无 PG 双轨）｜ AI 走 DeepSeek（OpenAI 兼容 API，`deepseek-v4-flash` 思考模式）。

## 2. 目录地图

| 路径                                 | 职责                                                                               | 改什么进哪里                                               |
| ------------------------------------ | ---------------------------------------------------------------------------------- | ---------------------------------------------------------- |
| `backend/ai/prompts/`                | **AI 模板库**（v3 主力：v3_generate / v3_analyze；v1_echo / v2_profile_update 等） | 改 AI 行为 → 改模板（版本号 +1，见 skills/edit-prompt.md） |
| `backend/ai/prompts/registry.py`     | 模板注册中心 + `fill_template()`（Jinja2 渲染）                                    | 新增/升级模板 → 注册                                       |
| `backend/ai/harness.py`              | JSON 提取 / 质量评估 / 兜底 / 文本工具                                             | 改输出格式 → 必须同步解析评估                              |
| `backend/ai/client.py`               | `call_ai_with_retry` + `TOKENS_*` 定档 + 思考开关                                  | 调调用参数（见 skills/tune-ai-params.md）                  |
| `backend/ai/hooks.py`                | RateLimit / ContentLength（按 user+request_type 分桶）                             | 限流/内容保护                                              |
| `backend/ai/tones.py`                | 语气映射（gentle/inspiring/professional/concise）                                  | 改语气文案                                                 |
| `backend/routers/`                   | 业务入口（auth / records / think-guidance / echo / profile / ai / memory）         | 新增端点 → 注册进 `main.py`                                |
| `backend/models/` `backend/schemas/` | ORM 模型 / Pydantic 校验                                                           | 数据库变更 → 模型 + alembic 迁移                           |
| `backend/tests/`                     | pytest：harness / hooks / 路由冒烟 / bug 回归（golden tests）                      | 改 AI 行为 → 必须同步样例                                  |
| `src/lib/api-client.ts`              | 前端统一 API 客户端（JWT 注入 / 401 跳登录）                                       | 新增前端 API 调用                                          |
| `src/app/`                           | 前端页面（page / write / record/[id] / profile / search / settings / login）       | 新增页面                                                   |

## 3. 标准任务（各含标准工序，按 skills/ 逐步执行）

| 任务                                          | 工序                                                                                                       | 频率     |
| --------------------------------------------- | ---------------------------------------------------------------------------------------------------------- | -------- |
| 改提示词（风格/规则/输出格式）                | `skills/edit-prompt.md`                                                                                    | 高频     |
| 调 AI 参数（max_tokens/thinking/effort/字数） | `skills/tune-ai-params.md`                                                                                 | 高频     |
| 新增 AI 功能（模板+路由+前端全链路）          | `skills/add-ai-feature.md`                                                                                 | 低频复杂 |
| 新增/改前端页面或 API 调用                    | `skills/add-frontend-feature.md`                                                                           | 高频     |
| 排查 AI 异常（输出异常/失败/超时）            | 后端日志 `[AI]` 行 → `GET /api/ai/evaluations` → `GET /api/ai/faults`（先看 thinking/effort 定档是否合理） | 中频     |

## 4. 必跑校验（任何改动后，全绿才允许提交）

```bash
# 后端语法 + 测试（golden tests）
cd backend && python -m py_compile $(find . -name '*.py' -not -path '*__pycache__*')
cd backend && python -m pytest -q

# 前端类型（改动前端或依赖时）
npx tsc --noEmit

# AI 冒烟（改 AI 行为时）：启动后端走一遍功能，打印 AI 输出全文核对，不只是状态码
```

提交前会自动过 pre-commit 质检线（lint-staged(prettier) → tsc → py_compile → pytest），未过不许提交。

## 5. 红线（违反即返工）

1. **数据库仅 SQLite**：不引入 PostgreSQL 双轨
2. **不动废弃边界**：废弃路由（diaries/thinking/summary/settings/reminder/feedback）、废弃模型、v1/v2 旧模板——不加功能、不迁移（清理需先与维护者确认）
3. **docs/ 仅白名单入库**：非白名单文件一律禁止提交（白名单：项目说明.md / 标准开发须知.md / ai功能.md / PRD.md）
4. **AI 模板改动必须三同步**：variables 列表 + 版本号 +1 + golden tests 全绿（历史教训：v3 格式不匹配曾导致 100% 走兜底问题）
5. **AI 调用统一走 `ai/client.py` 的 `call_ai_with_retry`**：禁止绕过直接调 API
6. **小步提交**：一个逻辑一个 commit，禁止 `git add .`；commit message 用 `type: 简述`（feat/fix/docs/refactor/chore/test）
7. **密钥/数据不入库**：`.env*`、`*.db` 永不提交

## 6. 说明

本文档是仓库内的开发操作指南。如需更详细的架构说明（五功能全链路、参数定档表、数据模型等），维护者可在本地补充文档。

## 7. 变更记录

| 日期       | 变更                                                                         |
| ---------- | ---------------------------------------------------------------------------- |
| 2026-08-05 | 新增前端开发工序 skill（add-frontend-feature）与 AI 排障入口；版本号机制更新 |

<!-- BEGIN:nextjs-agent-rules -->

## This is NOT the Next.js you know

This version has breaking changes — APIs, conventions, and file structure may all differ from your training data. Read the relevant guide in `node_modules/next/dist/docs/` (resolved from this file's directory; in monorepos the `next` package may not be visible from the repo root) before writing any code. Heed deprecation notices.

This block is written and re-added by `next dev` — verify at `node_modules/next/dist/server/lib/generate-agent-files.js`. Removing it from a diff only re-creates the uncommitted change; committing it with your work keeps the tree clean.

<!-- END:nextjs-agent-rules -->
