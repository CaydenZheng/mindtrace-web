"""
schemas/thinking.py — 思考记录 Pydantic schema
"""
from typing import Optional
from pydantic import BaseModel, Field


class ThinkingCreate(BaseModel):
    question: str = Field(..., min_length=1)
    answer: str = Field(default="")
    ai_analysis: str = Field(default="")
    is_answered: bool = Field(default=False)


class ThinkingUpdate(BaseModel):
    question: Optional[str] = None
    answer: Optional[str] = None
    ai_analysis: Optional[str] = None
    is_answered: Optional[bool] = None


class ThinkingOut(BaseModel):
    id: str
    user_id: str
    question: str
    answer: str
    ai_analysis: str
    is_answered: bool
    timestamp: str
    created_at: str
    updated_at: str

    class Config:
        from_attributes = True
