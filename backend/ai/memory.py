"""
ai/memory.py — 记忆压缩服务
短期记忆：前端维护 conversationHistory（最多 6 轮）
长期记忆：压缩为 50 字用户画像，存储在 User.memory 字段
"""
from ai.prompts.registry import fill_template
from ai.client import call_ai_with_retry
from ai.anonymize import anonymize_messages
from ai.safety import check_safety


async def compress_memory(conversation_history: str, sensitive_words=None) -> str:
    """
    将对话历史压缩为 50 字以内的用户画像摘要
    """
    filled = fill_template("summarize_memory", {
        "conversationHistory": conversation_history,
    })
    if not filled:
        return ""

    result, _ = await call_ai_with_retry(anonymize_messages(filled.messages, sensitive_words or []))
    if isinstance(result, str):
        text = result.strip()
        if (0 < len(text) <= 50 and not text.startswith(("{", "[", "```", '"'))
                and check_safety(text).safe):
            return text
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
