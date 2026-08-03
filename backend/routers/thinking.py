"""
routers/thinking.py — 思考记录 CRUD
"""
import uuid
from datetime import datetime, timezone
from typing import List

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from database import get_db
from models.thinking import ThinkingRecord
from models.user import User
from schemas.thinking import ThinkingCreate, ThinkingUpdate, ThinkingOut
from middleware.auth import get_current_user
from utils import fmt_datetime

router = APIRouter(prefix="/api/thinking", tags=["思考记录"])


def _to_out(t: ThinkingRecord) -> ThinkingOut:
    return ThinkingOut(
        id=t.id,
        user_id=t.user_id,
        question=t.question,
        answer=t.answer,
        ai_analysis=t.ai_analysis,
        is_answered=t.is_answered,
        timestamp=t.timestamp,
        created_at=fmt_datetime(t.created_at),
        updated_at=fmt_datetime(t.updated_at),
    )


@router.get("", response_model=List[ThinkingOut])
def list_thinking(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    records = (
        db.query(ThinkingRecord)
        .filter(ThinkingRecord.user_id == current_user.id)
        .order_by(ThinkingRecord.created_at.desc())
        .all()
    )
    return [_to_out(r) for r in records]


@router.post("", response_model=ThinkingOut, status_code=status.HTTP_201_CREATED)
def create_thinking(
    body: ThinkingCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    now_utc = datetime.now(timezone.utc)
    now_local = datetime.now()
    record = ThinkingRecord(
        id=str(uuid.uuid4()),
        user_id=current_user.id,
        question=body.question,
        answer=body.answer,
        is_answered=body.is_answered,
        timestamp=now_local.strftime("%H:%M"),
        created_at=now_utc,
        updated_at=now_utc,
    )
    db.add(record)
    db.commit()
    db.refresh(record)
    return _to_out(record)


@router.put("/{record_id}", response_model=ThinkingOut)
def update_thinking(
    record_id: str,
    body: ThinkingUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    record = (
        db.query(ThinkingRecord)
        .filter(ThinkingRecord.id == record_id, ThinkingRecord.user_id == current_user.id)
        .first()
    )
    if not record:
        raise HTTPException(status_code=404, detail="思考记录不存在")

    update_data = body.dict(exclude_unset=True)
    for key, value in update_data.items():
        setattr(record, key, value)
    record.updated_at = datetime.now(timezone.utc)

    db.commit()
    db.refresh(record)
    return _to_out(record)
