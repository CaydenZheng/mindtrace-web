"""
ai/tones.py — AI 语气偏好映射（接入 User.preferences.ai_tone）

设置页四种语气（gentle/inspiring/professional/concise）映射为
注入 v3 模板 system prompt 的语气指令。未设置或未知值返回空串（不注入）。
"""
from typing import Optional

TONE_INSTRUCTIONS = {
    "gentle": (
        "语气温柔共情：多用\"我看见\"\"我感受到\"的陪伴式表达，措辞温和，"
        "给足安全感，像深夜里一盏安静的光。"
    ),
    "inspiring": (
        "语气启发引导：每个回应都要让用户感到\"原来还能这样想\"，"
        "问题更锐利、更有启发性，点燃用户的思考欲望。"
    ),
    "professional": (
        "语气专业冷静：表达克制、准确、有条理，减少情绪化修辞，"
        "像一位冷静而有洞察力的观察者。"
    ),
    "concise": (
        "语气简洁直接：用最少的字说清楚，不铺垫、不重复，"
        "问题短而有力，不浪费用户的时间。"
    ),
}


def get_tone_instruction(preferences) -> str:
    """从 User.preferences 读取 ai_tone 并返回语气指令（无设置返回空串）。"""
    if not preferences or not isinstance(preferences, dict):
        return ""
    tone = preferences.get("ai_tone", "")
    return TONE_INSTRUCTIONS.get(tone, "")
