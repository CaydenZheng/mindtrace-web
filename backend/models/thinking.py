"""
models/thinking.py — 思考引导记录模型
对应 CloudBase thinking_records 集合
"""
from datetime import datetime, timezone
from sqlalchemy import Column, String, DateTime, Text, Boolean
from database import Base


class ThinkingRecord(Base):
    __tablename__ = "thinking_records"

    id = Column(String(64), primary_key=True, index=True)
    user_id = Column(String(64), nullable=False, index=True)
    question = Column(Text, nullable=False)
    answer = Column(Text, default="")
    ai_analysis = Column(Text, default="")
    is_answered = Column(Boolean, default=False)
    timestamp = Column(String(10), default="")
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))

    def __repr__(self):
        return f"<ThinkingRecord(id={self.id}, is_answered={self.is_answered})>"
