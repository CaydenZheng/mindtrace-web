"""
schemas/record.py — 思考记录 Pydantic schema
"""
import re
from datetime import date
from typing import Annotated, Optional, List
from pydantic import AfterValidator, BaseModel, Field, field_validator


def validate_content(value: str) -> str:
    if not value.strip():
        raise ValueError("记录正文不能只包含空白字符")
    return value  # Preserve intentional whitespace and line breaks.


def validate_record_date(value: str) -> str:
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise ValueError("日期必须为 YYYY-MM-DD")
    date.fromisoformat(value)  # Includes leap years, month lengths and year zero.
    return value


RecordContent = Annotated[str, AfterValidator(validate_content)]
RecordDate = Annotated[str, AfterValidator(validate_record_date)]


class RecordCreate(BaseModel):
    title: str = Field(default="", max_length=200, description="标题（可选）")
    content: RecordContent = Field(..., min_length=1, description="记录内容")
    record_date: RecordDate = Field(default_factory=lambda: date.today().isoformat(), description="归属日期 YYYY-MM-DD，默认当天")

    @field_validator("record_date", mode="before")
    @classmethod
    def default_date(cls, value):
        # Existing create clients send an empty string for the default date.
        return date.today().isoformat() if value == "" else value


class RecordUpdate(BaseModel):
    revision: int = Field(..., ge=0, strict=True, description="读取记录时的版本，过期保存返回 409")
    title: Optional[str] = Field(None, max_length=200, description="更新标题")
    content: Optional[RecordContent] = Field(None, description="更新内容；省略则保留")
    record_date: Optional[RecordDate] = Field(None, description="更新日期；省略则保留，不能清空")

    @field_validator("content", "record_date", mode="before")
    @classmethod
    def reject_explicit_null(cls, value):
        if value is None:
            raise ValueError("正文和日期不能为 null；不修改时请省略字段")
        return value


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
