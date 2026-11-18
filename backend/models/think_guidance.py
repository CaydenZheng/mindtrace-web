"""
models/think_guidance.py — 思考引导记录模型
替代原 thinking.py，重构为新的问答数据结构
"""
import uuid
from datetime import datetime, timezone
from sqlalchemy import Column, String, DateTime, Text, Float, JSON, Integer
from database import Base


class ThinkGuidance(Base):
    __tablename__ = "think_guidances"

    id = Column(String(64), primary_key=True, index=True, default=lambda: str(uuid.uuid4()))
    record_id = Column(String(64), nullable=False, index=True)
    user_id = Column(String(64), nullable=False, index=True)
    revision = Column(Integer, nullable=False, default=0, server_default="0")
    # questions: [{"text": "问题", "style": "explore|connect|challenge|perspective", "answer": "用户回答", "follow_up": "追问内容"}]
    questions = Column(JSON, default=list)
    # Frozen sanitized inputs; legacy rows remain unknown, never reconstructed from edited records.
    generation_snapshot = Column(JSON, nullable=True)
    # insight_summary: {"mirror": "", "blind_spot": "", "thread": ""}
    insight_summary = Column(JSON, default=None)
    harness_score = Column(Float, default=0.0)
    status = Column(String(20), default="pending")  # pending | answered | summarized
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))

    def __repr__(self):
        return f"<ThinkGuidance(id={self.id}, record_id={self.record_id}, status={self.status})>"
