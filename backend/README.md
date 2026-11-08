# MindTrace Backend API

FastAPI + SQLAlchemy，数据库仅 SQLite。当前接口以 `/docs` 中的 OpenAPI 为准。

## 本地启动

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

AI 上下文会发送给配置的服务商，敏感词替换不保证识别所有个人信息。服务商留存与训练政策以其协议为准。Sentry 是可选第三方监控，启用后只发送经过白名单清洗的诊断信息。

## 验证与备份

```sh
python -m pytest -q
# 在仓库根目录执行；明确数据库来源和路径
./backup.sh local backend/mindtrace.db
./backup.sh docker
```

备份使用 SQLite 在线快照。恢复时停止后端、保留旧库及其 WAL/SHM，避免混用新主文件与旧日志。完整恢复说明见根目录 README。
