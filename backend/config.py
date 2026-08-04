"""
config.py — 从 .env 读取配置
所有敏感信息通过环境变量注入，不硬编码
"""
import os
from dotenv import load_dotenv

load_dotenv()

DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "sqlite:///./mindtrace.db",  # 唯一数据形态：SQLite
)

# 必填项：无默认值，缺失即拒绝启动，防止默认密钥可伪造 JWT
JWT_SECRET = os.getenv("JWT_SECRET")
if not JWT_SECRET:
    raise RuntimeError(
        "JWT_SECRET 未配置：请在 .env 中设置 JWT_SECRET（任意长随机字符串，"
        "可运行 ./setup.sh 自动生成）"
    )
JWT_ALGORITHM = os.getenv("JWT_ALGORITHM", "HS256")
JWT_EXPIRE_MINUTES = int(os.getenv("JWT_EXPIRE_MINUTES", "1440"))  # 24h

# 必填项：AI_API_KEY 缺失时不拒绝启动（docs/health 仍可用），
# 但 AI 调用统一抛 AINotConfiguredError → 503 明确错误（见 ai/client.py、main.py）
AI_API_KEY = os.getenv("AI_API_KEY", "")
AI_BASE_URL = os.getenv("AI_BASE_URL", "https://api.deepseek.com/v1")
AI_MODEL = os.getenv("AI_MODEL", "deepseek-chat")

# 可选：Sentry 错误监控（P1-9）；留空则不初始化，全部上报为 no-op
SENTRY_DSN = os.getenv("SENTRY_DSN", "")

# CORS
CORS_ORIGINS = os.getenv("CORS_ORIGINS", "http://localhost:3000").split(",")
