"""
routers/ai.py — AI 生成问题 + 分析回答接口（v3 端点 + Hook 管线）
"""
import time
import uuid
from typing import List

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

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
from ai.anonymize import anonymize_text, get_sensitive_words
from ai.harness import (
    extract_json,
    evaluate_generate_question,
    get_fallback_question,
    is_json_truncated,
    _try_repair_truncated_json,
    _extract_keywords,
    extract_first_question,
    _normalize_thinker_quote,
    clip_by_sentence,
)
from ai.prompts.registry import fill_template
from ai.hooks import HookPipeline, HookContext, create_default_pipeline
from ai.tones import get_tone_instruction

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
    action: str = Field(default="follow_up", description="follow_up | summarize")


@router.post("/generate-questions")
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

    user_profile = _format_user_profile_for_prompt(current_user.memory)
    sensitive_words = get_sensitive_words(current_user)

    # 获取近期记录作为上下文（按时间正序，最早在前）
    recent_records = (
        db.query(Record)
        .filter(Record.user_id == current_user.id, Record.is_deleted == False, Record.id != body.record_id)
        .order_by(Record.record_date.asc())
        .limit(5)
        .all()
    )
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

    start_time = time.time()
    record_context = await get_record_context(record, db, sensitive_words)
    filled = fill_template("generate_question", {
        "recordContent": record_context,
        "userProfile": user_profile,
        "recentContext": recent_context,
        "toneInstruction": get_tone_instruction(current_user.preferences),
    })
    if not filled:
        fb = get_fallback_question()
        guidance = ThinkGuidance(
            id=str(uuid.uuid4()),
            record_id=record.id,
            user_id=current_user.id,
            questions=[{"text": fb["question"], "style": "perspective"}],
            harness_score=0.5,
            status="pending",
        )
        db.add(guidance)
        db.commit()
        return _guidance_to_response(guidance)

    raw, attempts = await call_ai_with_retry(
        list(filled.messages),
        max_tokens=resolve_max_tokens("generate_questions", current_user.preferences),
        json_object=True,
        reasoning_effort="low",  # 生成问题保留轻度思考，减少 reasoning 对预算的占用
    )
    latency_ms = int((time.time() - start_time) * 1000)

    if not raw:
        fb = get_fallback_question()
        guidance = ThinkGuidance(
            id=str(uuid.uuid4()),
            record_id=record.id,
            user_id=current_user.id,
            questions=[{"text": fb["question"], "style": "perspective"}],
            harness_score=0.3,
            status="pending",
        )
        db.add(guidance)
        db.commit()
        return _guidance_to_response(guidance)

    # Harness 评估
    keywords = _extract_keywords([{"content": record.content}])
    # 防连续重复生成：取该用户最近 3 次引导的问题文本参与去重判定，
    # 此前传空数组导致 is_duplicate 恒为 True，去重惩罚从未生效
    recent_guidances = (
        db.query(ThinkGuidance)
        .filter(ThinkGuidance.user_id == current_user.id)
        .order_by(ThinkGuidance.created_at.desc())
        .limit(3)
        .all()
    )
    recent_questions = [
        q.get("text", "")
        for g in recent_guidances
        for q in (g.questions or [])
    ]
    recent_questions = [t for t in recent_questions if t]
    eval_result = evaluate_generate_question(raw, keywords, recent_questions)

    parsed = extract_json(raw)
    if parsed and parsed.get("main_question"):
        mq = parsed["main_question"]
        questions = [{"text": mq["text"], "style": mq.get("style", "explore")}]
        for eq in parsed.get("extended_questions", []):
            questions.append({"text": eq["text"], "style": eq.get("style", "connect")})
        score = eval_result.score
    elif is_json_truncated(raw):
        # JSON 截断 → 尝试部分提取
        partial = _try_repair_truncated_json(raw)
        if partial and partial.get("main_question"):
            mq = partial["main_question"]
            questions = [{"text": mq.get("text", raw[:80]), "style": mq.get("style", "explore")}]
        else:
            questions = [{"text": _extract_plain_text(raw), "style": "explore"}]
        score = 0.5
    else:
        questions = [{"text": _extract_plain_text(raw), "style": "explore"}]
        score = 0.3

    # Harness 降级：低分时使用兜底问题
    if eval_result.level == "black" and score < 0.4:
        import sentry_sdk
        sentry_sdk.capture_message(
            f"[AI] 生成问题走兜底（score={score:.2f}）", level="warning"
        )  # 兜底率指标（未配置 DSN 时为 no-op）
        fb = get_fallback_question()
        questions = [{"text": fb["question"], "style": "perspective"}]
        score = 0.3

    guidance = ThinkGuidance(
        id=str(uuid.uuid4()),
        record_id=record.id,
        user_id=current_user.id,
        questions=questions,
        harness_score=score,
        status="pending",
    )
    db.add(guidance)
    db.commit()
    db.refresh(guidance)

    return _guidance_to_response(guidance)


@router.post("/analyze-answer")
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

    record = db.query(Record).filter(Record.id == guidance.record_id).first()
    if not record:
        raise HTTPException(status_code=404, detail="关联记录不存在")

    questions = guidance.questions or []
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

    # 获取相关历史记录（summarize 模式，按时间正序）
    related_context = ""
    if body.action == "summarize":
        related_records = (
            db.query(Record)
            .filter(Record.user_id == current_user.id, Record.is_deleted == False, Record.id != record.id)
            .order_by(Record.record_date.asc())
            .limit(5)
            .all()
        )
        if related_records:
            related_context = "\n\n---\n\n".join(
                f"[{r.record_date or '未知日期'} {r.created_at.strftime('%H:%M') if r.created_at else ''}] {anonymize_text(r.content, sensitive_words)[:200]}" for r in related_records
            )

    # Hook 前置检查：analyze 端点补齐限流与内容长度保护
    ctx = HookContext(user_id=current_user.id, request_type="analyze")
    ctx.metadata["records"] = [{"content": record.content}]
    ctx = await pipeline.run_pre(ctx)
    if ctx.should_abort:
        raise HTTPException(status_code=429, detail=ctx.abort_reason)

    start_time = time.time()
    user_profile = _format_user_profile_for_prompt(current_user.memory)
    record_context = await get_record_context(record, db, sensitive_words)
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
        list(filled.messages),
        max_tokens=max_tok,
        json_object=True,
        disable_thinking=(body.action == "follow_up"),
    )
    if not raw:
        raise HTTPException(status_code=500, detail="AI 调用失败")

    parsed = extract_json(raw)

    if body.action == "follow_up":
        follow_up_text = ""
        if parsed and parsed.get("content"):
            follow_up_text = parsed["content"].get("text", raw.strip())
        elif is_json_truncated(raw):
            partial = _try_repair_truncated_json(raw)
            if partial and partial.get("content") and isinstance(partial["content"], dict):
                follow_up_text = partial["content"].get("text", _extract_plain_text(raw))
            else:
                follow_up_text = _extract_plain_text(raw)
        else:
            follow_up_text = _extract_plain_text(raw)

        # 单问句校验：追问只保留第一个完整问句，防止一次输出多个问题
        raw_follow_up = follow_up_text
        follow_up_text = extract_first_question(follow_up_text)
        if follow_up_text != raw_follow_up:
            print(f"[AI] follow_up 多问句截断: {raw_follow_up[:80]}... → {follow_up_text[:80]}")

        # 追问存入 target_idx 对应的问题
        if target_idx >= 0 and target_idx < len(questions):
            questions[target_idx]["follow_up"] = follow_up_text

        guidance.questions = questions
        flag_modified(guidance, "questions")
        guidance.status = "answered"
        db.commit()

        return {"success": True, "action": "follow_up", "content": follow_up_text}

    elif body.action == "summarize":
        if parsed and parsed.get("content"):
            summary = parsed["content"]
        elif is_json_truncated(raw):
            # JSON 截断 → 尝试部分提取
            partial = _try_repair_truncated_json(raw)
            if partial and partial.get("content") and isinstance(partial["content"], dict):
                summary = partial["content"]
            else:
                summary = {"mirror": _extract_plain_text(raw), "blind_spot": "", "thread": ""}
        else:
            summary = {"mirror": _extract_plain_text(raw), "blind_spot": "", "thread": ""}

        # 思想共鸣规范化：剥书名号/剥离 thinker 中的书名/缺省 is_verbatim=false
        if summary.get("thinker_echo"):
            normalized = _normalize_thinker_quote(summary["thinker_echo"])
            summary["thinker_echo"] = normalized

        # 字数硬上限：mirror≤200 / blind_spot≤200 / thread≤120，按句边界裁剪
        for key, limit in (("mirror", 200), ("blind_spot", 200), ("thread", 120)):
            raw_text = summary.get(key)
            if raw_text:
                clipped = clip_by_sentence(raw_text, limit)
                if clipped != raw_text:
                    print(f"[AI] summary_{key} 超长裁剪: {len(raw_text)}→{len(clipped)} 字")
                summary[key] = clipped

        guidance.insight_summary = summary
        flag_modified(guidance, "insight_summary")
        guidance.status = "summarized"
        db.commit()

        return {"success": True, "action": "summarize", "content": summary}

    else:
        raise HTTPException(status_code=400, detail=f"不支持的操作: {body.action}")


def _guidance_to_response(guidance: ThinkGuidance) -> dict:
    return {
        "id": guidance.id,
        "record_id": guidance.record_id,
        "questions": guidance.questions,
        "insight_summary": guidance.insight_summary,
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
    """开关指定 Hook"""
    pipeline.toggle_hook(body.name, body.enabled)
    return {"name": body.name, "enabled": body.enabled}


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
