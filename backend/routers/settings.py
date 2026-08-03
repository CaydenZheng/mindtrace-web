"""
routers/settings.py — 系统设置 CRUD（每个用户仅一份配置）
"""
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from database import get_db
from models.settings import Settings
from models.user import User
from schemas.settings import SettingsUpdate, SettingsOut
from middleware.auth import get_current_user
from utils import fmt_datetime

router = APIRouter(prefix="/api/settings", tags=["系统设置"])


def _to_out(s: Settings) -> SettingsOut:
    return SettingsOut(
        id=s.id,
        user_id=s.user_id,
        theme=s.theme,
        language=s.language,
        data_backup=s.data_backup,
        created_at=fmt_datetime(s.created_at),
        updated_at=fmt_datetime(s.updated_at),
    )


@router.get("", response_model=SettingsOut)
def get_settings(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """获取当前用户设置（首次访问自动创建默认设置）"""
    settings = db.query(Settings).filter(Settings.user_id == current_user.id).first()
    if not settings:
        now = datetime.now(timezone.utc)
        settings = Settings(
            id=str(uuid.uuid4()),
            user_id=current_user.id,
            theme="light",
            language="zh-CN",
            data_backup=True,
            created_at=now,
            updated_at=now,
        )
        db.add(settings)
        db.commit()
        db.refresh(settings)
    return _to_out(settings)


@router.put("", response_model=SettingsOut)
def update_settings(
    body: SettingsUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """更新当前用户设置"""
    settings = db.query(Settings).filter(Settings.user_id == current_user.id).first()
    if not settings:
        # 不存在则先创建
        now = datetime.now(timezone.utc)
        settings = Settings(
            id=str(uuid.uuid4()),
            user_id=current_user.id,
            created_at=now,
            updated_at=now,
        )
        db.add(settings)
        db.flush()

    update_data = body.dict(exclude_unset=True)
    for key, value in update_data.items():
        setattr(settings, key, value)
    settings.updated_at = datetime.now(timezone.utc)

    db.commit()
    db.refresh(settings)
    return _to_out(settings)
