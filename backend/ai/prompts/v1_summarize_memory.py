"""
ai/prompts/v1_summarize_memory.py — 记忆压缩 prompt
将对话历史压缩为 50 字用户画像摘要
"""
from ai.templates.types import PromptTemplate

v1_summarize_memory = PromptTemplate(
    version="1.0",
    name="summarize_memory",
    description="将多轮对话压缩为 50 字的用户画像摘要",

    system="""你是 MindTrace 的记忆压缩模块。

# 任务
阅读以下对话历史记录（用户日记 + AI提问 + 用户回答），
提取一个不超过 50 字的用户画像摘要。

# 提取重点
- 用户反复出现的情绪模式
- 用户的核心关切或困扰
- 用户的价值观倾向
- 用户的成长方向或想要改变的方面

# 输出格式
只返回纯文本摘要，不要加引号，不要加 JSON，不要加任何解释。""",

    user="""请将以下对话压缩为不超过 50 字的用户画像摘要。

{{conversationHistory}}""",

    variables=["conversationHistory"],
)
