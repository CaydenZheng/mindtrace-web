"""
models/settings.py — 用户系统设置模型
对应 CloudBase settings 集合
"""
from datetime import datetime, timezone
from sqlalchemy import Column, String, DateTime, Boolean
from database import Base


class Settings(Base):
    __tablename__ = "settings"

    id = Column(String(64), primary_key=True, index=True)
    user_id = Column(String(64), unique=True, nullable=False, index=True)
    theme = Column(String(20), default="light")   # light | dark | auto
    language = Column(String(10), default="zh-CN")  # zh-CN | en-US
    data_backup = Column(Boolean, default=True)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))

    def __repr__(self):
        return f"<Settings(user_id={self.user_id}, theme={self.theme})>"
