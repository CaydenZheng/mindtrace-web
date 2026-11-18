"""
routers/ai.py — AI 生成问题 + 分析回答接口（v3 端点 + Hook 管线）
"""
import time
from copy import deepcopy
import uuid
from typing import List, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from concurrency import guard_record, update_guidance
from database import get_db
from models.user import User
from models.record import Record
from models.think_guidance import ThinkGuidance
from models.fault_snapshot import FaultSnapshot
from models.ai_evaluation import AIEvaluation
from middleware.auth import get_current_user
from utils import fmt_datetime
from ai.client import call_ai_with_retry, TOKEN_LIMITS, resolve_max_tokens
from ai.context import get_record_context
from ai.anonymize import anonymize_text, get_sensitive_words, anonymize_messages
from ai.harness import (
    extract_json,
    evaluate_generate_question,
    get_fallback_question,
    is_json_truncated,
    _try_repair_truncated_json,
    _extract_keywords,
    extract_first_question,
    clip_by_sentence,
)
from ai.prompts.registry import fill_template
from ai.hooks import HookPipeline, HookContext, create_default_pipeline
from ai.tones import get_tone_instruction
from ai.output import validate_output, QuestionsOutput, FollowUpOutput, SummaryOutput
from ai.telemetry import save_outcome
from ai.grounding import reflection_issues, without_unverified_thinker
from ai.retrieval import source_parts
from ai.harness import EvaluationResult
from ai.tracing import artifact, capture_usage, record as trace_event, traced
from ai.generation_snapshot import snapshot as generation_snapshot

router = APIRouter(prefix="/api/ai", tags=["AI"])

# 全局 Hook 管线
pipeline = create_default_pipeline()


# ============================================================
# 辅助
# ============================================================

# ============================================================
# 新增 v3 端点：generate-questions / analyze-answer
# ============================================================

class GenerateQuestionsRequest(BaseModel):
    record_id: str = Field(..., description="记录 ID")


class AnalyzeAnswerRequestV3(BaseModel):
    guidance_id: str = Field(..., description="思考引导 ID")
    action: Literal["follow_up", "summarize"] = Field(default="follow_up", description="follow_up | summarize")


@router.post("/generate-questions")
@traced("generate_questions")
async def generate_questions(
    body: GenerateQuestionsRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """基于记录内容生成思考引导问题（v3）"""
    record = db.query(Record).filter(
        Record.id == body.record_id,
        Record.user_id == current_user.id,
        Record.is_deleted == False,
    ).first()
    if not record:
        raise HTTPException(status_code=404, detail="记录不存在")

    record_id, user_id = record.id, current_user.id
    record_revision, generation = record.revision, record.guidance_generation
    user_profile = _format_user_profile_for_prompt(current_user.memory)
    sensitive_words = get_sensitive_words(current_user)
    trace_event("personal_context", record_id=record_id, record_revision=record_revision,
                user_data_revision=current_user.data_revision,
                profile=artifact(anonymize_text(user_profile, sensitive_words)),
                preferences=artifact({key: value for key, value in (current_user.preferences or {}).items()
                                      if key in {"ai_tone", "max_tokens"}}))

    # 获取近期记录作为上下文（按时间正序，最早在前）
    recent_records = (
        db.query(Record)
        .filter(Record.user_id == current_user.id, Record.is_deleted == False, Record.id != body.record_id)
        .order_by(Record.record_date.desc(), Record.created_at.desc(), Record.id.desc())
        .limit(5)
        .all()
    )
    recent_records.reverse()
    trace_event("recent_context_sources", records=[{"id": r.id, "revision": r.revision} for r in recent_records])
    recent_context = ""
    if recent_records:
        recent_context = "\n\n---\n\n".join(
            f"[{r.record_date or '未知日期'} {r.created_at.strftime('%H:%M') if r.created_at else ''}] {anonymize_text(r.content, sensitive_words)[:200]}" for r in recent_records
        )

    # 适配 Hook 管线：设置 content 元数据供 ContentLengthHook 使用
    ctx = HookContext(user_id=current_user.id, request_type="generate")
    ctx.metadata["records"] = [{"content": record.content}]
    ctx = await pipeline.run_pre(ctx)
    if ctx.should_abort:
        raise HTTPException(status_code=429, detail=ctx.abort_reason)

    start_time = time.monotonic()
    generation_id = str(uuid.uuid4())
    max_tokens = resolve_max_tokens("generate_questions", current_user.preferences)
    messages = []
    with capture_usage("guidance_generation") as generation_metrics:
        record_context = await get_record_context(record, db, sensitive_words)
        filled = fill_template("generate_question", {
            "recordContent": record_context,
            "userProfile": user_profile,
            "recentContext": recent_context,
            "toneInstruction": get_tone_instruction(current_user.preferences),
        })
        raw, attempts = None, 0
        if filled:
            messages = anonymize_messages(filled.messages, sensitive_words)
            raw, attempts = await call_ai_with_retry(
                messages,
                max_tokens=max_tokens,
                json_object=True, reasoning_effort="low",
            )

        parsed = validate_output(raw, QuestionsOutput)
        recent_guidances = (
            db.query(ThinkGuidance)
            .filter(ThinkGuidance.user_id == current_user.id)
            .order_by(ThinkGuidance.created_at.desc()).limit(3).all()
        )
        recent_questions = [q.get("text", "") for g in recent_guidances for q in (g.questions or [])]
        eval_result = evaluate_generate_question(
            raw, _extract_keywords([{"content": record.content}]), recent_questions,
        ) if parsed else EvaluationResult()
        accepted = parsed is not None and eval_result.level == "white"
        if accepted:
            questions = [parsed["main_question"], *parsed["extended_questions"]]
            score = eval_result.score
        else:
            fb = get_fallback_question()
            questions = [{"text": fb["question"], "style": "perspective"}]
            score = 0.3
    questions = [{**question, "id": str(uuid.uuid4()), "generation_id": generation_id,
                  "generation_metrics": generation_metrics} for question in questions]
    frozen_input = generation_snapshot(generation_id=generation_id, operation="generate",
        record_id=record_id, record_revision=record_revision, content=anonymize_text(record.content, sensitive_words),
        messages=messages, filled=filled, max_tokens=max_tokens, output_ids=[q["id"] for q in questions])
    frozen_input["accepted"] = accepted
    frozen_input["metrics"] = generation_metrics
    frozen_input["outputs"] = [{k: q[k] for k in ["id", "text", "style"] if k in q} for q in questions]
    guard_record(db, record_id, user_id, record_revision,
                 generation=("guidance_generation", generation))

    guidance = ThinkGuidance(
        id=generation_id,
        record_id=record_id,
        user_id=user_id,
        questions=questions,
        generation_snapshot=frozen_input,
        harness_score=score,
        status="pending",
    )
    db.add(guidance)
    save_outcome(
        db, user_id, "generate", filled, start_time, attempts,
        evaluation=eval_result, accepted=accepted, fallback=not accepted,
        error=None if accepted else ("AI output rejected" if raw else "AI unavailable"),
    )
    db.refresh(guidance)
    trace_event("business_result", guidance_id=guidance.id, record_id=record_id,
                persisted=True, output=artifact(_guidance_to_response(guidance)))
    return _guidance_to_response(guidance)


@router.post("/analyze-answer")
@traced("analyze_answer")
async def analyze_answer_v3(
    body: AnalyzeAnswerRequestV3,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """分析用户回答：follow_up（追问）或 summarize（洞察总结）"""
    guidance = db.query(ThinkGuidance).filter(
        ThinkGuidance.id == body.guidance_id,
        ThinkGuidance.user_id == current_user.id,
    ).first()
    if not guidance:
        raise HTTPException(status_code=404, detail="思考引导不存在")

    record = db.query(Record).filter(
        Record.id == guidance.record_id,
        Record.user_id == current_user.id,
        Record.is_deleted == False,
    ).first()
    if not record:
        raise HTTPException(status_code=404, detail="关联记录不存在")

    record_id, user_id = record.id, current_user.id
    record_revision, guidance_revision = record.revision, guidance.revision
    guidance_id = guidance.id
    questions = deepcopy(guidance.questions or [])
    sensitive_words = get_sensitive_words(current_user)
    # 已答问题列表（按题序）
    all_qa = []
    last_answered_idx = -1
    target_idx = -1  # follow_up 专用：第一个“已答且未追问”的问题
    target_answered = None
    for i, q in enumerate(questions):
        if q.get("answer"):
            all_qa.append(f"Q: {q['text']}\nA: {anonymize_text(q['answer'], sensitive_words)}")
            last_answered_idx = i
            # follow_up：优先选还没有 follow_up 的问题
            if not q.get("follow_up") and target_idx == -1:
                target_idx = i
                target_answered = q

    if not all_qa:
        raise HTTPException(status_code=400, detail="没有可分析的回答")

    all_qa_text = "\n\n".join(all_qa)

    # follow_up 需要锚点问题；summarize 基于全部问答
    if body.action == "follow_up":
        if target_idx == -1 or not target_answered:
            raise HTTPException(status_code=400, detail="每个问题仅可追问一次")
        question_text = target_answered["text"]
        answer_text = target_answered["answer"]
    else:
        # summarize 不锚定单题：question/answer 传空，模板走 <answered_qa> 区块
        question_text = ""
        answer_text = ""

    # 未回答的问题：只列题目，不包含任何用户内容（Q3=B）
    unanswered = [q.get("text", "") for q in questions if not q.get("answer")]
    unanswered_questions = ""
    if unanswered:
        unanswered_questions = "\n".join(f"- {t}" for t in unanswered if t)

    related_context = ""

    # Hook 前置检查：analyze 端点补齐限流与内容长度保护
    ctx = HookContext(user_id=current_user.id, request_type="analyze")
    ctx.metadata["records"] = [{"content": record.content}]
    ctx = await pipeline.run_pre(ctx)
    if ctx.should_abort:
        raise HTTPException(status_code=429, detail=ctx.abort_reason)

    start_time = time.monotonic()
    user_profile = ""
    # Redact complete matches before a window can split a sensitive word.
    sources = source_parts(anonymize_text(record.content or "", sensitive_words), 6000)
    record_context = "\n[中间内容省略]\n".join(sources)
    sources += [anonymize_text(q["answer"], sensitive_words) for q in questions if q.get("answer")]
    filled = fill_template("analyze_answer", {
        "recordContent": record_context,
        "question": question_text,
        "answer": answer_text,
        "mode": body.action,
        "relatedHistory": related_context,
        "userProfile": user_profile,
        "allQaContext": all_qa_text,  # 传入完整问答历史
        "unansweredQuestions": unanswered_questions,  # 未答题目（仅题目）
        "toneInstruction": get_tone_instruction(current_user.preferences),
    })
    if not filled:
        raise HTTPException(status_code=500, detail="AI 模板未找到")

    # 按功能差异化 max_tokens（支持设置页用户覆盖）；追问内容短，关闭推理防止 reasoning_content 吃满预算
    max_tok = resolve_max_tokens(
        "follow_up" if body.action == "follow_up" else "summarize",
        current_user.preferences,
    )
    raw, attempts = await call_ai_with_retry(
        anonymize_messages(filled.messages, sensitive_words),
        max_tokens=max_tok,
        json_object=True,
        disable_thinking=(body.action == "follow_up"),
    )
    parsed = validate_output(raw, FollowUpOutput if body.action == "follow_up" else SummaryOutput)
    issues = reflection_issues(parsed, sources) if parsed else []
    if issues:
        parsed = None
    save_outcome(
        db, current_user.id, body.action, filled, start_time, attempts,
        accepted=parsed is not None, checks=issues,
        commit=parsed is None,
        error=None if parsed else ("AI output rejected" if raw else "AI unavailable"),
    )
    if parsed is None:
        raise HTTPException(status_code=502, detail="AI 返回内容未通过校验，请重试")

    if body.action == "follow_up":
        follow_up_text = parsed["content"]["text"]

        # 单问句校验：追问只保留第一个完整问句，防止一次输出多个问题
        raw_follow_up = follow_up_text
        follow_up_text = extract_first_question(follow_up_text)
        if follow_up_text != raw_follow_up:
            print("[AI] follow_up 多问句已截断")

        # 追问存入 target_idx 对应的问题
        if target_idx >= 0 and target_idx < len(questions):
            questions[target_idx]["follow_up"] = follow_up_text

        guard_record(db, record_id, user_id, record_revision)
        update_guidance(db, guidance_id, user_id, guidance_revision,
                        {"questions": questions, "status": "answered"})
        db.commit()
        trace_event("business_result", guidance_id=guidance_id, action="follow_up",
                    persisted=True, output=artifact(follow_up_text))
        return {"success": True, "action": "follow_up", "content": follow_up_text}

    elif body.action == "summarize":
        summary = parsed["content"]

        summary["thinker_echo"] = None

        # 字数硬上限：mirror≤200 / blind_spot≤200 / thread≤120，按句边界裁剪
        for key, limit in (("mirror", 200), ("blind_spot", 200), ("thread", 120)):
            raw_text = summary.get(key)
            if raw_text:
                clipped = clip_by_sentence(raw_text, limit)
                if clipped != raw_text:
                    print(f"[AI] summary_{key} 超长裁剪: {len(raw_text)}→{len(clipped)} 字")
                summary[key] = clipped

        guard_record(db, record_id, user_id, record_revision)
        update_guidance(db, guidance_id, user_id, guidance_revision,
                        {"insight_summary": summary, "status": "summarized"})
        db.commit()
        trace_event("business_result", guidance_id=guidance_id, action="summarize",
                    persisted=True, output=artifact(summary))
        return {"success": True, "action": "summarize", "content": summary}

    else:
        raise HTTPException(status_code=400, detail=f"不支持的操作: {body.action}")


def _guidance_to_response(guidance: ThinkGuidance) -> dict:
    return {
        "id": guidance.id,
        "record_id": guidance.record_id,
        "questions": guidance.questions,
        "insight_summary": without_unverified_thinker(guidance.insight_summary),
        "harness_score": guidance.harness_score,
        "status": guidance.status,
        "created_at": fmt_datetime(guidance.created_at),
    }


def _extract_plain_text(raw: str) -> str:
    """从 raw 字符串中提取纯文本（去除 JSON 结构字符），用于降级展示"""
    if not raw:
        return ""
    # 如果以 { 开头，尝试去除 JSON 结构只保留文本值
    if raw.strip().startswith("{"):
        import re
        texts = re.findall(r'"((?:[^"\\]|\\.)*)"', raw)
        meaningful = [t for t in texts if len(t) > 8 and not t.startswith("{") and t not in (
            "main_question", "extended_questions", "focus_topic", "reasoning",
            "text", "style", "explore", "connect", "challenge", "perspective",
            "mode", "summarize", "follow_up", "content", "mirror", "blind_spot",
            "thread", "thinker_echo", "quote", "thinker", "connection"
        )]
        if meaningful:
            return " ".join(meaningful[:3])
        # 极短截断（如 "{ \"main"）：无法提取到有效内容，返回兜底文字而非 raw JSON 片段
        if len(raw.strip()) < 50:
            return "AI 暂时无法生成合适的内容，请稍后重试"
    return raw.strip()[:200]


def _format_user_profile_for_prompt(memory_str: str) -> str:
    """将 User.memory JSON 字符串格式化为 LLM 友好的可读文本"""
    if not memory_str:
        return ""
    import json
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


# ============================================================
# AI 参数（设置页 max_tokens 调配器用）
# ============================================================

@router.get("/params")
def get_ai_params(
    current_user: User = Depends(get_current_user),
):
    """返回 AI 五功能 max_tokens 默认定档 + 当前用户的覆盖值（仅合法 key）"""
    overrides = (current_user.preferences or {}).get("max_tokens") or {}
    return {
        "defaults": TOKEN_LIMITS,
        "overrides": {k: v for k, v in overrides.items() if k in TOKEN_LIMITS},
    }


# ============================================================
# Hook 管理接口（调试用）
# ============================================================

class HookToggleRequest(BaseModel):
    name: str
    enabled: bool


@router.get("/hooks")
def list_hooks(current_user: User = Depends(get_current_user)):
    """列出所有 Hook 及状态"""
    hooks = []
    for h in pipeline.pre_hooks:
        hooks.append({"name": h.name, "type": "pre", "enabled": h.enabled})
    for h in pipeline.post_hooks:
        hooks.append({"name": h.name, "type": "post", "enabled": h.enabled})
    for h in pipeline.error_hooks:
        hooks.append({"name": h.name, "type": "error", "enabled": h.enabled})
    return {"hooks": hooks}


@router.post("/hooks/toggle")
def toggle_hook(body: HookToggleRequest, current_user: User = Depends(get_current_user)):
    """进程级保护不可由普通用户通过 API 修改。"""
    raise HTTPException(status_code=403, detail="不允许通过用户接口修改全局保护配置")


@router.get("/evaluations")
def list_evaluations(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    limit: int = 20,
):
    """列出最近的 AI 评估记录"""
    records = (
        db.query(AIEvaluation)
        .filter(AIEvaluation.user_id == current_user.id)
        .order_by(AIEvaluation.created_at.desc())
        .limit(limit)
        .all()
    )
    return [
        {
            "id": r.id,
            "type": r.request_type,
            "template": f"{r.template_name}@{r.template_version}",
            "score": r.score,
            "level": r.level,
            "latency_ms": r.latency_ms,
            "attempts": r.attempts,
            "fallback_used": r.fallback_used,
            "created_at": fmt_datetime(r.created_at),
        }
        for r in records
    ]


@router.get("/faults")
def list_faults(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    limit: int = 20,
):
    """列出最近的故障快照"""
    records = (
        db.query(FaultSnapshot)
        .filter(FaultSnapshot.user_id == current_user.id)
        .order_by(FaultSnapshot.created_at.desc())
        .limit(limit)
        .all()
    )
    return [
        {
            "id": r.id,
            "type": r.request_type,
            "error": r.error_message[:200],
            "retries": r.retry_count,
            "created_at": fmt_datetime(r.created_at),
        }
        for r in records
    ]
