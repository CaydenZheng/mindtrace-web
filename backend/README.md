# MindTrace Backend API

FastAPI 自建后端，替换腾讯云 CloudBase BaaS。

## 快速开始

```bash
cd backend
pip install -r requirements.txt
cp .env .env.local  # 编辑你的配置
alembic upgrade head  # 创建数据库表
uvicorn main:app --reload
```

访问 http://localhost:8000/docs 查看 Swagger API 文档。

## 环境变量

| 变量 | 说明 | 默认值 |
|------|------|--------|
| `DATABASE_URL` | 数据库连接串 | `sqlite:///./mindtrace.db` |
| `JWT_SECRET` | JWT 签名密钥 | `dev-secret-change-in-production` |
| `AI_API_KEY` | DeepSeek API Key | (空) |
| `AI_BASE_URL` | AI API 地址 | `https://api.deepseek.com/v1` |
| `AI_MODEL` | AI 模型名 | `deepseek-chat` |
| `CORS_ORIGINS` | 前端跨域来源 | `http://localhost:3000` |

## API 端点

### 认证
| 方法 | 路径 | 说明 |
|------|------|------|
| POST | `/api/auth/register` | 用户注册 |
| POST | `/api/auth/login` | 用户登录 |
| GET | `/api/auth/me` | 获取当前用户信息 |

### 日记
| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/api/diaries` | 获取所有日记 |
| POST | `/api/diaries` | 创建日记 |
| GET | `/api/diaries/{id}` | 获取单条 |
| PUT | `/api/diaries/{id}` | 更新日记 |
| DELETE | `/api/diaries/{id}` | 删除日记 |

### 思考记录
| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/api/thinking` | 获取所有思考记录 |
| POST | `/api/thinking` | 创建思考记录 |
| PUT | `/api/thinking/{id}` | 更新思考记录 |

### 每日总结
| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/api/summaries?date=YYYY-MM-DD` | 查询总结 |
| POST | `/api/summaries` | 创建/更新总结（按日期 upsert） |
| PUT | `/api/summaries/{id}` | 更新总结 |

### AI
| 方法 | 路径 | 说明 |
|------|------|------|
| POST | `/api/ai/generate` | 生成反思问题 |
| POST | `/api/ai/analyze` | 分析用户回答 |
| GET | `/api/ai/hooks` | 列出 Hook 状态 |
| POST | `/api/ai/hooks/toggle` | 开关 Hook |
| GET | `/api/ai/evaluations` | AI 评估记录 |
| GET | `/api/ai/faults` | 故障快照列表 |

### 记忆
| 方法 | 路径 | 说明 |
|------|------|------|
| POST | `/api/memory/compress` | 压缩对话历史为用户画像 |
| GET | `/api/memory/profile` | 获取用户画像 |

### 其他
| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/api/settings` | 获取/创建设置 |
| PUT | `/api/settings` | 更新设置 |
| GET | `/api/reminders` | 获取提醒配置 |
| PUT | `/api/reminders` | 更新提醒配置 |
| GET | `/api/feedback` | 获取反馈列表 |
| POST | `/api/feedback` | 提交反馈 |

## 架构亮点

- **Hook 管线**: 可插拔的 PreHook/PostHook/ErrorHook 架构，支持频率限制、内容校验、安全过滤、故障快照
- **Harness 评估**: AI 输出质量自动评分（white/gray/black 三级），带兜底降级
- **记忆压缩**: 对话历史 → 50 字用户画像，注入 system prompt 实现个性化
- **Agent 循环**: 支持 ask/analyze/summarize/done 多轮对话流程
