"""
MindTrace FastAPI Backend — 主入口
启动: uvicorn main:app --reload
文档: http://localhost:8000/docs
"""
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from config import CORS_ORIGINS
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
