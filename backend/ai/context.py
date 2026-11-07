"""
ai/context.py — 记录上下文装配（长记录分段概述管线）

统一入口 get_record_context(record, db)：
- 记录 <= CONTENT_BUDGET 字符 → 直接返回原文
- 超长 → 有缓存（record.ai_summary）则用缓存；
        无缓存则调用 v1_condense_record 概述并落库缓存；
        概述失败 → 降级返回原文前 CONTENT_BUDGET 字（保底，不阻塞主流程）
"""
import json
from typing import Optional
from fastapi import HTTPException

from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from concurrency import guard_record
from ai.client import call_ai_with_retry, TOKENS_CONDENSE
from ai.harness import extract_json, is_json_truncated, _try_repair_truncated_json
from ai.anonymize import anonymize_text, anonymize_messages
from ai.prompts.registry import fill_template

# 超过该长度的记录触发概述
CONTENT_BUDGET = 2000
# 概述失败时的降级长度
FALLBACK_BUDGET = 2000
# 概述后附带原文结尾的长度（保留落点情绪）
TAIL_BUDGET = 500


def _format_summary_for_prompt(summary: dict) -> str:
    """把概述 JSON 格式化为可读文本"""
    parts = []
    essence = summary.get("essence", "")
    if essence:
        parts.append(f"【整体脉络】{essence}")

    details = summary.get("key_details", [])
    if details:
        parts.append(f"【具体细节】{'；'.join(str(d) for d in details)}")

    moments = summary.get("raw_moments", [])
    if moments:
        parts.append(f"【原文关键句】{'；'.join(str(m) for m in moments)}")

    unresolved = summary.get("unresolved", [])
    if unresolved:
        parts.append(f"【未解决的问题】{'；'.join(str(u) for u in unresolved)}")

    return "\n".join(parts)


async def get_record_context(record, db: Session, sensitive_words: Optional[list] = None) -> str:
    """返回记录上下文（原文或概述+结尾），供各 AI 功能作为 <record> 输入。

    原文不变；概述基于脱敏内容生成并缓存，读取旧缓存时也按当前敏感词再次脱敏。
    """
    content = anonymize_text(record.content or "", sensitive_words)
    if not content:
        return ""

    # 未超预算：直接原文
    if len(content) <= CONTENT_BUDGET:
        return content

    # 超长：优先用缓存
    if record.ai_summary:
        return anonymize_text(f"{record.ai_summary}\n\n<原文结尾>\n{content[-TAIL_BUDGET:]}", sensitive_words)

    record_id, user_id, revision = record.id, record.user_id, record.revision
    # 无缓存：调用概述
    filled = fill_template("condense_record", {"recordContent": content})
    if not filled:
        return content[:FALLBACK_BUDGET]

    raw, _ = await call_ai_with_retry(
        anonymize_messages(filled.messages, sensitive_words), max_tokens=TOKENS_CONDENSE, json_object=True, reasoning_effort="low"
    )
    if not raw:
        return content[:FALLBACK_BUDGET]

    parsed = extract_json(raw)
    if not parsed and is_json_truncated(raw):
        partial = _try_repair_truncated_json(raw)
        parsed = partial if partial and partial.get("essence") else None

    if parsed and isinstance(parsed.get("essence"), str) and parsed["essence"].strip():
        if any(not isinstance(parsed.get(key, []), list) for key in ("key_details", "raw_moments", "unresolved")):
            return content[:FALLBACK_BUDGET]
        summary_text = _format_summary_for_prompt(parsed)
        try:
            guard_record(db, record_id, user_id, revision, values={"ai_summary": summary_text})
            db.commit()
        except HTTPException:
            raise
        except Exception as e:
            db.rollback()
            print(f"[Context] 概述缓存保存失败: {type(e).__name__}")
        return anonymize_text(f"{summary_text}\n\n<原文结尾>\n{content[-TAIL_BUDGET:]}", sensitive_words)

    # 概述输出不可用：降级为原文截断
    return content[:FALLBACK_BUDGET]
