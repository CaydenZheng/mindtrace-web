"""
routers/diaries.py — 日记 CRUD
"""
import uuid
from datetime import datetime, timezone
from typing import List

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from database import get_db
from models.diary import Diary
from models.user import User
from schemas.diary import DiaryCreate, DiaryUpdate, DiaryOut
from middleware.auth import get_current_user
from utils import fmt_datetime

router = APIRouter(prefix="/api/diaries", tags=["日记"])


def _to_out(d: Diary) -> DiaryOut:
    return DiaryOut(
        id=d.id,
        user_id=d.user_id,
        title=d.title,
        content=d.content,
        category=d.category,
        mood=d.mood,
        record_date=d.record_date or "",
        timestamp=d.timestamp,
        created_at=fmt_datetime(d.created_at),
        updated_at=fmt_datetime(d.updated_at),
    )


@router.get("", response_model=List[DiaryOut])
def list_diaries(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """获取当前用户的所有日记"""
    diaries = (
        db.query(Diary)
        .filter(Diary.user_id == current_user.id)
        .order_by(Diary.created_at.desc())
        .all()
    )
    return [_to_out(d) for d in diaries]


@router.post("", response_model=DiaryOut, status_code=status.HTTP_201_CREATED)
def create_diary(
    body: DiaryCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """创建新日记"""
    now_utc = datetime.now(timezone.utc)
    now_local = datetime.now()  # 北京时间用于展示
    diary = Diary(
        id=str(uuid.uuid4()),
        user_id=current_user.id,
        title=body.title,
        content=body.content,
        category=body.category,
        mood=body.mood,
        record_date=body.record_date or now_local.strftime("%Y-%m-%d"),
        timestamp=now_local.strftime("%H:%M"),
        created_at=now_utc,
        updated_at=now_utc,
    )
    db.add(diary)
    db.commit()
    db.refresh(diary)
    return _to_out(diary)


@router.get("/{diary_id}", response_model=DiaryOut)
def get_diary(
    diary_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """获取单条日记"""
    diary = db.query(Diary).filter(Diary.id == diary_id, Diary.user_id == current_user.id).first()
    if not diary:
        raise HTTPException(status_code=404, detail="日记不存在")
    return _to_out(diary)


@router.put("/{diary_id}", response_model=DiaryOut)
def update_diary(
    diary_id: str,
    body: DiaryUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """更新日记"""
    diary = db.query(Diary).filter(Diary.id == diary_id, Diary.user_id == current_user.id).first()
    if not diary:
        raise HTTPException(status_code=404, detail="日记不存在")

    update_data = body.dict(exclude_unset=True)
    for key, value in update_data.items():
        setattr(diary, key, value)
    diary.updated_at = datetime.now(timezone.utc)

    db.commit()
    db.refresh(diary)
    return _to_out(diary)


@router.delete("/{diary_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_diary(
    diary_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """删除日记"""
    diary = db.query(Diary).filter(Diary.id == diary_id, Diary.user_id == current_user.id).first()
    if not diary:
        raise HTTPException(status_code=404, detail="日记不存在")
    db.delete(diary)
    db.commit()
    return None
