"""
schemas/feedback.py — 反馈 Pydantic schema
"""
from typing import Optional
from pydantic import BaseModel, Field


class FeedbackCreate(BaseModel):
    content: str = Field(..., min_length=1)
    contact: str = Field(default="")


class FeedbackOut(BaseModel):
    id: str
    user_id: str
    content: str
    contact: str
    status: str
    created_at: str
    updated_at: str

    class Config:
        from_attributes = True
