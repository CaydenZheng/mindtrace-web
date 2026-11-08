"""
routers/think_guidance.py — 思考引导记录 CRUD
替代原 thinking.py
"""
import uuid
from copy import deepcopy
from datetime import datetime, timezone
from typing import List

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from database import get_db
from models.think_guidance import ThinkGuidance
from models.user import User
from schemas.think_guidance import ThinkGuidanceOut, AnswerRequest, SummarizeRequest
from middleware.auth import get_current_user
from utils import fmt_datetime
from concurrency import update_guidance
from ai.grounding import without_unverified_thinker

router = APIRouter(prefix="/api/think-guidance", tags=["思考引导"])


def _to_out(t: ThinkGuidance) -> ThinkGuidanceOut:
    return ThinkGuidanceOut(
        id=t.id,
        record_id=t.record_id,
        user_id=t.user_id,
        questions=t.questions or [],
        insight_summary=without_unverified_thinker(t.insight_summary),
        harness_score=t.harness_score or 0.0,
        status=t.status or "pending",
        created_at=fmt_datetime(t.created_at),
    )


@router.get("/record/{record_id}", response_model=List[ThinkGuidanceOut])
def list_by_record(
    record_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """获取某条记录的所有思考引导"""
    guidances = (
        db.query(ThinkGuidance)
        .filter(
            ThinkGuidance.record_id == record_id,
            ThinkGuidance.user_id == current_user.id,
        )
        .order_by(ThinkGuidance.created_at.desc())
        .all()
    )
    return [_to_out(g) for g in guidances]


@router.get("/{guidance_id}", response_model=ThinkGuidanceOut)
def get_guidance(
    guidance_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """获取单条思考引导"""
    guidance = (
        db.query(ThinkGuidance)
        .filter(ThinkGuidance.id == guidance_id, ThinkGuidance.user_id == current_user.id)
        .first()
    )
    if not guidance:
        raise HTTPException(status_code=404, detail="思考引导不存在")
    return _to_out(guidance)


@router.post("/{guidance_id}/answer", response_model=ThinkGuidanceOut)
def answer_question(
    guidance_id: str,
    body: AnswerRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """用户回答某个引导问题"""
    guidance = (
        db.query(ThinkGuidance)
        .filter(ThinkGuidance.id == guidance_id, ThinkGuidance.user_id == current_user.id)
        .first()
    )
    if not guidance:
        raise HTTPException(status_code=404, detail="思考引导不存在")

    questions = deepcopy(guidance.questions or [])
    if body.question_index >= len(questions):
        raise HTTPException(status_code=400, detail="问题序号超出范围")

    questions[body.question_index]["answer"] = body.answer
    questions[body.question_index].pop("follow_up", None)
    update_guidance(db, guidance.id, current_user.id, guidance.revision,
                    {"questions": questions, "insight_summary": None, "status": "answered"})
    db.commit()
    db.refresh(guidance)
    return _to_out(guidance)


@router.post("/{guidance_id}/summarize", response_model=ThinkGuidanceOut)
def summarize_guidance(
    guidance_id: str,
    body: SummarizeRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """标记思考引导为已总结（洞察总结由 AI 路由生成后更新）"""
    guidance = (
        db.query(ThinkGuidance)
        .filter(ThinkGuidance.id == guidance_id, ThinkGuidance.user_id == current_user.id)
        .first()
    )
    if not guidance:
        raise HTTPException(status_code=404, detail="思考引导不存在")

    update_guidance(db, guidance.id, current_user.id, guidance.revision, {"status": "summarized"})
    db.commit()
    db.refresh(guidance)
    return _to_out(guidance)
