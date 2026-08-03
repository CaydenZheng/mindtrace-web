"""
models/diary.py — 日记记录模型
对应 CloudBase diaries 集合
"""
from datetime import datetime, timezone
from sqlalchemy import Column, String, DateTime, Text
from database import Base


class Diary(Base):
    __tablename__ = "diaries"

    id = Column(String(64), primary_key=True, index=True)
    user_id = Column(String(64), nullable=False, index=True)
    title = Column(String(200), default="")
    content = Column(Text, nullable=False)
    category = Column(String(50), nullable=False, default="开心的事")
    mood = Column(String(20), default="neutral")
    record_date = Column(String(20), default="", index=True)  # YYYY-MM-DD，日记归属日期
    timestamp = Column(String(10), default="")
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))

    def __repr__(self):
        return f"<Diary(id={self.id}, category={self.category})>"
