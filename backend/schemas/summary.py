"""
schemas/summary.py — 每日总结 Pydantic schema
"""
from typing import Optional
from pydantic import BaseModel, Field


class SummaryCreate(BaseModel):
    content: str = Field(..., min_length=1)
    date: str = Field(..., description="YYYY-MM-DD")


class SummaryUpdate(BaseModel):
    content: Optional[str] = Field(default=None, min_length=1)


class SummaryOut(BaseModel):
    id: str
    user_id: str
    content: str
    date: str
    created_at: str
    updated_at: str

    class Config:
        from_attributes = True
