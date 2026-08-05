"""
routers/profile.py — 用户画像路由
GET  /api/profile       — 获取用户画像
PUT  /api/profile       — 手动编辑画像
POST /api/profile/refresh — 触发 AI 画像刷新
refresh_profile_background 供 records 后台任务静默调用
"""
import json
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from database import get_db, SessionLocal
from models.user import User
from models.record import Record
from middleware.auth import get_current_user
from ai.client import call_ai_with_retry, TOKENS_PROFILE, resolve_max_tokens
from ai.harness import extract_json, is_json_truncated, _try_repair_truncated_json
from ai.anonymize import anonymize_text, get_sensitive_words
from ai.prompts.registry import fill_template
from ai.tones import get_tone_instruction

router = APIRouter(prefix="/api/profile", tags=["用户画像"])


class ProfileUpdate(BaseModel):
    trait_description: Optional[str] = Field(None, description="特质描述")
    mental_model: Optional[dict] = Field(None, description="思维模型")


class ProfileOut(BaseModel):
    trait_description: str = ""
    mental_model: Optional[dict] = None
    record_count: int = 0
    last_updated: str = ""


def _parse_memory(memory_str: str) -> dict:
    """解析 User.memory JSON 字符串"""
    if not memory_str:
        return {"trait_description": "", "mental_model": None}
    try:
        return json.loads(memory_str)
    except (json.JSONDecodeError, TypeError):
        return {"trait_description": memory_str, "mental_model": None}


@router.get("", response_model=ProfileOut)
def get_profile(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """获取当前用户的画像"""
    profile = _parse_memory(current_user.memory or "")

    # 统计记录数
    record_count = db.query(Record).filter(
        Record.user_id == current_user.id,
        Record.is_deleted == False,
    ).count()

    return ProfileOut(
        trait_description=profile.get("trait_description", ""),
        mental_model=profile.get("mental_model"),
        record_count=record_count,
        last_updated=profile.get("last_updated", ""),
    )


@router.put("", response_model=ProfileOut)
def update_profile(
    body: ProfileUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """手动编辑用户画像"""
    profile = _parse_memory(current_user.memory or "")

    if body.trait_description is not None:
        profile["trait_description"] = body.trait_description
    if body.mental_model is not None:
        profile["mental_model"] = body.mental_model

    profile["last_updated"] = datetime.now().isoformat()

    current_user.memory = json.dumps(profile, ensure_ascii=False)
    flag_modified(current_user, "memory")
    db.commit()

    record_count = db.query(Record).filter(
        Record.user_id == current_user.id,
        Record.is_deleted == False,
    ).count()

    return ProfileOut(
        trait_description=profile.get("trait_description", ""),
        mental_model=profile.get("mental_model"),
        record_count=record_count,
        last_updated=profile.get("last_updated", ""),
    )


@router.post("/refresh", response_model=ProfileOut)
async def refresh_profile(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """触发 AI 刷新用户画像（基于最近 20 条记录）"""
    trait_desc, mental_model, count = await _refresh_profile_logic(db, current_user)
    return ProfileOut(
        trait_description=trait_desc,
        mental_model=mental_model,
        record_count=count,
        last_updated=current_user.memory and _parse_memory(current_user.memory).get("last_updated", "") or "",
    )


async def _refresh_profile_logic(db: Session, user: User) -> tuple:
    """画像刷新核心逻辑（手动/后台共用）。

    返回 (trait_desc, mental_model, record_count)。
    记录不足抛 HTTPException(400)；AI 失败抛 HTTPException(500)。
    """
    # 获取最近记录（按时间正序：最早在前，最新在后，方便 LLM 理解成长轨迹）
    records = (
        db.query(Record)
        .filter(Record.user_id == user.id, Record.is_deleted == False)
        .order_by(Record.record_date.asc())
        .limit(20)
        .all()
    )

    if len(records) < 3:
        raise HTTPException(
            status_code=400,
            detail=f"记录不足（当前 {len(records)} 条，至少需要 3 条）",
        )

    # 格式化记录（含精确到分钟的时间）；出站前脱敏（敏感词不出站）
    sensitive_words = get_sensitive_words(user)
    recent_text = "\n\n---\n\n".join(
        f"[{r.record_date or '未知日期'} {r.created_at.strftime('%H:%M') if r.created_at else ''}]\n{anonymize_text(r.content, sensitive_words)[:300]}"
        for r in records
    )

    # 获取现有画像并格式化
    existing = _format_profile_for_prompt(user.memory)

    filled = fill_template("profile_update", {
        "recentRecords": recent_text,
        "existingProfile": existing,
        "toneInstruction": get_tone_instruction(user.preferences),
    })
    if not filled:
        raise HTTPException(status_code=500, detail="画像模板未找到")

    raw, _ = await call_ai_with_retry(list(filled.messages), max_tokens=resolve_max_tokens("profile", user.preferences), json_object=True)
    if not raw:
        raise HTTPException(status_code=500, detail="AI 调用失败")

    parsed = extract_json(raw)
    if parsed:
        trait_desc = parsed.get("trait_description", "")
        mental_model = parsed.get("mental_model")
    elif is_json_truncated(raw):
        partial = _try_repair_truncated_json(raw)
        trait_desc = partial.get("trait_description", _extract_plain_text(raw)) if partial else _extract_plain_text(raw)
        mental_model = partial.get("mental_model") if partial else None
    else:
        trait_desc = _extract_plain_text(raw)
        mental_model = None

    # 保存
    profile_data = {
        "trait_description": trait_desc,
        "mental_model": mental_model,
        "last_updated": datetime.now().isoformat(),
    }
    user.memory = json.dumps(profile_data, ensure_ascii=False)
    flag_modified(user, "memory")
    db.commit()

    return trait_desc, mental_model, len(records)


async def refresh_profile_background(user_id: str):
    """后台静默刷新画像（独立 session，异常静默，不阻塞主流程）。
    records.create_record 在记录数为 10 的倍数时通过 BackgroundTasks 调用。
    """
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.id == user_id).first()
        if not user:
            return
        await _refresh_profile_logic(db, user)
        print(f"[Profile] 后台刷新完成 (user={user_id[:8]})")
    except HTTPException as e:
        print(f"[Profile] 后台刷新跳过: {e.detail}")
    except Exception as e:
        print(f"[Profile] 后台刷新失败: {e}")
    finally:
        db.close()


def _extract_plain_text(raw: str) -> str:
    """从 raw 字符串中提取纯文本，用于降级展示"""
    if not raw:
        return ""
    import re
    if raw.strip().startswith("{"):
        texts = re.findall(r'"((?:[^"\\]|\\.)*)"', raw)
        meaningful = [t for t in texts if len(t) > 10]
        if meaningful:
            return " ".join(meaningful[:3])
        # 极短截断：无法提取到有效内容，返回兜底文字
        if len(raw.strip()) < 50:
            return "AI 暂时无法生成合适的内容，请稍后重试"
    return raw.strip()[:200]


def _format_profile_for_prompt(memory_str: str) -> str:
    """将 User.memory JSON 格式化为可读文本传给 LLM"""
    if not memory_str:
        return ""
    try:
        profile = json.loads(memory_str)
    except (json.JSONDecodeError, TypeError):
        return memory_str
    parts = []
    trait = profile.get("trait_description", "")
    if trait:
        parts.append(f"当前画像：{trait}")
    model = profile.get("mental_model")
    if model and isinstance(model, dict):
        themes = model.get("core_themes", [])
        if themes:
            parts.append(f"核心主题：{'、'.join(themes)}")
    return "\n".join(parts)
