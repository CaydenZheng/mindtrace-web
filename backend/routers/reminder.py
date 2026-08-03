"""
routers/reminder.py — 提醒配置 CRUD（每个用户仅一份配置）
"""
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from database import get_db
from models.reminder import Reminder
from models.user import User
from schemas.reminder import ReminderUpdate, ReminderOut
from middleware.auth import get_current_user
from utils import fmt_datetime

router = APIRouter(prefix="/api/reminders", tags=["提醒设置"])


def _to_out(r: Reminder) -> ReminderOut:
    return ReminderOut(
        id=r.id,
        user_id=r.user_id,
        config_json=r.config_json,
        created_at=fmt_datetime(r.created_at),
        updated_at=fmt_datetime(r.updated_at),
    )


@router.get("", response_model=ReminderOut)
def get_reminders(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    reminder = db.query(Reminder).filter(Reminder.user_id == current_user.id).first()
    if not reminder:
        now = datetime.now(timezone.utc)
        reminder = Reminder(
            id=str(uuid.uuid4()),
            user_id=current_user.id,
            config_json="{}",
            created_at=now,
            updated_at=now,
        )
        db.add(reminder)
        db.commit()
        db.refresh(reminder)
    return _to_out(reminder)


@router.put("", response_model=ReminderOut)
def update_reminders(
    body: ReminderUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    reminder = db.query(Reminder).filter(Reminder.user_id == current_user.id).first()
    if not reminder:
        now = datetime.now(timezone.utc)
        reminder = Reminder(
            id=str(uuid.uuid4()),
            user_id=current_user.id,
            created_at=now,
            updated_at=now,
        )
        db.add(reminder)
        db.flush()

    update_data = body.dict(exclude_unset=True)
    for key, value in update_data.items():
        setattr(reminder, key, value)
    reminder.updated_at = datetime.now(timezone.utc)

    db.commit()
    db.refresh(reminder)
    return _to_out(reminder)
