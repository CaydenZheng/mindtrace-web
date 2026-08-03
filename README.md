# MindTrace（日迹）— AI 反思引导个人成长工具

> 通过 AI 分析你的思考记录，帮你洞察和反思自己。

## 🏗 架构

```
┌────────────────────┐     ┌────────────────────┐     ┌────────────────────┐
│   Next.js 14       │     │   FastAPI           │     │   SQLite / PG      │
│   (前端)            │────▶│   (AI管线+业务逻辑)  │────▶│   (数据库)          │
│   port 3000        │     │   port 8000         │     │                    │
└────────────────────┘     └────────────────────┘     └────────────────────┘
         │                          │
         │                          ├── Prompt Registry (v3 模板系统)
         │                          ├── Hook 管线 (Pre/Post/Error)
         │                          ├── Harness 评估 (质量评分+降级)
         │                          └── 关键词提取 + 回响匹配
         │
         ▼
┌────────────────────┐
│   DeepSeek API     │
│   (LLM 推理)       │
└────────────────────┘
```

## 核心功能

| 功能 | 说明 |
|------|------|
| 📝 **记录** | 空白自由编辑器，写下思考札记、碎碎念、反思笔记 |
| 💡 **思考引导** | AI（镜子角色）基于记录内容生成混合风格反思问题，支持回答+追问+洞察总结 |
| 🔔 **回响** | 关键词匹配历史记录 + AI 生成"过去与现在的连接"洞察，可选引用思想家观点 |
| 🪞 **用户画像** | AI 基于长期记录持续构建对用户的理解（特质描述+思维模型），可查看和编辑 |

## 项目结构

```
mindtrace-web/
├── backend/
│   ├── main.py                   # FastAPI 入口
│   ├── models/                   # Record / ThinkGuidance / Echo / User
│   ├── routers/                  # records / think_guidance / echo / profile / auth / ai
│   ├── ai/
│   │   ├── prompts/              # v3_generate / v3_analyze / v1_echo / v1_profile_update 等
│   │   ├── client.py             # DeepSeek API 客户端
│   │   ├── harness.py            # AI 输出质量评估
│   │   ├── hooks.py              # 可插拔 Hook 管线
│   │   └── fallbacks.py          # 预设兜底问题库
│   └── alembic/                  # 数据库迁移
├── src/app/
│   ├── page.tsx                  # 主页（书写入口 + 记录列表 + 那天今日）
│   ├── write/page.tsx            # 书写页
│   ├── record/[id]/page.tsx      # 记录详情（思考引导+回响）
│   ├── profile/page.tsx          # 用户画像
│   ├── search/page.tsx           # 搜索
│   └── settings/page.tsx         # 设置（AI 语气/自动引导/脱敏）
└── docs/                         # PRD / 市场调研 / 问卷
```

## 快速开始

### 后端
```bash
cd backend
pip install -r requirements.txt
cp .env.example .env          # 编辑 .env 填入 DeepSeek API Key
alembic upgrade head
uvicorn main:app --reload
# http://localhost:8000/docs
```

### 前端
```bash
npm install
npm run dev
# http://localhost:3000
# 先访问 /login 注册/登录
```

## 产品设计文档

- [市场调研](./docs/市场调研.md)
- [产品需求问卷 v1](./docs/产品需求问卷-v1.md)
- [产品需求问卷 v2](./docs/产品需求问卷-v2.md)
- [PRD v1.0](./docs/PRD.md)
- [开发 TODO v2](./TODO_v2.md)

## 技术栈

| 层级 | 技术 |
|------|------|
| 前端 | Next.js 14 + React 18 + TypeScript + Tailwind CSS |
| 后端 | FastAPI + SQLAlchemy + Alembic + JWT |
| 数据库 | SQLite (开发) / PostgreSQL (生产) |
| AI | DeepSeek API + Prompt Registry + Harness + Hook Pipeline |
