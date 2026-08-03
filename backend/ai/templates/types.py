"""
ai/templates/types.py — Prompt 模板类型定义（对齐 TS 版 types.ts）
"""
from enum import Enum
from typing import List, Optional
from pydantic import BaseModel, Field


class PromptTemplate(BaseModel):
    """单个 prompt 模板"""
    version: str = Field(..., description="语义化版本，如 'v1.0'")
    name: str = Field(..., description="模板名，如 'generate_question'")
    description: str = Field(..., description="用途说明")
    system: str = Field(..., description="system prompt，支持 {{变量}} 插值")
    user: str = Field(..., description="user prompt，支持 {{变量}} 插值")
    variables: List[str] = Field(default_factory=list, description="此模板接受的变量列表")


class FilledPrompt(BaseModel):
    """填充后的完整 messages（可直接发给 LLM）"""
    messages: List[dict] = Field(default_factory=list)
    template_version: str = ""
    template_name: str = ""


class DepthLevel(str, Enum):
    surface = "surface"
    emotional = "emotional"
    identity = "identity"
    existential = "existential"


class GenerateQuestionOutput(BaseModel):
    """AI 生成反思问题的结构化输出"""
    question: str = Field(..., description="15-45 字的反思引导问题")
    focus_topic: str = Field(..., description="问题聚焦的核心主题（3-8 字）")
    depth: DepthLevel = Field(default=DepthLevel.surface)
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)


class AnalyzeAnswerOutput(BaseModel):
    """AI 分析回答的结构化输出"""
    summary: str = Field(..., description="回响——核心情绪/念头（25-40字）")
    perspective: str = Field(..., description="角度——旁观视角（35-55字）")
    suggestion: str = Field(..., description="痕迹——微小邀请或问题（20-40字）")
    follow_up_question: str = Field(default="", description="进一步追问（15-30字，可为空）")


class AIAction(str, Enum):
    ask = "ask"
    analyze = "analyze"
    summarize = "summarize"
    done = "done"


class AgentActionResponse(BaseModel):
    """Agent 循环 action 响应 — AI 返回决定下一步流程"""
    action: AIAction = Field(default=AIAction.ask)
    content: str = Field(default="", description="根据 action 输出的内容")
    reason: str = Field(default="", description="选择此 action 的原因")


class PromptExperiment(BaseModel):
    """实验变量配置"""
    id: str
    name: str
    variant_a: str = Field(..., alias="variantA")
    variant_b: str = Field(..., alias="variantB")
    traffic_split: dict = Field(default_factory=lambda: {"A": 50, "B": 50})
    status: str = "running"
    winner: Optional[str] = None
    created_at: str = ""

    class Config:
        populate_by_name = True
