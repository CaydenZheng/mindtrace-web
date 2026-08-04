from schemas.auth import RegisterRequest, LoginRequest, TokenResponse, UserOut
from schemas.record import RecordCreate, RecordUpdate, RecordOut
from schemas.think_guidance import ThinkGuidanceOut, AnswerRequest, SummarizeRequest
from schemas.echo import EchoOut

# ===== 废弃 schema 已清理（2026-08-04，W7）：diary/thinking/summary/settings/reminder/feedback =====

__all__ = [
    "RegisterRequest", "LoginRequest", "TokenResponse", "UserOut",
    "RecordCreate", "RecordUpdate", "RecordOut",
    "ThinkGuidanceOut", "AnswerRequest", "SummarizeRequest",
    "EchoOut",
]
