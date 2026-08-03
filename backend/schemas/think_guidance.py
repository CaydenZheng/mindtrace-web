"""
schemas/think_guidance.py — 思考引导 Pydantic schema
"""
from typing import Optional, List, Dict, Any
from pydantic import BaseModel, Field


class AnswerRequest(BaseModel):
    """用户回答某个引导问题"""
    question_index: int = Field(0, ge=0, description="回答第几个问题（0=主问题, 1/2=延伸问题）")
    answer: str = Field(..., min_length=1, description="用户的回答")


class SummarizeRequest(BaseModel):
    """请求生成洞察总结"""
    pass


class QuestionItem(BaseModel):
    text: str
    style: str = "explore"  # explore | connect | challenge | perspective
    answer: Optional[str] = None
    follow_up: Optional[str] = None


class InsightSummary(BaseModel):
    mirror: str = ""
    blind_spot: str = ""
    thread: str = ""


class ThinkGuidanceOut(BaseModel):
    id: str
    record_id: str
    user_id: str
    questions: List[Dict[str, Any]] = []
    insight_summary: Optional[Dict[str, Any]] = None
    harness_score: float = 0.0
    status: str = "pending"  # pending | answered | summarized
    created_at: str

    class Config:
        from_attributes = True
