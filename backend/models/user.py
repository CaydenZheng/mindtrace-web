"""
models/user.py — 用户模型
"""
from datetime import datetime, timezone
from sqlalchemy import Column, String, DateTime, Boolean, Text, JSON, Integer
from database import Base


class User(Base):
    __tablename__ = "users"

    id = Column(String(64), primary_key=True, index=True)
    data_revision = Column(Integer, nullable=False, default=0, server_default="0")
    username = Column(String(50), unique=True, nullable=False, index=True)
    hashed_password = Column(String(128), nullable=False)
    nickname = Column(String(100), default="")
    is_active = Column(Boolean, default=True)
    # 长期记忆 / 用户画像
    memory = Column(Text, default="")
    # 偏好设置: {"ai_tone": "gentle", "auto_guidance": true, "anonymize": false}
    preferences = Column(JSON, default=dict)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))

    def __repr__(self):
        return f"<User(id={self.id}, username={self.username})>"
