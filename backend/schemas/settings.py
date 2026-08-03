"""
schemas/settings.py — 系统设置 Pydantic schema
"""
from typing import Optional
from pydantic import BaseModel, Field


class SettingsUpdate(BaseModel):
    theme: Optional[str] = Field(default=None, pattern="^(light|dark|auto)$")
    language: Optional[str] = Field(default=None, pattern="^(zh-CN|en-US)$")
    data_backup: Optional[bool] = None


class SettingsOut(BaseModel):
    id: str
    user_id: str
    theme: str
    language: str
    data_backup: bool
    created_at: str
    updated_at: str

    class Config:
        from_attributes = True
