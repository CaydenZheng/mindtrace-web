"""
routers/profile.py — 用户画像路由
GET  /api/profile       — 获取用户画像
PUT  /api/profile       — 手动编辑画像
POST /api/profile/refresh — 触发 AI 画像刷新
refresh_profile_background 供 records 后台任务静默调用
"""
import json
import time
from datetime import datetime
from typing import Optional, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, model_validator
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from concurrency import update_memory
from profile_state import parse_memory, manual_fields, manual_context
from database import get_db, SessionLocal
from models.user import User
from models.record import Record
from middleware.auth import get_current_user
from ai.client import call_ai_with_retry, TOKENS_PROFILE, resolve_max_tokens
from ai.harness import extract_json, is_json_truncated, _try_repair_truncated_json
from ai.anonymize import anonymize_text, get_sensitive_words, anonymize_messages
from ai.prompts.registry import fill_template
from ai.tones import get_tone_instruction
from ai.output import validate_output, ProfileOutput, MentalModel
from ai.telemetry import save_outcome
from ai.retrieval import source_parts
from ai.grounding import reflection_issues
from ai.hooks import RateLimitHook, HookContext
from ai.tracing import artifact, record as trace_event, traced, trace_scope

_profile_limiter = RateLimitHook()

router = APIRouter(prefix="/api/profile", tags=["用户画像"])


class ProfileUpdate(BaseModel):
    trait_description: Optional[str] = Field(None, description="特质描述")
    mental_model: Optional[MentalModel] = Field(None, description="思维模型")
    reset_manual_fields: list[Literal["trait_description", "mental_model"]] = Field(default_factory=list)

    @model_validator(mode="after")
    def disallow_set_and_reset(self):
        if set(self.reset_manual_fields) & self.model_fields_set:
            raise ValueError("同一字段不能同时手动修改和解除保留")
        return self


class ProfileOut(BaseModel):
    trait_description: str = ""
    mental_model: Optional[dict] = None
    record_count: int = 0
    last_updated: str = ""
    manual_fields: list[str] = Field(default_factory=list)
    needs_refresh: bool = False


def _parse_memory(memory_str: str) -> dict:
    return parse_memory(memory_str)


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
        manual_fields=manual_fields(profile),
        needs_refresh=bool(profile.get("needs_refresh", False)),
    )


@router.put("", response_model=ProfileOut)
def update_profile(
    body: ProfileUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """手动编辑用户画像"""
    profile = _parse_memory(current_user.memory or "")

    preserved = set(manual_fields(profile))
    for field in body.reset_manual_fields:
        preserved.discard(field)
        profile[field] = "" if field == "trait_description" else None
        profile["needs_refresh"] = True
    if "trait_description" in body.model_fields_set and body.trait_description is not None:
        preserved.add("trait_description")
        profile["trait_description"] = body.trait_description
    if "mental_model" in body.model_fields_set:
        preserved.add("mental_model")
        profile["mental_model"] = body.mental_model.model_dump() if body.mental_model else None
    profile["manual_fields"] = sorted(preserved)

    profile["last_updated"] = datetime.now().isoformat()

    update_memory(db, current_user.id, current_user.data_revision,
                  json.dumps(profile, ensure_ascii=False))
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
        manual_fields=manual_fields(profile),
        needs_refresh=bool(profile.get("needs_refresh", False)),
    )


@router.post("/refresh", response_model=ProfileOut)
async def refresh_profile(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """触发 AI 刷新用户画像（基于最近 20 条记录）"""
    trait_desc, mental_model, count = await _refresh_profile_logic(db, current_user)
    db.refresh(current_user)
    profile = _parse_memory(current_user.memory)
    return ProfileOut(
        trait_description=trait_desc,
        mental_model=mental_model,
        record_count=count,
        last_updated=profile.get("last_updated", ""),
        manual_fields=manual_fields(profile),
        needs_refresh=bool(profile.get("needs_refresh", False)),
    )


@traced("refresh_profile")
async def _refresh_profile_logic(db: Session, user: User) -> tuple:
    """画像刷新核心逻辑（手动/后台共用）。

    返回 (trait_desc, mental_model, record_count)。
    记录不足抛 HTTPException(400)；AI 失败抛 HTTPException(500)。
    """
    ctx = await _profile_limiter.execute(HookContext(user_id=user.id, request_type="profile"))
    if ctx.should_abort:
        raise HTTPException(status_code=429, detail=ctx.abort_reason)
    user_id, data_revision = user.id, user.data_revision
    started = time.monotonic()
    count = db.query(Record).filter(Record.user_id == user.id, Record.is_deleted == False).count()
    # 获取最近记录（按时间正序：最早在前，最新在后，方便 LLM 理解成长轨迹）
    records = (
        db.query(Record)
        .filter(Record.user_id == user.id, Record.is_deleted == False)
        .order_by(Record.record_date.desc(), Record.created_at.desc(), Record.id.desc())
        .limit(20)
        .all()
    )

    records.reverse()
    if len(records) < 3:
        raise HTTPException(
            status_code=400,
            detail=f"记录不足（当前 {len(records)} 条，至少需要 3 条）",
        )

    # 每条保留首尾原始片段；省略标记不作为引用依据，出站前脱敏。
    sensitive_words = get_sensitive_words(user)
    parts = [source_parts(anonymize_text(r.content or "", sensitive_words))
             for r in records]
    sources = [part for group in parts for part in group]
    recent_text = "\n\n---\n\n".join(
        f"[{r.record_date or '未知日期'}]\n" + "\n[中间内容省略]\n".join(group)
        for r, group in zip(records, parts)
    )

    # 获取现有画像并格式化
    original_profile = _parse_memory(user.memory)
    existing = _format_profile_for_prompt(json.dumps(manual_context(original_profile), ensure_ascii=False))

    filled = fill_template("profile_update", {
        "recentRecords": recent_text,
        "existingProfile": existing,
        "toneInstruction": get_tone_instruction(user.preferences),
    })
    if not filled:
        raise HTTPException(status_code=500, detail="画像模板未找到")

    raw, attempts = await call_ai_with_retry(anonymize_messages(filled.messages, sensitive_words), max_tokens=resolve_max_tokens("profile", user.preferences), json_object=True)
    parsed = validate_output(raw, ProfileOutput)
    issues = reflection_issues(parsed, sources) if parsed else []
    if issues:
        parsed = None
    save_outcome(db, user.id, "profile", filled, started, attempts,
                 accepted=parsed is not None, checks=issues,
                 commit=parsed is None,
                 error=None if parsed else ("AI output rejected" if raw else "AI unavailable"))
    if parsed is None:
        raise HTTPException(status_code=502, detail="AI 返回内容未通过校验，已保留原画像")
    preserved = manual_context(original_profile)
    trait_desc = preserved.get("trait_description", parsed["trait_description"])
    mental_model = preserved.get("mental_model", parsed["mental_model"])

    # 保存
    profile_data = {
        "trait_description": trait_desc,
        "mental_model": mental_model,
        "manual_fields": manual_fields(original_profile),
        "needs_refresh": False,
        "last_updated": datetime.now().isoformat(),
    }
    update_memory(db, user_id, data_revision, json.dumps(profile_data, ensure_ascii=False))
    db.commit()

    trace_event("business_result", persisted=True, output=artifact(profile_data),
                source_records=[{"id": r.id, "revision": r.revision} for r in records])
    return trait_desc, mental_model, count


async def refresh_profile_background(user_id: str):
    """后台静默刷新画像（独立 session，异常静默，不阻塞主流程）。
    records.create_record 在记录数为 10 的倍数时通过 BackgroundTasks 调用。
    """
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.id == user_id).first()
        if not user:
            return
        with trace_scope("background_profile"):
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
    if not isinstance(profile, dict):
        return ""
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
