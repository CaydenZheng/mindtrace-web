"""
routers/memory.py — 记忆压缩接口
POST /api/memory/compress — 压缩对话历史
GET  /api/memory/profile — 获取用户画像
"""
import json
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from concurrency import update_memory
from database import get_db
from models.user import User
from middleware.auth import get_current_user
from ai.memory import compress_memory
from ai.anonymize import get_sensitive_words
from ai.hooks import RateLimitHook, HookContext
from routers.profile import _parse_memory
from profile_state import manual_fields

_memory_limiter = RateLimitHook()

router = APIRouter(prefix="/api/memory", tags=["记忆"])


class CompressRequest(BaseModel):
    conversation_history: str = Field(..., min_length=5, max_length=30000, description="对话历史文本")


@router.post("/compress")
async def compress(
    body: CompressRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """将对话历史压缩为用户画像"""
    ctx = await _memory_limiter.execute(HookContext(user_id=current_user.id, request_type="memory"))
    if ctx.should_abort:
        raise HTTPException(status_code=429, detail=ctx.abort_reason)
    profile = _parse_memory(current_user.memory or "")
    if "trait_description" in manual_fields(profile):
        raise HTTPException(409, "特质描述为手动保留内容，请先在画像页解除保留再生成")
    user_id, revision = current_user.id, current_user.data_revision
    summary = await compress_memory(body.conversation_history, get_sensitive_words(current_user))
    if not summary:
        raise HTTPException(status_code=502, detail="AI 暂时无法更新记忆，已保留原画像")
    profile = _parse_memory(current_user.memory or "")
    profile["trait_description"] = summary
    profile["last_updated"] = datetime.now().isoformat()
    update_memory(db, user_id, revision, json.dumps(profile, ensure_ascii=False))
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
