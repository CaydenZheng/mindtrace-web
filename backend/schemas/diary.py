"""
schemas/diary.py — 日记 Pydantic schema
"""
from typing import Optional
from pydantic import BaseModel, Field


class DiaryCreate(BaseModel):
    title: str = Field(default="", max_length=200)
    content: str = Field(..., min_length=1)
    category: str = Field(default="开心的事", max_length=50)
    mood: str = Field(default="neutral", max_length=20)
    record_date: str = Field(default="", description="日记归属日期 YYYY-MM-DD，空则为当天")


class DiaryUpdate(BaseModel):
    title: Optional[str] = Field(default=None, max_length=200)
    content: Optional[str] = Field(default=None, min_length=1)
    category: Optional[str] = Field(default=None, max_length=50)
    mood: Optional[str] = Field(default=None, max_length=20)


class DiaryOut(BaseModel):
    id: str
    user_id: str
    title: str
    content: str
    category: str
    mood: str
    record_date: str
    timestamp: str
    created_at: str
    updated_at: str

    class Config:
        from_attributes = True
