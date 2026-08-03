"""
routers/feedback.py — 反馈 CRUD
"""
import uuid
from datetime import datetime, timezone
from typing import List

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from database import get_db
from models.feedback import Feedback
from models.user import User
from schemas.feedback import FeedbackCreate, FeedbackOut
from middleware.auth import get_current_user
from utils import fmt_datetime

router = APIRouter(prefix="/api/feedback", tags=["意见反馈"])


def _to_out(f: Feedback) -> FeedbackOut:
    return FeedbackOut(
        id=f.id,
        user_id=f.user_id,
        content=f.content,
        contact=f.contact,
        status=f.status,
        created_at=fmt_datetime(f.created_at),
        updated_at=fmt_datetime(f.updated_at),
    )


@router.get("", response_model=List[FeedbackOut])
def list_feedback(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    records = (
        db.query(Feedback)
        .filter(Feedback.user_id == current_user.id)
        .order_by(Feedback.created_at.desc())
        .all()
    )
    return [_to_out(r) for r in records]


@router.post("", response_model=FeedbackOut, status_code=status.HTTP_201_CREATED)
def create_feedback(
    body: FeedbackCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    now = datetime.now(timezone.utc)
    feedback = Feedback(
        id=str(uuid.uuid4()),
        user_id=current_user.id,
        content=body.content,
        contact=body.contact,
        status="pending",
        created_at=now,
        updated_at=now,
    )
    db.add(feedback)
    db.commit()
    db.refresh(feedback)
    return _to_out(feedback)
