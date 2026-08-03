"""
routers/summary.py — 每日总结 CRUD
"""
import uuid
from datetime import datetime, timezone
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from database import get_db
from models.summary import DailySummary
from models.user import User
from schemas.summary import SummaryCreate, SummaryUpdate, SummaryOut
from middleware.auth import get_current_user
from utils import fmt_datetime

router = APIRouter(prefix="/api/summaries", tags=["每日总结"])


def _to_out(s: DailySummary) -> SummaryOut:
    return SummaryOut(
        id=s.id,
        user_id=s.user_id,
        content=s.content,
        date=s.date,
        created_at=fmt_datetime(s.created_at),
        updated_at=fmt_datetime(s.updated_at),
    )


@router.get("", response_model=List[SummaryOut])
def list_summaries(
    date: Optional[str] = Query(default=None, description="按日期筛选 YYYY-MM-DD"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    q = db.query(DailySummary).filter(DailySummary.user_id == current_user.id)
    if date:
        q = q.filter(DailySummary.date == date)
    summaries = q.order_by(DailySummary.date.desc()).all()
    return [_to_out(s) for s in summaries]


@router.post("", response_model=SummaryOut, status_code=status.HTTP_201_CREATED)
def create_summary(
    body: SummaryCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    # 同一天只保留一份总结：先查后 upsert
    existing = (
        db.query(DailySummary)
        .filter(DailySummary.user_id == current_user.id, DailySummary.date == body.date)
        .first()
    )
    if existing:
        existing.content = body.content
        existing.updated_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(existing)
        return _to_out(existing)

    now = datetime.now(timezone.utc)
    summary = DailySummary(
        id=str(uuid.uuid4()),
        user_id=current_user.id,
        content=body.content,
        date=body.date,
        created_at=now,
        updated_at=now,
    )
    db.add(summary)
    db.commit()
    db.refresh(summary)
    return _to_out(summary)


@router.put("/{summary_id}", response_model=SummaryOut)
def update_summary(
    summary_id: str,
    body: SummaryUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    summary = (
        db.query(DailySummary)
        .filter(DailySummary.id == summary_id, DailySummary.user_id == current_user.id)
        .first()
    )
    if not summary:
        raise HTTPException(status_code=404, detail="总结不存在")

    update_data = body.dict(exclude_unset=True)
    for key, value in update_data.items():
        setattr(summary, key, value)
    summary.updated_at = datetime.now(timezone.utc)

    db.commit()
    db.refresh(summary)
    return _to_out(summary)
