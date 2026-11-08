"""
schemas/record.py — 思考记录 Pydantic schema
"""
from typing import Optional, List
from pydantic import BaseModel, Field


class RecordCreate(BaseModel):
    title: str = Field(default="", max_length=200, description="标题（可选）")
    content: str = Field(..., min_length=1, description="记录内容")
    record_date: str = Field(default="", description="归属日期 YYYY-MM-DD，默认当天")


class RecordUpdate(BaseModel):
    revision: int = Field(..., ge=0, strict=True, description="读取记录时的版本，过期保存返回 409")
    title: Optional[str] = Field(None, max_length=200, description="更新标题")
    content: Optional[str] = Field(None, description="更新内容")
    record_date: Optional[str] = Field(None, description="更新日期")


class RecordOut(BaseModel):
    id: str
    revision: int
    user_id: str
    title: str = ""
    content: str
    record_date: str = ""
    keywords: List[str] = []
    is_deleted: bool = False
    has_guidance: bool = False  # 是否已有思考引导（主页列表“可引导”标记用）
    created_at: str
    updated_at: str

    class Config:
        from_attributes = True
