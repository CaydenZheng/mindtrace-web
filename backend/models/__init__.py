from database import Base

from models.user import User
from models.record import Record
from models.think_guidance import ThinkGuidance
from models.echo import Echo
from models.fault_snapshot import FaultSnapshot
from models.ai_evaluation import AIEvaluation

# ===== 以下模型已废弃，保留文件用于数据迁移参考 =====
# from models.diary import Diary
# from models.thinking import ThinkingRecord
# from models.summary import DailySummary
# from models.settings import Settings
# from models.reminder import Reminder
# from models.feedback import Feedback

__all__ = [
    "Base",
    "User",
    "Record",
    "ThinkGuidance",
    "Echo",
    "FaultSnapshot",
    "AIEvaluation",
]
