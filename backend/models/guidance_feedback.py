"""Author feedback and idempotent, per-question regeneration attempts."""
from datetime import datetime, timezone

from sqlalchemy import Column, DateTime, Integer, JSON, String

from database import Base


class GuidanceFeedback(Base):
    __tablename__ = "guidance_feedback_events"

    id = Column(String(64), primary_key=True)
    user_id = Column(String(64), nullable=False, index=True)
    record_id = Column(String(64), nullable=False, index=True)
    guidance_id = Column(String(64), nullable=False, index=True)
    question_index = Column(Integer, nullable=False)
    action = Column(String(20), nullable=False)
    status = Column(String(20), nullable=False)
    request = Column(JSON, nullable=False)
    source_question = Column(JSON, nullable=False)
    result_guidance_id = Column(String(64), nullable=True, index=True)
    result_question = Column(JSON, nullable=True)
    comparison = Column(String(20), nullable=True)
    comparison_history = Column(JSON, nullable=False, default=list)
    revision = Column(Integer, nullable=False, default=0, server_default="0")
    trace_id = Column(String(64), nullable=True)
    metrics = Column(JSON, nullable=True)
    error_code = Column(String(40), nullable=True)
    client_elapsed_ms = Column(Integer, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
