# MindTrace（日迹）

> 日记 + AI 的反思引导工具。你写下思考记录，AI 以「镜子」角色——不评判、不建议——通过提问帮助你看清自己。

## ✨ 核心功能

| 功能 | 说明 |
|------|------|
| 📝 记录 | 日记书写、历史检索、全文搜索、主页小月历 |
| 💡 思考引导 | 基于记录生成 1-3 个针对性反思问题（数量随内容丰富度），支持回答、追问、洞察总结 |
| 🔔 回响 | 关键词多维匹配历史记录，AI 语义筛选，连接「过去的你」与「现在的你」 |
| 🪞 用户画像 | AI 持续构建对你特质的理解（特质描述 + 思维模型），每 10 条记录静默刷新，注入其他功能 |
| ⚙️ 个性化 | AI 语气四选一（温柔/启发/专业/简洁）、自动引导开关 |

## 🏗 技术栈

| 层级 | 技术 |
|------|------|
| 前端 | Next.js 14 (App Router) + TypeScript + Tailwind CSS，端口 3000 |
| 后端 | FastAPI + SQLAlchemy + Alembic，端口 8000，Swagger `/docs` |
| 数据库 | SQLite（开发）/ PostgreSQL 16（生产，docker-compose） |
| 鉴权 | JWT（HS256），bcrypt 密码哈希 |
| AI | DeepSeek `deepseek-v4-flash`（思考模式推理模型），OpenAI 兼容 API |
| 监控 | Sentry 错误监控（前端，生产启用） |

## 🏗 架构

```
┌──────────────────────┐        ┌──────────────────────────────┐        ┌─────────────┐
│  前端 Next.js 14      │  HTTP  │  后端 FastAPI                 │  SQL   │  数据库      │
│  src/app/*           │───────▶│  routers/ (业务+AI 入口)       │──────▶│  SQLite/    │
│  src/lib/api-client  │  JWT   │  ai/ (AI 管线)                │        │  PostgreSQL │
│  端口 3000           │        │  端口 8000 (/docs)            │        │             │
└──────────────────────┘        └──────────────┬───────────────┘        └─────────────┘
                                               │ OpenAI 兼容 API
                                               ▼
                                    ┌──────────────────────┐
                                    │ DeepSeek API          │
                                    │ deepseek-v4-flash     │
                                    │ (思考模式默认开启)      │
                                    └──────────────────────┘
```

**AI 管线**（`backend/ai/`，所有 AI 调用的必经之路）：

```
routers/ai.py / echo.py / profile.py
        │  fill_template()（Jinja2 渲染，支持 {% if %} 条件区块）
        ▼
prompts/registry.py ──▶ 模板库（v3 为主力）
        │
        ▼
client.call_ai_with_retry() ──▶ DeepSeek API
   ├─ max_tokens 按功能定档 + thinking 开关 + reasoning_effort
   ├─ json_object=True（response_format）
   └─ 自动降级：思考模式 content 为空 → 自动关思考重试
        │
        ▼
harness.py（JSON 提取 / 质量评估 / 兜底）→ hooks.py（限流/内容长度，按请求类型分桶）
```

## 🚀 快速开始

```bash
# 1. 后端
cd backend
pip install -r requirements.txt
cp .env.example .env        # 填入 AI_API_KEY
alembic upgrade head        # 建表/迁移（SQLite 开发库）
uvicorn main:app --reload   # http://localhost:8000/docs

# 2. 前端
npm install
npm run dev                 # http://localhost:3000
```

**验证环境可用**：注册账号 → 写一条记录 → 详情页点「生成思考引导」→ 后端日志出现 `[AI] → ... | json_object=True | thinking=on` 即为正常。

**常用验证**：

```bash
python -m py_compile $(find backend -name '*.py' -not -path '*__pycache__*')  # 后端语法
npx tsc --noEmit                                                            # 前端类型
```

## 📁 项目结构

```
mindtrace-web/
├── backend/
│   ├── main.py              # FastAPI 入口（CORS + 7 个路由 + /api/health）
│   ├── config.py            # .env 配置（数据库/JWT/AI/CORS）
│   ├── models/              # User / Record / ThinkGuidance / Echo / AIEvaluation / FaultSnapshot
│   ├── schemas/             # Pydantic 请求/响应校验
│   ├── routers/             # auth / records / think-guidance / echo / profile / ai / memory
│   ├── ai/                  # AI 管线（核心资产）
│   │   ├── client.py        # DeepSeek 调用 + max_tokens/thinking/effort 定档 + 自动降级
│   │   ├── prompts/         # v3 主力模板（generate / analyze）+ 回响 / 画像 / 概述模板
│   │   ├── harness.py       # JSON 提取 / 质量评估 / 兜底
│   │   ├── hooks.py         # RateLimit + ContentLength（按请求类型分桶）
│   │   ├── context.py       # 长记录概述（>2000 字先压缩，缓存 ai_summary）
│   │   └── tones.py         # AI 语气映射
│   └── alembic/             # 数据库迁移
├── src/
│   ├── app/                 # page / write / record/[id] / profile / search / settings / login
│   ├── app/components/      # AuthGuard / ErrorBoundary / ui 组件库
│   └── lib/api-client.ts    # 统一 API 客户端（JWT 注入 / 401 跳登录）
├── docker-compose.yml       # postgres + backend + nginx 一键部署
├── nginx.conf               # / → 前端 3000，/api/ → 后端 8000
└── docs/                    # 本地文档（PRD / 设计 / 阶段总结，不进 git）
```

## 🐳 生产部署

```bash
docker-compose up -d --build   # postgres(16) + backend(自动 alembic 迁移) + nginx
```

环境变量通过 `.env` 注入：`DATABASE_URL` / `JWT_SECRET` / `AI_API_KEY` / `AI_BASE_URL` / `AI_MODEL` / `CORS_ORIGINS`。

## 📚 文档

产品与设计文档（PRD、市场调研、AI 功能细节、阶段总结等）保存在 `docs/` 目录，为本地工作文档，不随仓库分发。
