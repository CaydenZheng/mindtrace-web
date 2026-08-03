"""
models/ai_evaluation.py — AI 评估记录模型
持久化每次 harness 评分结果
"""
from datetime import datetime, timezone
from sqlalchemy import Column, String, DateTime, Text, Float
from database import Base


class AIEvaluation(Base):
    __tablename__ = "ai_evaluations"

    id = Column(String(64), primary_key=True, index=True)
    user_id = Column(String(64), nullable=False, index=True)
    request_type = Column(String(20), nullable=False)  # "generate" | "analyze"
    template_name = Column(String(50), default="")
    template_version = Column(String(20), default="")
    score = Column(Float, default=0.0)
    level = Column(String(10), default="black")  # white | gray | black
    details_json = Column(Text, default="{}")  # EvaluationDetails JSON
    latency_ms = Column(String(20), default="0")
    attempts = Column(String(10), default="1")
    fallback_used = Column(String(5), default="false")
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))

    def __repr__(self):
        return f"<AIEvaluation(id={self.id}, score={self.score})>"
