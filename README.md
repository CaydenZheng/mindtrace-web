# MindTrace · 日迹

> 你写下思考，AI 做你的镜子。

> ⚠️ 项目定位：**Web 应用框架**——前端 + 后端需持续运行服务，非单机/移动应用；如需桌面离线单机（Tauri 封装）或手机 APK（WebView/TWA 壳），需自行二次封装。

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-green.svg" alt="License: MIT"></a>
  <a href="https://github.com/CaydenZheng/mindtrace-web/actions"><img src="https://img.shields.io/github/actions/workflow/status/CaydenZheng/mindtrace-web/ci.yml" alt="CI"></a>
  <img src="https://img.shields.io/badge/tests-regression%20suite-brightgreen" alt="Tests: regression suite">
  <a href="CONTRIBUTING.md"><img src="https://img.shields.io/badge/PRs-welcome-brightgreen.svg" alt="PRs Welcome"></a>
</p>

MindTrace 是一款**本地优先、全开源**的 AI 随记与自我洞察工具，为**有深度思考习惯的用户**而设计。

针对主流日记产品商业化泛滥、隐私不可控的痛点，我们回归记录的本质：为深度思考提供倾泻出口，用 AI 反射你的内心。AI 在这里不是导师、不是聊伴，也不是心理医生——它是一面会提问的镜子，只帮你向更深处探索自己。

## 核心特性

- **本地存储与可选脱敏**：记录存储于本地 SQLite，使用 `backup.sh` 创建在线一致性快照；AI 调用会向服务商发送必要上下文，支持自填敏感词替换。服务商的数据留存与训练政策以其协议为准
- **极致克制，回归记录本质**：无广告、无会员、无打卡推送、无社交功能，空白编辑器只为真实思考时刻服务，让内容成为唯一视觉焦点
- **镜子式 AI 辅助洞察**：内置思考引导、洞察总结、追问、回响、用户画像五大能力，所有输出经过质量兜底机制校验，稳定可靠
- **全栈开源，高度可塑**：提供 Docker 一键部署方案，完整源码与标准化开发文档开放；内置 Skills 与 AGENT 开发体系，支持自由定制与二次开发

## 📸 界面预览

<p align="center">
  <img src="screenshots/01-home.png" alt="主页：小月历 · 记录时间线 · 可引导标记 · 那天今日" width="100%" />
</p>

<table>
  <tr>
    <td><img src="screenshots/02-write.png" alt="书写页：标题 · 日期 · 自由书写" width="100%" /></td>
    <td><img src="screenshots/03-summary.png" alt="洞察总结：我看见 · 可能没注意到的 · 与过去的联系" width="100%" /></td>
  </tr>
  <tr>
    <td><img src="screenshots/04-profile.png" alt="用户画像：特质描述 · 思维模型" width="100%" /></td>
    <td><img src="screenshots/05-setting.png" alt="设置：AI 语气 · 脱敏 · AI 参数 · 导出" width="100%" /></td>
  </tr>
</table>

## ✨ 核心功能

| 功能        | 说明                                                                                                                                                 |
| ----------- | ---------------------------------------------------------------------------------------------------------------------------------------------------- |
| 📝 记录     | 自由书写（标题可选 + 日期归属）、草稿自动保护（随编辑保存，写作及记录编辑按用户/记录隔离、7 天过期，离页补存、失败提示）、编辑、全文搜索、主页小月历 |
| 💡 思考引导 | 基于记录生成 1-3 个针对性反思问题（数量随内容丰富度），支持回答、单轮追问（不可回答）、洞察总结（三段式）                                            |
| 🔔 回响     | 正文与近义短语召回历史记录 + AI 筛选，展示可跳转核对的原记录；未经来源核验的思想家引用暂停展示                                                       |
| 🪞 用户画像 | AI 基于近期记录生成特质描述与思维模型；手动修改保留，修改正文/日期或删除记录后清除 AI 部分，支持重新生成                                             |
| ⚙️ 个性化   | AI 语气四选一（温柔/启发/专业/简洁）、自动引导开关、发送前脱敏（自填敏感词）、五功能 max_tokens 调配                                                 |

## ✍️ 更多功能速览

### 书写体验

| 功能                 | 说明                                                                   |
| -------------------- | ---------------------------------------------------------------------- |
| 日期自由选择         | 每条记录可归属任意一天（默认今天，书写页内一键修改）                   |
| Ctrl+Enter 快捷保存  | 键盘流书写，无需点击按钮                                               |
| Tab / Shift+Tab 缩进 | 支持整体缩进与回车自动继承缩进，结构化书写（列表/层级）友好            |
| 实时字数统计         | 编辑器右下角实时显示字数                                               |
| 未保存离开提醒       | 内容未保存时离开页面弹确认，防止误丢                                   |
| 未提交回答标记       | 回答框有未提交内容时显示「未提交」提示；提交一个问题后其他回答草稿不丢 |

### 浏览与回顾

| 功能              | 说明                                         |
| ----------------- | -------------------------------------------- |
| 「✨ 可引导」标记 | 未生成过思考引导的记录带徽标，提示可引导     |
| 主页小月历        | 有记录的日子带圆点标记，点击日期筛选当日记录 |
| 那天今日          | 主页回顾往年同一天的记录，看见时间的回声     |

### 记录管理

| 功能     | 说明                                                                           |
| -------- | ------------------------------------------------------------------------------ |
| 编辑记录 | 保存时校验读取版本；引导可保留或清空，受影响回响自动失效                       |
| 全文搜索 | 关键词检索历史正文，每页 20 条、支持加载更多；显示归属日期，旧请求不覆盖新查询 |

### 数据与账户

| 功能     | 说明                                                                                        |
| -------- | ------------------------------------------------------------------------------------------- |
| 数据导出 | JSON 完整归档；Markdown/TXT 包含正文、问答、洞察总结和回响正文，用户画像等完整字段请用 JSON |
| 账户管理 | 用户名/昵称修改、退出登录、注销账号（密码确认防误删）                                       |

## 🏗 技术栈

| 层级   | 技术                                                                                 |
| ------ | ------------------------------------------------------------------------------------ |
| 前端   | Next.js 16 (App Router) + TypeScript + Tailwind CSS，端口 3000                       |
| 后端   | FastAPI + SQLAlchemy + Alembic，端口 8000，Swagger `/docs`                           |
| 数据库 | SQLite（**唯一数据形态**，Docker 部署数据落 volume，备份使用 SQLite 在线一致性快照） |
| 鉴权   | JWT（HS256），PBKDF2-SHA256 密码哈希（旧 bcrypt 登录后升级）                         |
| AI     | DeepSeek `deepseek-v4-flash`（思考模式推理模型），OpenAI 兼容 API                    |
| 监控   | Sentry 错误监控（前端，生产启用）                                                    |

## 🏗 架构

```
┌──────────────────────┐        ┌──────────────────────────────┐        ┌─────────────┐
│  前端 Next.js 16      │  HTTP  │  后端 FastAPI                 │  SQL   │  数据库      │
│  src/app/*           │───────▶│  routers/ (业务+AI 入口)       │──────▶│             │
│  src/lib/api-client  │  JWT   │  ai/ (AI 管线)                │        │  SQLite     │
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
prompts/registry.py ──▶ 模板库（v3 为主力，版本号可回滚）
        │
        ▼
client.call_ai_with_retry() ──▶ DeepSeek API
   ├─ max_tokens 按功能定档（可被用户覆盖）+ thinking 开关 + reasoning_effort
   ├─ json_object=True（response_format）
   └─ 自动降级：思考模式 content 为空 → 自动关思考重试
        │
        ▼
harness.py（JSON 提取 / 质量评估 / 兜底）→ hooks.py（限流/内容长度，按请求类型分桶）
        │
        ▼
anonymize.py（出站脱敏：用户自填敏感词替换为「已脱敏」，仅内存不落库）
```

## AI 评测

MindTrace 用六条 Rubric 评估日记追问的正文依据、表达和反思深度。评委记录判断理由与证据位置，项目工作台负责校验、失败重试和计分。

在自建评测集中，基线与终版使用相同输入的 96 项判定，人机一致率从 **83.3% 提升到 99.0%（+15.6 pp）**。17 题的最终校验覆盖从 **30/34 提升到 34/34（+11.8 pp）**。

- [评测器技术报告](evaluation/technical-report/report.md) · [评测工作台与 API](evaluation/technical-report/README.md)
- [日记追问生成优化报告](evaluation/generation-report/report.md) · [原版、优化版与逐轮记录](evaluation/generation-report/README.md)

## 🚀 快速开始（Docker 部署，无需安装 node/python）

> 唯一需要提前准备的：一个 **AI API 密钥**（推荐 [DeepSeek 开放平台](https://platform.deepseek.com)，OpenAI 兼容服务均可）。

**前提**：已安装 [Docker](https://www.docker.com/products/docker-desktop/)（Windows 用户请使用 **Git Bash** 运行下面的命令）。

```bash
# 1. 克隆仓库
git clone https://github.com/CaydenZheng/mindtrace-web.git
cd mindtrace-web

# 2. 准备环境变量
cp .env.example .env
#    编辑 .env，填写唯一必填项：AI_API_KEY=<你的密钥>

# 3. 初始化（生成随机 JWT_SECRET，校验密钥已填）
./setup.sh

# 4. 一键启动（自动构建前端/后端镜像 + 自动执行数据库迁移）
docker compose up -d --build

# 5. 打开浏览器
#    http://localhost    → 注册账号即可使用
#    http://localhost/docs → 后端 API 文档（Swagger）
```

**验证环境可用**：注册账号 → 写一条记录 → 详情页点「生成思考引导」→ 正常返回 1-3 个反思问题即为可用。

**你的数据在哪**：SQLite 文件位于 Docker volume `mindtrace_data`（容器内 `/data/mindtrace.db`），重启/升级不丢数据；**运行中的数据库使用在线一致性快照备份**（见下节）。

## 🐳 备份与升级

```bash
# 备份（默认到 backups/，可交互式选择 AES-256 加密）
./backup.sh docker
# 本地库必须明确指定路径（与实际 DATABASE_URL 对应）
./backup.sh local backend/mindtrace.db

# 升级（先备份并记录旧版本 → fast-forward pull → 重建镜像 → 自动迁移 → 健康检查）
./upgrade.sh
```

**恢复**：先在独立目录检查备份的 `PRAGMA integrity_check` 和记录数量/数据来源；加密文件先用 `openssl enc -d -aes-256-cbc -pbkdf2` 解密。停止后端并确认所有数据库连接关闭，把当前库及残留 `-wal`、`-shm` 一起移到保留目录，之后再放入恢复库。不要用新主文件配旧 WAL。Docker 库位于 volume 中的 `/data/mindtrace.db`，本地库路径以 `DATABASE_URL` 为准。重启前后均检查完整性与关键数据；恢复失败时保持服务停止并使用保留的旧库回退。

升级脚本会先在 `backups/upgrade-时间-进程号/` 保存数据库快照及升级前后 Git 版本；备份失败不拉取代码、不重建容器。自动升级快照不交互加密，目录使用限制权限，仍需由部署者妥善保管。回退代码前核对数据库 schema 和密码哈希兼容性，不能只切换 Git 版本就假定可以恢复。

Docker 模式下，daemon 不可达、容器停止或备份命令失败均会退出，不会切换到本地开发库。默认反向代理只信任 Nginx 在独立网络中的固定地址，并覆盖外部传入的转发头；网段冲突时同时修改 `.env.example` 中的三个 `PROXY_*` 设置。公网部署需在入口配置 HTTPS。

可选 Sentry 只发送白名单诊断信息；请求正文、凭证、上下文和 breadcrumb 会被移除，局部变量采集、性能事件和浏览器会话回放已关闭。

## 💻 本地开发（Node.js 24 LTS + Python 3.11）

前端使用 Next.js 16.4.5、React 19；升级后执行 `npm ci`。后端使用 Python 3.11 或以上，请重新安装 requirements-dev.txt（包含 FastAPI/Starlette 安全更新和 PyJWT，旧 HS256 登录令牌兼容）。启动前运行 `python -m alembic upgrade head`，不要直接启动旧数据库。

```bash
# 1. 后端
cd backend
pip install -r requirements-dev.txt
cp .env.example .env        # 填入 AI_API_KEY 与 JWT_SECRET
alembic upgrade head        # 建表/迁移（SQLite 开发库）
uvicorn main:app --reload   # http://localhost:8000/docs

# 2. 前端（另开终端）
npm install
cp .env.local.example .env.local   # 指向本地后端
npm run dev                 # http://localhost:3000
```

**常用验证**：

```bash
cd backend && python -m pytest -q                       # 后端测试
python -m py_compile $(find backend -name '*.py' -not -path '*__pycache__*')  # 后端语法
npx tsc --noEmit && npx vitest run                      # 前端类型 + 单测
```

> 提交前会经过 pre-commit 质检线（prettier → tsc → vitest → py_compile → pytest），任一步失败会被拦截。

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
│   │   ├── client.py        # DeepSeek 调用 + max_tokens 定档（可用户覆盖）+ 自动降级
│   │   ├── prompts/         # v3 主力模板（generate / analyze）+ 回响 / 画像 / 概述模板
│   │   ├── harness.py       # JSON 提取 / 质量评估 / 兜底
│   │   ├── hooks.py         # RateLimit + ContentLength（按请求类型分桶）
│   │   ├── context.py       # 长记录概述（>2000 字先压缩，缓存 ai_summary）
│   │   ├── anonymize.py     # 出站脱敏（用户自填敏感词替换为「已脱敏」）
│   │   └── tones.py         # AI 语气映射
│   ├── tests/               # pytest：harness / hooks / 路由冒烟 / bug 回归（golden tests）
│   └── alembic/             # 数据库迁移
├── src/
│   ├── app/                 # page / write / record/[id] / profile / search / settings / login
│   ├── app/components/      # AuthGuard / ErrorBoundary / ui 组件库
│   └── lib/api-client.ts    # 统一 API 客户端（JWT 注入 / 401 跳登录）
├── Dockerfile               # 前端镜像（node:20 多阶段：build → start）
├── docker-compose.yml       # frontend + backend + nginx 一键部署（SQLite 卷持久化）
├── nginx.conf               # / → 前端 3000，/api/、/docs → 后端 8000
├── setup.sh                 # 初始化：生成 JWT_SECRET + 校验 AI_API_KEY
├── backup.sh                # SQLite 在线快照（显式来源，可选加密）
├── upgrade.sh               # 升级：pull → build → 自动迁移
└── docs/                    # 项目文档（PRD / 项目说明 / ai功能 / 开发须知）
```

## 📚 文档

| 文档                   | 内容                                                              |
| ---------------------- | ----------------------------------------------------------------- |
| `docs/项目说明.md`     | 项目全貌导航：架构 / 目录 / 数据模型 / AI 参数定档表 / 开发约定   |
| `docs/PRD.md`          | 产品需求文档（v1.1：产品定义、核心功能、非功能需求、信息架构）    |
| `docs/ai功能.md`       | AI 五功能全链路细节（输入 / 输出 / 存储 / 前端渲染 / PRD 符合度） |
| `docs/标准开发须知.md` | 开发流程规范（八荣八耻、提交规范、验证命令、红线）                |
| `AGENTS.md`            | AI 编程工具（Cursor / Claude Code / Codex 等）的项目上下文        |
| `skills/`              | 标准工序：改提示词 / 调 AI 参数 / 新增 AI 功能 / 新增前端页面     |
