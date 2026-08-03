"""
models/feedback.py — 用户反馈模型
对应 CloudBase feedback 集合
"""
from datetime import datetime, timezone
from sqlalchemy import Column, String, DateTime, Text
from database import Base


class Feedback(Base):
    __tablename__ = "feedback"

    id = Column(String(64), primary_key=True, index=True)
    user_id = Column(String(64), nullable=False, index=True)
    content = Column(Text, nullable=False)
    contact = Column(String(100), default="")
    status = Column(String(20), default="pending")  # pending | processing | resolved
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))

    def __repr__(self):
        return f"<Feedback(id={self.id}, status={self.status})>"
