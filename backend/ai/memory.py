"""
ai/memory.py — 记忆压缩服务
短期记忆：前端维护 conversationHistory（最多 6 轮）
长期记忆：压缩为 50 字用户画像，存储在 User.memory 字段
"""
from ai.prompts.registry import fill_template
from ai.client import call_ai


async def compress_memory(conversation_history: str) -> str:
    """
    将对话历史压缩为 50 字以内的用户画像摘要
    """
    filled = fill_template("summarize_memory", {
        "conversationHistory": conversation_history,
    })
    if not filled:
        return ""

    result = await call_ai(filled.messages)
    if result:
        # 截取前 100 字
        return result.strip()[:100]
    return ""


def build_system_prompt_with_memory(
    base_system_prompt: str,
    user_profile: str = "",
    recent_summary: str = "",
) -> str:
    """
    在 system prompt 中注入用户记忆
    替换模板占位符 {{userProfile}} 和 {{recentSummary}}
    """
    prompt = base_system_prompt
    if user_profile:
        injected = f"[用户画像]\n{user_profile}\n\n"
        # 在 system prompt 开头注入
        prompt = injected + prompt
    if recent_summary:
        prompt = prompt.replace("{{recentSummary}}", recent_summary)
    return prompt
