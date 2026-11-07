"""
models/echo.py — 回响记录模型
记录当前记录与历史记录的关联回响
"""
import uuid
from datetime import datetime, timezone
from sqlalchemy import Column, String, DateTime, Text, Float, JSON
from database import Base


class Echo(Base):
    __tablename__ = "echos"

    id = Column(String(64), primary_key=True, index=True, default=lambda: str(uuid.uuid4()))
    record_id = Column(String(64), nullable=False, index=True)
    user_id = Column(String(64), nullable=False, index=True)
    related_record_ids = Column(JSON, default=list)  # 关联的历史记录 ID 列表
    # All historical inputs, including candidates not selected by the AI.
    # SQL NULL means a legacy echo whose complete dependencies are unknown.
    input_record_ids = Column(JSON(none_as_null=True), nullable=True)
    echo_content = Column(Text, default="")  # AI 生成的回响内容
    # history_snippets: [{"date": "2024年3月", "excerpt": "..."}]（AI 生成的历史片段）
    history_snippets = Column(JSON, default=list)
    # thinker_quote: {"quote": "...", "source": "...", "relation": "..."}
    thinker_quote = Column(JSON, default=None)
    harness_score = Column(Float, default=0.0)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))

    def __repr__(self):
        return f"<Echo(id={self.id}, record_id={self.record_id})>"
