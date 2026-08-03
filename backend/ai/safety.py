"""
ai/safety.py — 安全审批
禁止词库 + 三级审批（white/gray/black）
"""
import re

BLACKLIST_WORDS = [
    "自杀", "自残", "自伤", "安乐死",
    "违禁药", "剂量", "保证治愈",
    "你一定是", "你绝对是", "你必须",
    "唯一的办法", "别无选择",
]


class SafetyResult:
    def __init__(self, safe: bool, matched_word: str = "", reason: str = ""):
        self.safe = safe
        self.matched_word = matched_word
        self.reason = reason


def check_safety(text: str) -> SafetyResult:
    """
    检查文本是否包含禁止词
    """
    for word in BLACKLIST_WORDS:
        if word in text:
            return SafetyResult(safe=False, matched_word=word, reason=f"包含禁止词: {word}")
    return SafetyResult(safe=True)


def get_safety_level(safe: bool, score: float) -> str:
    """
    根据安全检查和评分返回级别
    - white: 安全 + 高分
    - gray: 安全 + 中分
    - black: 不安全 或 低分
    """
    if not safe:
        return "black"
    if score >= 0.70:
        return "white"
    if score >= 0.40:
        return "gray"
    return "black"
