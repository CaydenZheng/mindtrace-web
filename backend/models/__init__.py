from database import Base

from models.user import User
from models.record import Record
from models.think_guidance import ThinkGuidance
from models.echo import Echo
from models.fault_snapshot import FaultSnapshot
from models.ai_evaluation import AIEvaluation
from models.guidance_feedback import GuidanceFeedback
from models.evaluation import (
    EvaluationAsset, EvaluationRun, EvaluationTask, EvaluationAttempt, EvaluationRegression, EvaluationReview,
)

# ===== 废弃模型已清理：Diary / ThinkingRecord / DailySummary / Settings / Reminder / Feedback
# 删除依据：alembic 迁移不依赖模型文件（迁移内建表），PG 已彻底移除，迁移参考价值归零

__all__ = [
    "Base",
    "User",
    "Record",
    "ThinkGuidance",
    "Echo",
    "FaultSnapshot",
    "AIEvaluation",
    "GuidanceFeedback",
    "EvaluationAsset",
    "EvaluationRun",
    "EvaluationTask",
    "EvaluationAttempt",
    "EvaluationRegression",
    "EvaluationReview",
]
