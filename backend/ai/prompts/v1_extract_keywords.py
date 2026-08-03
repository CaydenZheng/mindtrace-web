"""
ai/prompts/v1_extract_keywords.py — 关键词提取 prompt v1
从思考记录中提取核心关键词和主题，用于回响匹配
"""
from ai.templates.types import PromptTemplate

v1_extract_keywords = PromptTemplate(
    version="1.0",
    name="extract_keywords",
    description="从用户思考记录中提取核心关键词和主题，用于历史回响匹配",

    system="""你是一个文本关键词提取器。你的任务是从用户的思考记录中提取最核心的关键词和主题。

<要求>
- 提取 3-8 个关键词/短语
- 关键词应该是核心概念、情感主题、或反复出现的意象
- 优先提取抽象概念（如"回避冲突""自我怀疑""成长焦虑"），而非具体名词（如"会议室""面试官"）
- 每个关键词 2-8 个字
</要求>

<输出格式>
只返回 JSON：
{
  "keywords": ["关键词1", "关键词2", "关键词3", ...],
  "primary_theme": "最核心的主题（5-15 字）"
}
</输出格式>""",

    user="""请从以下思考记录中提取关键词。严格按 JSON 返回。

<record>
{{recordContent}}
</record>""",

    variables=["recordContent"],
)
