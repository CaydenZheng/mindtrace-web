"""
MindTrace FastAPI Backend — 主入口
启动: uvicorn main:app --reload
文档: http://localhost:8000/docs
"""
import logging

from fastapi import FastAPI, Response
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

from config import CORS_ORIGINS, AI_API_KEY, SENTRY_DSN
from database import engine
from ai.client import AINotConfiguredError
from ai.tracing import TraceMiddleware
from routers.evaluations import router as evaluations_router
from routers import (
    auth_router,
    records_router,
    think_guidance_router,
    echo_router,
    profile_router,
    ai_router,
    memory_router,
    guidance_feedback_router,
)

# ---- 统一日志：AI 故障排查的关键基础设施 ----
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)
logger = logging.getLogger("mindtrace")

# ---- 可选 Sentry 错误监控（配置 SENTRY_DSN 后启用；未配置则全部上报为 no-op）----
if SENTRY_DSN:
    from monitoring import init_monitoring
    init_monitoring(SENTRY_DSN, environment="production")

app = FastAPI(
    title="MindTrace API",
    description="日迹 — AI 反思引导个人成长工具的后端服务",
    version="1.0.0",
)


@app.exception_handler(AINotConfiguredError)
async def ai_not_configured_handler(request, exc: AINotConfiguredError):
    """AI_API_KEY 未配置 → 503 明确错误（而非静默空串/兑底）"""
    return JSONResponse(status_code=503, content={"detail": str(exc)})


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request, exc: RequestValidationError):
    """参数校验失败 → 统一 422 格式，前端错误处理有据可依"""
    return JSONResponse(
        status_code=422,
        content={
            "detail": "请求参数校验失败",
            "errors": jsonable_encoder(exc.errors()),
        },
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(request, exc: Exception):
    """全局兜底：记日志 + 脱敏返回，不向客户端泄露堆栈；Sentry 上报（若已配置）"""
    logger.exception("未处理异常: %s %s", request.method, request.url.path)
    try:
        import sentry_sdk
        sentry_sdk.capture_exception(exc)
    except Exception:
        pass  # Sentry 上报失败不影响主流程
    return JSONResponse(status_code=500, content={"detail": "服务器内部错误"})


# CORS — 允许前端跨域
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Total-Count", "X-Trace-Id"],
)
app.add_middleware(TraceMiddleware)

# 注册路由
app.include_router(auth_router)
app.include_router(records_router)
app.include_router(think_guidance_router)
app.include_router(echo_router)
app.include_router(profile_router)
app.include_router(ai_router)
app.include_router(memory_router)
app.include_router(guidance_feedback_router)
app.include_router(evaluations_router)


@app.get("/api/health")
def health_check(response: Response):
    """健康检查：探测数据库连通性 + AI 配置状态"""
    database_status = "ok"
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception as e:
        logger.error("健康检查：数据库探测失败: %s", e)
        database_status = "error"
        response.status_code = 503

    return {
        "status": "ok" if database_status == "ok" else "error",
        "service": "mindtrace-api",
        "database": database_status,
        "ai_configured": bool(AI_API_KEY),
    }
