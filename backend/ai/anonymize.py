"""
ai/anonymize.py — 出站脱敏（发送前脱敏）

用户自填敏感词，在记录内容发送给 AI 前替换为占位符。
- 仅作用于出站文本（内存内替换），不修改数据库原文
- 系统不内置默认敏感词：sensitive_words 为空列表 = 不替换任何内容
- re.escape 防止用户输入正则特殊字符造成注入；长词优先避免子串覆盖
"""
import re
from typing import List, Optional

# 占位符：AI 可读性好、用户一眼可见
PLACEHOLDER = "【已脱敏】"

# 单敏感词最大长度 / 最多数量（防滥用）
MAX_WORD_LEN = 50
MAX_WORDS = 100


def normalize_words(words: Optional[List[str]]) -> List[str]:
    """规范化敏感词列表：trim、去空串、去重、长度限制、数量上限"""
    seen = set()
    result: List[str] = []
    for w in words or []:
        if not isinstance(w, str):
            continue
        w = w.strip()
        if not w or len(w) > MAX_WORD_LEN or w in seen:
            continue
        seen.add(w)
        result.append(w)
        if len(result) >= MAX_WORDS:
            break
    return result


def anonymize_text(text: str, words: Optional[List[str]]) -> str:
    """将 text 中命中的敏感词替换为 PLACEHOLDER；无敏感词/未命中时原样返回。

    - 子串匹配（用户填什么就换什么），大小写不敏感
    - 长词优先替换，避免子串覆盖（如「手机号」先于「手机」）
    """
    if not text:
        return text
    normalized = normalize_words(words)
    if not normalized:
        return text
    for word in sorted(normalized, key=len, reverse=True):
        text = re.sub(re.escape(word), PLACEHOLDER, text, flags=re.IGNORECASE)
    return text


def get_sensitive_words(user) -> List[str]:
    """从用户 preferences 读取规范化后的敏感词列表（各路由统一入口）"""
    prefs = user.preferences or {}
    if prefs.get("anonymize") is not True:
        return []
    return normalize_words(prefs.get("sensitive_words", []))


def anonymize_messages(messages: list, words: Optional[List[str]]) -> list:
    """Final outbound pass, including answers, profiles and cached summaries."""
    return [{**m, "content": anonymize_text(m.get("content", ""), words)} for m in messages]
