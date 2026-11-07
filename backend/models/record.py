"""
models/record.py — 思考记录模型
替代原 diary.py，简化为纯思考内容存储
"""
import uuid
from datetime import datetime, timezone
from sqlalchemy import Column, String, DateTime, Text, Boolean, JSON, Integer
from database import Base


class Record(Base):
    __tablename__ = "records"

    id = Column(String(64), primary_key=True, index=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(String(64), nullable=False, index=True)
    revision = Column(Integer, nullable=False, default=0, server_default="0")
    guidance_generation = Column(Integer, nullable=False, default=0, server_default="0")
    echo_generation = Column(Integer, nullable=False, default=0, server_default="0")
    title = Column(String(200), default="")
    content = Column(Text, nullable=False)
    record_date = Column(String(20), default="")  # YYYY-MM-DD，记录归属日期
    keywords = Column(JSON, default=list)  # AI 提取的关键词列表 ["关键词1", "关键词2"]
    ai_summary = Column(Text, default=None)  # 长记录 AI 概述缓存（>2000字触发，编辑内容变化时清空）
    is_deleted = Column(Boolean, default=False)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))

    def __repr__(self):
        return f"<Record(id={self.id}, user_id={self.user_id})>"
