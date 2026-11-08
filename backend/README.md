# MindTrace Backend API

FastAPI + SQLAlchemy，数据库仅 SQLite。当前接口以 `/docs` 中的 OpenAPI 为准。

## 本地启动

使用 Python 3.11 或以上，CI 和 Docker 基线仍为 3.11。安装更新后的依赖；JWT 库改为 PyJWT，HS256 密钥与有效旧令牌保持兼容，无需迁移账户。无认证凭证返回 401，业务权限不足仍返回 403。

```sh
cd backend
python -m pip install -r requirements-dev.txt
cp .env.example .env
# 填入 JWT_SECRET、AI_API_KEY，确认 DATABASE_URL
python -m alembic upgrade head
python -m uvicorn main:app --reload
```

`JWT_SECRET` 无默认值，缺失时拒绝启动。`AI_API_KEY` 缺失时 AI 接口返回 503。
`DATABASE_URL` 默认 `sqlite:///./mindtrace.db`。推荐模型配置见 `.env.example`。

## 当前业务入口

| 路径                                    | 用途                              |
| --------------------------------------- | --------------------------------- |
| `/api/auth`                             | 注册、登录、账户、偏好和导出      |
| `/api/records`                          | 记录 CRUD、按日查询、按月日历计数 |
| `/api/think-guidance`                   | 引导查询、回答保存                |
| `/api/ai/generate-questions`            | 生成问题                          |
| `/api/ai/analyze-answer`                | 追问和总结                        |
| `/api/echo`                             | 回响查询与生成                    |
| `/api/profile`                          | 画像查询、编辑和刷新              |
| `/api/memory`                           | 记忆压缩及查询                    |
| `/api/ai/evaluations`、`/api/ai/faults` | 当前用户的评估和故障信息          |
| `/api/health`                           | 数据库异常返回 503                |

回答及 AI 派生结果通过版本条件更新。等待期间数据变化会返回 409，客户端应刷新后重试；不得把它当作已保存。部署新版本前必须执行迁移，新增版本列会给既有记录初始化默认值。

记录读取返回 `revision`，更新请求必须带读取时的 `revision`，过期返回 409，缺失/非法版本返回 422。客户端应保留草稿、展示最新内容并经用户核对后重试，不能自动用新版本重放旧编辑。偏好更新必须带 `expected`，内容为本次修改字段的原值（原来不存在则为 null），例如 `{"anonymize":true,"expected":{"anonymize":false}}`。不同字段在 SQLite 短事务内合并，同一字段已变化则整次返回 409，`detail.preferences` 为服务器设置。`sensitive_words` 和 `max_tokens` 各视为一个完整字段，不对列表或参数映射做隐式合并。

这两项写入协议需要前后端一起更新；旧页面应刷新后继续编辑，旧的无版本/无字段原值请求不会静默写入。本轮复用已有版本列，无新增 schema 迁移。

新密码使用 PBKDF2-HMAC-SHA256（600,000 轮、随机盐），按完整输入验证，保留 6–128 字符接口范围。已有 bcrypt 哈希验证成功后，以条件更新升级为本次输入的完整密码哈希，不覆盖并发变更的凭据。旧 bcrypt 哈希无法恢复超过 72 个 UTF-8 字节的尾部：首次升级前仍按旧语义验证，成功升级后以该次完整输入为准。升级后的账户需要支持新方案的代码验证，不能直接回滚到只支持 bcrypt 的旧代码。

AI 上下文会发送给配置的服务商，敏感词替换不保证识别所有个人信息。服务商留存与训练政策以其协议为准。Sentry 是可选第三方监控，启用后只发送经过白名单清洗的诊断信息。

## 记录校验、搜索与导出

创建和修改均拒绝纯空白正文，但保存合法正文时保留原始空格与换行。日期必须为 ASCII `YYYY-MM-DD` 且是有效日历日期；创建时省略日期或传空字符串沿用服务器当天，修改时省略表示保留，显式 null 或空字符串返回 422。修改正文显式 null 同样返回 422。历史非法日期不自动清洗；客户端修改其他字段时不应重发未修改的日期。本阶段无新增迁移。

`GET /api/records` 支持 `search`、`limit`、`offset`，响应总数在 `X-Total-Count`。关键词按正文子串匹配，`%`、`_` 作为字面字符；按归属日期、创建时间、ID 依次倒序，前后邻居使用相同顺序。日期筛选参数同样验证日历合法性。分页不提供跨请求数据库快照：并发新增或删除时 offset 可能移动，客户端去重不能保证这种情况下无漏项。

`GET /api/auth/export` 的 Markdown/TXT 包含正文、问答追问、每份引导的三段洞察总结（mirror / blind_spot / thread）及回响正文。旧总结缺字段、空值或非对象会跳过无效部分；未经核验的思想家引用不展示。JSON 保留完整归档字段，包括用户画像与历史原始字段；历史字段存在不表示已通过来源核验。导出不修改数据库。

## 验证与备份

```sh
python -m pytest -q
# 在仓库根目录执行；明确数据库来源和路径
./backup.sh local backend/mindtrace.db
./backup.sh docker
```

备份使用 SQLite 在线快照。恢复时停止后端、保留旧库及其 WAL/SHM，避免混用新主文件与旧日志。完整恢复说明见根目录 README。

## 画像保留与遗忘

手动 PUT /api/profile 写入的字段记入 memory JSON 的 manual_fields，AI 刷新及记忆压缩不会静默覆盖。显式空字符串/mental_model=null 也可作为手动内容保留。传 reset_manual_fields（trait_description / mental_model）可解除保留并清空相应字段，之后可重新生成；同次请求不能对同一字段既设置又解除保留。

修改记录正文或日期、删除记录时，在相同 SQLite 写事务内清除所有非手动画像字段，并标记 needs_refresh；标题修改不触发清除。没有可靠的逐字段来源历史，因此采用整体清除 AI 部分，避免漏掉旧来源。刷新只用现存最近 20 条记录及手动保留字段，不继续累计旧 AI 画像；等待期间修改/删除或手动纠正仍由 data_revision 拒绝过期发布。旧画像没有来源标记，按非手动内容处理；需要保留的历史人工描述须先编辑保存。手动内容不会因删记录自动遗忘，需由用户编辑或解除保留。

本轮无 schema 迁移，前后端需一起更新。新增 JSON 元数据只有新版代码遵守，回滚旧代码可能丢失手动保留/遗忘语义。

## 依赖审计

CI 安装 pip-audit 2.10.1 后执行 `python -m pip_audit -r requirements-dev.txt --progress-spinner off`，前端执行完整 `npm audit --audit-level=moderate --registry=https://registry.npmjs.org`。审计反映公告库当时结果，不等于无未知漏洞。

前端仅对存在公告的 minimatch 7–10 版本范围固定替换为 11.0.5，保留旧插件的 3.x 分支；Node 24 下已验证 lint、测试及生产构建。后续上游升级到修复版后可移除此定向 override。

## 回响与反思质量回归

当前模板为 echo 2.0、analyze_answer 3.1、profile_update 3.0，旧版本保留。回响原文由服务器核对并返回 `record_id/title/date/excerpt/verified`；`verified` 只说明摘录来自当前用户的现存记录，不代表 AI 联系已获语义验证。未经来源核验的思想家引用停止生成和展示。

在 backend 目录运行：

```sh
python evaluate_retrieval.py --baseline
python evaluate_retrieval.py --split development
python evaluate_retrieval.py --split holdout
python -m pytest -q tests/test_grounded_reflection.py
```

召回集是 40 个人工场景，开发集 26、留出集 14；适用于本地回归，不是生产分布或独立评测。另有 50 条明确推断和引文规则样例；接受仅表示未命中所列规则，不能证明转述的语义真实性。真实模型还需查看完整输出，分别核对事实依据、推断强度、建议、引用、反例及“打算/实际”的区别。

阶段 B 无新增迁移；部署时同步更新前后端。手工画像保留与记录变化后的清理规则见上文；生成问题 3.2 的完整语义评测仍属于后续任务。
