"""
schemas/reminder.py — 提醒配置 Pydantic schema
"""
from typing import Optional
from pydantic import BaseModel, Field


class ReminderUpdate(BaseModel):
    config_json: Optional[str] = None  # JSON 字符串


class ReminderOut(BaseModel):
    id: str
    user_id: str
    config_json: str
    created_at: str
    updated_at: str

    class Config:
        from_attributes = True
