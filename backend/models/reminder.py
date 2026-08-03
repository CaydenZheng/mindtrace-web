"""
models/reminder.py — 提醒配置模型
对应 CloudBase reminders 集合
"""
from datetime import datetime, timezone
from sqlalchemy import Column, String, DateTime, Text
from database import Base


class Reminder(Base):
    __tablename__ = "reminders"

    id = Column(String(64), primary_key=True, index=True)
    user_id = Column(String(64), unique=True, nullable=False, index=True)
    # 存储 JSON 字符串格式的完整配置：
    # { "methods": [...], "times": [...], "smart": { ... } }
    config_json = Column(Text, nullable=False, default="{}")
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))

    def __repr__(self):
        return f"<Reminder(user_id={self.user_id})>"
