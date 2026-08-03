"""
routers/memory.py — 记忆压缩接口
POST /api/memory/compress — 压缩对话历史
GET  /api/memory/profile — 获取用户画像
"""
from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from database import get_db
from models.user import User
from middleware.auth import get_current_user
from ai.memory import compress_memory

router = APIRouter(prefix="/api/memory", tags=["记忆"])


class CompressRequest(BaseModel):
    conversation_history: str = Field(..., description="对话历史文本")


@router.post("/compress")
async def compress(
    body: CompressRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """将对话历史压缩为用户画像"""
    summary = await compress_memory(body.conversation_history)
    if summary:
        current_user.memory = summary
        db.commit()
    return {"success": True, "summary": summary}


@router.get("/profile")
def get_profile(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """获取当前用户的画像"""
    return {
        "success": True,
        "profile": current_user.memory or "",
    }
