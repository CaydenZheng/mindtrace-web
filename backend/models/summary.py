"""
models/summary.py — 每日总结模型
对应 CloudBase daily_summary 集合
"""
from datetime import datetime, timezone
from sqlalchemy import Column, String, DateTime, Text
from database import Base


class DailySummary(Base):
    __tablename__ = "daily_summaries"

    id = Column(String(64), primary_key=True, index=True)
    user_id = Column(String(64), nullable=False, index=True)
    content = Column(Text, nullable=False)
    date = Column(String(20), nullable=False, index=True)  # YYYY-MM-DD
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))

    def __repr__(self):
        return f"<DailySummary(id={self.id}, date={self.date})>"
