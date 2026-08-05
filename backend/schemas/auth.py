"""
schemas/auth.py — 认证相关 Pydantic schema
"""
from typing import List, Optional

from pydantic import BaseModel, Field


class RegisterRequest(BaseModel):
    username: str = Field(..., min_length=3, max_length=50, description="用户名")
    password: str = Field(..., min_length=6, max_length=128, description="密码（6-128位）")
    nickname: str = Field(default="", max_length=100, description="昵称（可选）")


class LoginRequest(BaseModel):
    username: str = Field(..., min_length=3, max_length=50, description="用户名")
    password: str = Field(..., min_length=6, max_length=128, description="密码")


class TokenResponse(BaseModel):
    access_token: str = Field(..., description="JWT access token")
    token_type: str = Field(default="bearer", description="Token 类型")
    user: Optional["UserOut"] = Field(default=None, description="用户信息（可选）")


class UserOut(BaseModel):
    id: str
    username: str
    nickname: str
    is_active: bool
    preferences: Optional[dict] = None
    created_at: str

    class Config:
        from_attributes = True


class PreferencesUpdate(BaseModel):
    ai_tone: Optional[str] = Field(None, description="AI 语气: gentle | inspiring | professional | concise")
    auto_guidance: Optional[bool] = Field(None, description="自动生成思考引导")
    anonymize: Optional[bool] = Field(None, description="发送前脱敏")
    sensitive_words: Optional[List[str]] = Field(None, description="自定义敏感词列表（发送前脱敏用）")
    max_tokens: Optional[dict] = Field(None, description="AI 五功能 max_tokens 覆盖（key: generate_questions/follow_up/summarize/echo/profile）")


class DeleteAccountRequest(BaseModel):
    password: str = Field(..., min_length=6, max_length=128, description="密码确认（防误删）")


class UpdateProfileRequest(BaseModel):
    username: Optional[str] = Field(None, min_length=3, max_length=50, description="新用户名（唯一）")
    nickname: Optional[str] = Field(None, max_length=100, description="新昵称")
