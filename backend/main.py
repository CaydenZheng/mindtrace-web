"""
MindTrace FastAPI Backend — 主入口
启动: uvicorn main:app --reload
文档: http://localhost:8000/docs
"""
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from config import CORS_ORIGINS
from ai.client import AINotConfiguredError
from routers import (
    auth_router,
    records_router,
    think_guidance_router,
    echo_router,
    profile_router,
    ai_router,
    memory_router,
)

app = FastAPI(
    title="MindTrace API",
    description="日迹 — AI 反思引导个人成长工具的后端服务",
    version="1.0.0",
)


@app.exception_handler(AINotConfiguredError)
async def ai_not_configured_handler(request, exc: AINotConfiguredError):
    """AI_API_KEY 未配置 → 503 明确错误（而非静默空串/兑底）"""
    return JSONResponse(status_code=503, content={"detail": str(exc)})

# CORS — 允许前端跨域
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# 注册路由
app.include_router(auth_router)
app.include_router(records_router)
app.include_router(think_guidance_router)
app.include_router(echo_router)
app.include_router(profile_router)
app.include_router(ai_router)
app.include_router(memory_router)


@app.get("/api/health")
def health_check():
    """健康检查端点"""
    return {"status": "ok", "service": "mindtrace-api"}
