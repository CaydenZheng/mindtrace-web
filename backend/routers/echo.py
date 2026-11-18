"""
routers/echo.py — 回响功能路由
"""
import json
import time
import re
import uuid
from datetime import datetime, timezone
from typing import List

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from concurrency import guard_record
from database import get_db
from models.echo import Echo
from models.record import Record
from models.user import User
from schemas.echo import EchoOut
from middleware.auth import get_current_user
from utils import fmt_datetime
from ai.client import call_ai_with_retry, TOKENS_ECHO, TOKENS_KEYWORDS, resolve_max_tokens
from ai.anonymize import anonymize_text, get_sensitive_words, anonymize_messages
from ai.harness import (
    extract_json,
    is_json_truncated,
    _try_repair_truncated_json,
    _extract_keywords,
    clip_by_sentence,
)
from ai.prompts.registry import fill_template
from ai.hooks import HookContext, create_default_pipeline
from ai.tones import get_tone_instruction
from ai.output import validate_output, EchoOutput
from ai.telemetry import save_outcome
from ai.retrieval import rank_records, excerpt, source_parts
from ai.grounding import reflection_issues
from ai.tracing import artifact, record as trace_event, traced

# 回响端点独立 Hook 管线（echo 与 generate/analyze 限流分桶）
_echo_pipeline = create_default_pipeline()

# connection 字数上限（与 mirror 对齐）
MAX_ECHO_CONNECTION = 200

# 停用词（规则关键词提取兜底用）
_STOPWORDS = {
    "今天", "昨天", "明天", "觉得", "感觉", "自己", "我们", "他们", "这个", "那个",
    "什么", "怎么", "为什么", "因为", "所以", "但是", "然后", "还是", "就是", "现在",
    "时候", "一下", "一个", "没有", "不是", "真的", "有点", "有些", "一些", "可以",
    "应该", "可能", "知道", "希望", "开始", "已经", "一直", "如果", "的话", "事情",
    "问题", "以后", "之前", "一种", "这样", "那样", "于是", "其实", "也许", "大概",
}

router = APIRouter(prefix="/api/echo", tags=["回响"])


def _source(record, query=""):
    return {"record_id": record.id, "title": record.title or "",
            "date": record.record_date or "", "excerpt": excerpt(record.content or "", query),
            "verified": True}


def _to_out(e: Echo, db: Session) -> EchoOut:
    # Rebuild legacy snippets from owned, live records; model text is never a source.
    records = db.query(Record).filter(Record.id.in_(e.related_record_ids or []),
                                    Record.user_id == e.user_id, Record.is_deleted == False).all()
    by_id = {r.id: r for r in records}
    sources = [_source(by_id[rid], e.echo_content or "")
               for rid in dict.fromkeys(e.related_record_ids or []) if rid in by_id]
    for source in sources:
        for saved in e.history_snippets or []:
            if (isinstance(saved, dict) and saved.get("record_id") == source["record_id"]
                    and isinstance(saved.get("excerpt"), str) and saved["excerpt"]
                    and saved["excerpt"] in (by_id[source["record_id"]].content or "")):
                source["excerpt"] = saved["excerpt"]
                break
    return EchoOut(
        id=e.id,
        record_id=e.record_id,
        user_id=e.user_id,
        related_record_ids=[s["record_id"] for s in sources],
        echo_content=e.echo_content or "",
        history_snippets=sources,
        thinker_quote=None,
        harness_score=e.harness_score or 0.0,
        created_at=fmt_datetime(e.created_at),
    )


@router.get("/record/{record_id}", response_model=List[EchoOut])
def list_echos_by_record(
    record_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """获取某条记录的所有回响"""
    echos = (
        db.query(Echo)
        .filter(
            Echo.record_id == record_id,
            Echo.user_id == current_user.id,
        )
        .order_by(Echo.created_at.desc())
        .all()
    )
    return [_to_out(e, db) for e in echos]


@router.get("/{echo_id}", response_model=EchoOut)
def get_echo(
    echo_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """获取单条回响"""
    echo = (
        db.query(Echo)
        .filter(Echo.id == echo_id, Echo.user_id == current_user.id)
        .first()
    )
    if not echo:
        raise HTTPException(status_code=404, detail="回响不存在")
    return _to_out(echo, db)


@router.post("/generate/{record_id}")
@traced("generate_echo")
async def generate_echo(
    record_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """为指定记录生成回响（关键词匹配 + AI 生成）

    返回：
    - 成功：EchoOut
    - 无匹配/匹配失败：{"empty": true, "message": ..., "scanned": N, "theme": ...}（不落库）
    """
    # 1. 加载当前记录
    record = db.query(Record).filter(
        Record.id == record_id,
        Record.user_id == current_user.id,
        Record.is_deleted == False,
    ).first()
    if not record:
        raise HTTPException(status_code=404, detail="记录不存在")

    user_id, record_revision, generation = current_user.id, record.revision, record.echo_generation

    # Hook 前置检查：回响端点补齐限流与内容长度保护
    ctx = HookContext(user_id=current_user.id, request_type="echo")
    ctx.metadata["records"] = [{"content": record.content}]
    ctx = await _echo_pipeline.run_pre(ctx)
    if ctx.should_abort:
        raise HTTPException(status_code=429, detail=ctx.abort_reason)

    started = time.monotonic()
    # 2. 提取当前记录的关键词（如果还没有）；AI 失败则规则提取兑底
    keywords = record.keywords or []
    extraction_failed = False
    sensitive_words = get_sensitive_words(current_user)
    if not keywords:
        keywords, extraction_failed = await _extract_and_save_keywords(record, db, sensitive_words)

    # 3. 匹配历史记录（全量 + 多维打分 + top8 候选）
    # 画像不能单独触发关联，也不作为回响的事实来源。
    user_profile_prompt = ""
    related_records = _match_related_records(record, keywords, db, current_user.id, current_user.memory)
    trace_event("retrieval_result", candidates=[{"id": r.id, "revision": r.revision} for r in related_records],
                keyword_extraction_failed=extraction_failed)

    # 4. 没有候选：返回空态（不落库），文案带真实数据
    if not related_records:
        scanned = db.query(Record).filter(
            Record.user_id == current_user.id,
            Record.is_deleted == False,
            Record.id != record.id,
        ).count()
        theme = (record.keywords or keywords or ["这些主题"])[0]
        if extraction_failed:
            message = "暂时无法分析记录内容，请稍后重试。"
        else:
            theme = (record.keywords or keywords or ["这些主题"])[0]
            message = (
                f"已尝试在最近 {scanned} 条记录中寻找关联，没有找到主题相近的。"
                f"多写几篇关于『{theme}』的记录，回响会更容易出现。"
            )
        trace_event("business_result", empty=True, reason="no_candidates", persisted=False)
        return {"empty": True, "message": message, "scanned": scanned, "theme": theme}

    # 5. 格式化相关记录
    related_records.sort(key=lambda r: (r.record_date or "", r.created_at, r.id))
    history_sources = _history_sources(related_records, sensitive_words, record.content)
    related_text = _format_related_records(related_records, sensitive_words, record.content,
                                           source_texts=history_sources)
    # Snapshot every input before any await/commit can expire or reload ORM objects.
    # Even an unselected candidate can influence the generated text and snippets.
    history_versions = [(r.id, r.revision) for r in related_records]
    source_snapshots = [_source(r, record.content) for r in related_records]
    # Display sources stay original; model windows and quote evidence share
    # the same text, redacted in full before any excerpt/window is selected.
    sources = source_parts(anonymize_text(record.content or "", sensitive_words), 6000)

    # 6. 调用 AI 生成回响（使用更大 max_tokens 避免截断）
    record_context = "\n[中间内容省略]\n".join(sources)
    filled = fill_template("echo", {
        "currentRecord": record_context,
        "relatedRecords": related_text,
        "userProfile": user_profile_prompt,
        "toneInstruction": get_tone_instruction(current_user.preferences),
    })
    if not filled:
        raise HTTPException(status_code=500, detail="回响模板未找到")

    raw, attempts = await call_ai_with_retry(anonymize_messages(filled.messages, sensitive_words), max_tokens=resolve_max_tokens("echo", current_user.preferences), json_object=True)
    parsed = validate_output(raw, EchoOutput)
    if parsed is not None and parsed["selected_indices"] and not parsed["connection"].strip():
        parsed = None
    issues = []
    if parsed is not None:
        indices = parsed["selected_indices"]
        if len(set(indices)) > 3 or any(i < 1 or i > len(history_sources) for i in indices):
            issues = ["invalid_selection"]
        else:
            issues = reflection_issues(parsed["connection"], sources + [history_sources[i - 1] for i in indices])
        if issues:
            parsed = None
    save_outcome(db, current_user.id, "echo", filled, started, attempts,
                 accepted=parsed is not None, checks=issues,
                 commit=parsed is None,
                 error=None if parsed else ("AI output rejected" if raw else "AI unavailable"))
    if parsed is None:
        raise HTTPException(status_code=502, detail="AI 返回内容未通过校验，请重试")
    echo_content = parsed["connection"]
    thinker_quote = None
    # Deduplicate and discard invalid indices; never retain unselected candidates.
    selected_indices = list(dict.fromkeys(i for i in parsed["selected_indices"] if 1 <= i <= len(related_records)))

    # The first guard acquires SQLite's write lock. Check all historical inputs
    # and publish in that same short transaction, including empty AI results.
    guard_record(db, record_id, user_id, record_revision,
                 generation=("echo_generation", generation))
    for history_id, history_revision in history_versions:
        guard_record(db, history_id, user_id, history_revision)

    # 7.1 AI 语义筛选：关联列表只保留选中项，输入依赖保留完整候选。
    selected_record_ids = [history_versions[i - 1][0] for i in selected_indices]
    # selected_indices 为空数组（AI 认为都不相关）→ 空态
    if not selected_indices:
        db.commit()
        trace_event("business_result", empty=True, reason="model_selected_none", persisted=False)
        scanned = db.query(Record).filter(
            Record.user_id == current_user.id,
            Record.is_deleted == False,
            Record.id != record.id,
        ).count()
        theme = (record.keywords or keywords or ["这些主题"])[0]
        message = (
            f"已尝试在最近 {scanned} 条记录中寻找关联，没有找到主题相近的。"
            f"多写几篇关于『{theme}』的记录，回响会更容易出现。"
        )
        return {"empty": True, "message": message, "scanned": scanned, "theme": theme}

    # 7.3 字数硬上限：connection ≤ 200 字，按句边界裁剪
    if echo_content:
        clipped = clip_by_sentence(echo_content, MAX_ECHO_CONNECTION)
        if clipped != echo_content:
            print(f"[Echo] connection 超长裁剪: {len(echo_content)}→{len(clipped)} 字")
        echo_content = clipped

    history_snippets = [source_snapshots[i - 1] for i in selected_indices]

    # 8. 存储回响
    echo = Echo(
        id=str(uuid.uuid4()),
        record_id=record_id,
        user_id=user_id,
        related_record_ids=selected_record_ids,
        input_record_ids=[history_id for history_id, _ in history_versions],
        echo_content=echo_content,
        history_snippets=history_snippets,
        thinker_quote=thinker_quote,
        harness_score=1.0,  # 仅表示结构与安全校验通过，不代表语义质量
    )
    db.add(echo)
    db.commit()
    db.refresh(echo)
    result = _to_out(echo, db)
    trace_event("business_result", echo_id=echo.id, persisted=True, output=artifact(result.model_dump(mode="json")))
    return result


# ============================================================
# 辅助函数
# ============================================================

@traced("extract_keywords")
async def _extract_and_save_keywords(record: Record, db: Session, sensitive_words=None) -> tuple:
    """提取记录关键词并保存。

    返回 (keywords, extraction_failed)：
    - AI 成功 → (关键词, False)
    - AI 失败 → 规则提取兑底 (关键词, True)；规则也失败 → ([], True)
    AI 调用使用脱敏文本（敏感词不出站）；规则提取为本地处理，用原文避免污染存库关键词。
    """
    record_id, user_id, revision = record.id, record.user_id, record.revision
    filled = fill_template("extract_keywords", {"recordContent": anonymize_text(record.content, sensitive_words)})
    if filled:
        raw, _ = await call_ai_with_retry(anonymize_messages(filled.messages, sensitive_words), max_tokens=TOKENS_KEYWORDS, json_object=True, disable_thinking=True)
        if raw:
            parsed = extract_json(raw)
            keywords = parsed.get("keywords", []) if parsed else []
            if isinstance(keywords, list) and keywords and all(isinstance(k, str) and k.strip() for k in keywords):
                guard_record(db, record_id, user_id, revision, values={"keywords": keywords})
                db.commit()
                return keywords, False

    # AI 失败/无输出 → 规则提取兑底（2字以上词 + 停用词过滤）
    print("[Echo] AI 关键词提取失败，使用规则提取兑底")
    rule_keywords = _extract_keywords([{"content": record.content}])
    rule_keywords = [k for k in rule_keywords if k not in _STOPWORDS and len(k) >= 2][:8]
    if rule_keywords:
        guard_record(db, record_id, user_id, revision, values={"keywords": rule_keywords})
        db.commit()
        return rule_keywords, True
    return [], True


def _ngram_jaccard(a: str, b: str, n: int = 2) -> float:
    """字符 n-gram Jaccard 相似度（用于语义相近但字面不同的匹配）"""
    def ngrams(s: str):
        s = s.replace("\n", "").replace(" ", "")[:500]
        if len(s) < n:
            return {s}
        return {s[i:i + n] for i in range(len(s) - n + 1)}
    set_a = ngrams(a)
    set_b = ngrams(b)
    if not set_a or not set_b:
        return 0.0
    inter = len(set_a & set_b)
    union = len(set_a | set_b)
    return inter / union if union else 0.0


def _match_related_records(
    current_record: Record,
    keywords: List[str],
    db: Session,
    user_id: str,
    user_profile: str = "",
    limit: int = 8,
) -> List[Record]:
    """Local lexical/topic recall; profile and cached keywords cannot match alone."""
    # 获取用户所有非当前记录（全量，不分页限制）
    all_records = (
        db.query(Record)
        .filter(
            Record.user_id == user_id,
            Record.is_deleted == False,
            Record.id != current_record.id,
        )
        .order_by(Record.created_at.desc())
        .all()
    )

    return rank_records(current_record.content or "",
                        keywords, all_records, limit)


def _history_sources(records: List[Record], sensitive_words=None, query="") -> List[str]:
    safe_query = anonymize_text(query or "", sensitive_words)
    return [excerpt(anonymize_text(r.content or "", sensitive_words), safe_query) for r in records]


def _format_related_records(records: List[Record], sensitive_words=None, query="", *, source_texts=None) -> str:
    """格式化历史记录为 AI 输入（含精确时间，按时间正序）"""
    # 按 record_date 正序排列（最早在前），方便 LLM 理解时间演变
    sorted_records = records  # 调用方统一排序；编号与解析必须使用同一个列表
    if source_texts is None:
        source_texts = _history_sources(records, sensitive_words, query)
    lines = []
    for i, r in enumerate(sorted_records):
        date_str = r.record_date or ""
        time_str = ""
        if r.created_at:
            time_str = r.created_at.strftime("%H:%M")
        full_time = f"{date_str} {time_str}" if time_str else date_str
        lines.append(f"[{i+1}] {full_time}\n{source_texts[i]}")
    return "\n\n---\n\n".join(lines)


def _extract_plain_text(raw: str) -> str:
    """从 raw 字符串中提取纯文本（去除 JSON 结构字符），用于降级展示"""
    if not raw:
        return ""
    # 如果以 { 开头，尝试去除 JSON 结构只保留文本值
    if raw.strip().startswith("{"):
        # 提取所有字符串值
        texts = re.findall(r'"((?:[^"\\]|\\.)*)"', raw)
        # 过滤掉明显是 key 的短字符串（如 "connection", "thinker" 等）
        meaningful = [t for t in texts if len(t) > 10 and not t.startswith("{")]
        if meaningful:
            return " ".join(meaningful[:3])
        # 极短截断：无法提取到有效内容，返回兜底文字
        if len(raw.strip()) < 50:
            return "AI 暂时无法生成合适的内容，请稍后重试"
    # 否则返回纯文本
    return raw.strip()[:300]


def _format_user_profile_for_prompt(memory_str: str) -> str:
    """将 User.memory JSON 字符串格式化为 LLM 友好的可读文本"""
    if not memory_str:
        return ""
    try:
        profile = json.loads(memory_str)
    except (json.JSONDecodeError, TypeError):
        return memory_str
    
    if not isinstance(profile, dict):
        return ""
    parts = []
    trait = profile.get("trait_description", "")
    if trait:
        parts.append(f"特质描述：{trait}")
    
    model = profile.get("mental_model")
    if model and isinstance(model, dict):
        themes = model.get("core_themes", [])
        if themes:
            parts.append(f"核心关注主题：{'、'.join(themes)}")
        patterns = model.get("typical_patterns", [])
        if patterns:
            parts.append(f"典型思维模式：{'；'.join(patterns)}")
        edges = model.get("growth_edges", [])
        if edges:
            parts.append(f"正在发展的方向：{'；'.join(edges)}")
    
    return "\n".join(parts)
