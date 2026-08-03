"""
models/fault_snapshot.py — 故障快照模型
保存 AI 调用失败时的请求参数、错误信息、用户行为时间线
"""
from datetime import datetime, timezone
from sqlalchemy import Column, String, DateTime, Text
from database import Base


class FaultSnapshot(Base):
    __tablename__ = "fault_snapshots"

    id = Column(String(64), primary_key=True, index=True)
    user_id = Column(String(64), nullable=False, index=True)
    request_type = Column(String(20), nullable=False)  # "generate" | "analyze"
    error_message = Column(Text, default="")
    messages_preview = Column(Text, default="")  # 请求 messages 截断
    retry_count = Column(String(10), default="0")
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))

    def __repr__(self):
        return f"<FaultSnapshot(id={self.id}, type={self.request_type})>"
