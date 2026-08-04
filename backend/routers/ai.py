"""
routers/ai.py — AI 生成问题 + 分析回答接口 (v2: Hook 管线版)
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
from ai.client import call_ai_with_retry, TOKENS_GENERATE, TOKENS_FOLLOW_UP, TOKENS_SUMMARIZE
from ai.context import get_record_context
from ai.harness import (
    extract_json,
    evaluate_generate_question,
    evaluate_analyze_answer,
    get_fallback_question,
    get_fallback_analysis,
    get_safety_fallback,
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
# Request schemas
# ============================================================

class GenerateRequest(BaseModel):
    records: List[dict] = Field(default_factory=list, description="日记记录列表")


class AnalyzeRequest(BaseModel):
    question: str = Field(..., description="AI 的提问")
    answer: str = Field(..., description="用户的回答")
    records: List[dict] = Field(default_factory=list, description="日记记录（上下文）")


# ============================================================
# 辅助
# ============================================================

def _format_records(records: List[dict]) -> str:
    if not records:
        return "暂无记录"
    lines = []
    for i, r in enumerate(records):
        title = f"「{r.get('title', '')}」" if r.get("title") else ""
        category = r.get("category", "")
        content = r.get("content", "")
        lines.append(f"{i + 1}. {title}[{category}] {content}")
    return "\n".join(lines)


async def _save_evaluation(ctx: HookContext, db: Session):
    """保存 AI 评估记录"""
    try:
        eval_result = ctx.metadata.get("eval_result")
        if eval_result:
            ev = AIEvaluation(
                id=str(uuid.uuid4()),
                user_id=ctx.user_id,
                request_type=ctx.request_type,
                template_name=ctx.metadata.get("template_name", ""),
                template_version=ctx.metadata.get("template_version", ""),
                score=eval_result.score,
                level=eval_result.level,
                details_json=str(eval_result.to_dict() if hasattr(eval_result, 'to_dict') else {}),
                latency_ms=str(ctx.metadata.get("latency_ms", 0)),
                attempts=str(ctx.metadata.get("attempts", 1)),
                fallback_used=str(ctx.metadata.get("fallback_used", False)),
            )
            db.add(ev)
            db.commit()
    except Exception as e:
        print(f"[AI] 保存评估记录失败: {e}")


async def _save_fault_snapshot(ctx: HookContext, db: Session):
    """保存故障快照"""
    try:
        if ctx.error:
            fs = FaultSnapshot(
                id=str(uuid.uuid4()),
                user_id=ctx.user_id,
                request_type=ctx.request_type,
                error_message=str(ctx.error)[:500],
                messages_preview=str(ctx.messages)[:500],
                retry_count=str(ctx.metadata.get("retry_count", 0)),
            )
            db.add(fs)
            db.commit()
    except Exception as e:
        print(f"[AI] 保存故障快照失败: {e}")


# ============================================================
# POST /api/ai/generate
# ============================================================

# DEPRECATED (v1/v2 遗留端点)：前端已无调用，保留仅供 Hook 管线演示，勿用于新功能
@router.post("/generate")
async def generate_question(
    body: GenerateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """基于用户日记生成反思问题（Hook 管线版）"""
    ctx = HookContext(user_id=current_user.id, request_type="generate")
    ctx.metadata["records"] = body.records

    # ---- Pre Hooks ----
    ctx = await pipeline.run_pre(ctx)
    if ctx.should_abort:
        latency_ms = int((time.time() - ctx.start_time) * 1000)
        return {
            "success": False,
            "message": ctx.abort_reason,
            "_meta": {"latencyMs": latency_ms, "aborted": True},
        }

    # ---- 核心逻辑 ----
    start_time = time.time()
    record_text = _format_records(body.records)
    keywords = _extract_keywords(body.records)

    filled = fill_template("generate_question", {"recordContent": record_text})
    if not filled:
        fb = get_fallback_question()
        return {"success": False, "data": [fb["question"]], "_meta": {"fallbackUsed": True}}

    ctx.messages = list(filled.messages)

    raw, attempts = await call_ai_with_retry(list(filled.messages))
    latency_ms = int((time.time() - start_time) * 1000)
    ctx.result = raw
    ctx.metadata["latency_ms"] = latency_ms
    ctx.metadata["attempts"] = attempts
    ctx.metadata["template_name"] = filled.template_name
    ctx.metadata["template_version"] = filled.template_version

    # ---- Error Hook（如果调用失败） ----
    if not raw:
        ctx.error = Exception("AI returned empty response")
        ctx.metadata["retry_count"] = attempts
        ctx = await pipeline.run_error(ctx)
        await _save_fault_snapshot(ctx, db)

        fb = get_fallback_question()
        return {
            "success": False,
            "data": [fb["question"]],
            "_meta": {
                "latencyMs": latency_ms,
                "attempts": attempts,
                "fallbackUsed": True,
                "templateVersion": filled.template_version,
            },
        }

    # ---- Harness 评估 ----
    eval_result = evaluate_generate_question(raw, keywords, [])
    ctx.metadata["eval_result"] = eval_result
    ctx.metadata["fallback_used"] = False

    if eval_result.level == "black":
        ctx.metadata["fallback_used"] = True
        fb = get_fallback_question()
        await _save_evaluation(ctx, db)
        return {
            "success": True,
            "data": [fb["question"]],
            "_meta": {
                "latencyMs": latency_ms,
                "attempts": attempts,
                "evalResult": eval_result.to_dict(),
                "fallbackUsed": True,
                "templateVersion": filled.template_version,
            },
        }

    # ---- Post Hooks ----
    ctx = await pipeline.run_post(ctx)

    # ---- 保存评估 ----
    await _save_evaluation(ctx, db)

    parsed = extract_json(raw)
    final_question = parsed.get("question", raw.strip()) if parsed else raw.strip()

    return {
        "success": True,
        "data": [final_question],
        "_meta": {
            "latencyMs": latency_ms,
            "attempts": attempts,
            "evalResult": eval_result.to_dict(),
            "templateVersion": filled.template_version,
            "structured": parsed,
            "hookMetadata": {k: str(v) for k, v in ctx.metadata.items() if k.startswith("format") or k.startswith("safe")},
        },
    }


# ============================================================
# POST /api/ai/analyze
# ============================================================

# DEPRECATED (v1/v2 遗留端点)：前端已无调用，保留仅供 Hook 管线演示，勿用于新功能
@router.post("/analyze")
async def analyze_answer(
    body: AnalyzeRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """分析用户回答（Hook 管线版）"""
    ctx = HookContext(user_id=current_user.id, request_type="analyze")
    ctx.metadata["records"] = body.records

    # ---- Pre Hooks ----
    ctx = await pipeline.run_pre(ctx)
    if ctx.should_abort:
        latency_ms = int((time.time() - ctx.start_time) * 1000)
        return {
            "success": False,
            "message": ctx.abort_reason,
            "_meta": {"latencyMs": latency_ms, "aborted": True},
        }

    # ---- 核心逻辑 ----
    start_time = time.time()
    record_text = _format_records(body.records)

    filled = fill_template("analyze_answer", {
        "recordContent": record_text,
        "question": body.question,
        "answer": body.answer,
    })
    if not filled:
        fb = get_fallback_analysis()
        combined = f"{fb['summary']} {fb['perspective']} {fb['suggestion']}"
        return {"success": False, "data": {"aiAnalysis": combined}}

    ctx.messages = list(filled.messages)

    raw, attempts = await call_ai_with_retry(list(filled.messages))
    latency_ms = int((time.time() - start_time) * 1000)
    ctx.result = raw
    ctx.metadata["latency_ms"] = latency_ms
    ctx.metadata["attempts"] = attempts
    ctx.metadata["template_name"] = filled.template_name
    ctx.metadata["template_version"] = filled.template_version

    if not raw:
        ctx.error = Exception("AI returned empty response")
        ctx.metadata["retry_count"] = attempts
        ctx = await pipeline.run_error(ctx)
        await _save_fault_snapshot(ctx, db)

        fb = get_fallback_analysis()
        combined = f"{fb['summary']} {fb['perspective']} {fb['suggestion']}"
        return {
            "success": False,
            "data": {"aiAnalysis": combined},
            "_meta": {
                "latencyMs": latency_ms,
                "attempts": attempts,
                "fallbackUsed": True,
                "templateVersion": filled.template_version,
            },
        }

    eval_result = evaluate_analyze_answer(raw)
    ctx.metadata["eval_result"] = eval_result
    ctx.metadata["fallback_used"] = False

    if eval_result.level == "black":
        ctx.metadata["fallback_used"] = True
        fb = get_fallback_analysis() if eval_result.details.is_safe else get_safety_fallback("generic")
        combined = f"{fb['summary']} {fb['perspective']} {fb['suggestion']}"
        await _save_evaluation(ctx, db)
        return {
            "success": True,
            "data": {"aiAnalysis": combined},
            "_meta": {
                "latencyMs": latency_ms,
                "attempts": attempts,
                "evalResult": eval_result.to_dict(),
                "fallbackUsed": True,
                "templateVersion": filled.template_version,
            },
        }

    ctx = await pipeline.run_post(ctx)
    await _save_evaluation(ctx, db)

    parsed = extract_json(raw)
    if parsed and parsed.get("summary") and parsed.get("perspective") and parsed.get("suggestion"):
        ai_analysis = f"{parsed['summary']} {parsed['perspective']} {parsed['suggestion']}"
    else:
        ai_analysis = raw.strip()

    return {
        "success": True,
        "data": {"aiAnalysis": ai_analysis},
        "_meta": {
            "latencyMs": latency_ms,
            "attempts": attempts,
            "evalResult": eval_result.to_dict(),
            "templateVersion": filled.template_version,
            "structured": parsed,
        },
    }


# ============================================================
# POST /api/ai/summarize
# ============================================================

class SummarizeRequest(BaseModel):
    records: List[dict] = Field(default_factory=list, description="日记记录列表")


# DEPRECATED (v1/v2 遗留端点)：前端已无调用，保留仅供 Hook 管线演示，勿用于新功能
@router.post("/summarize")
async def summarize_day(
    body: SummarizeRequest,
    current_user: User = Depends(get_current_user),
):
    """基于当日所有日记条目，生成日终回顾"""
    start_time = time.time()
    record_text = _format_records(body.records)

    if not body.records or len(body.records) == 0:
        return {"success": False, "data": {"summary": ""}, "_meta": {"message": "无日记记录"}}

    filled = fill_template("summarize_day", {"recordContent": record_text})
    if not filled:
        return {"success": False, "data": {"summary": ""}, "_meta": {"message": "模板未找到"}}

    raw, attempts = await call_ai_with_retry(list(filled.messages))
    latency_ms = int((time.time() - start_time) * 1000)

    if not raw:
        return {
            "success": False,
            "data": {"summary": ""},
            "_meta": {"latencyMs": latency_ms, "attempts": attempts, "fallbackUsed": True},
        }

    summary = raw.strip()[:200]

    return {
        "success": True,
        "data": {"summary": summary},
        "_meta": {
            "latencyMs": latency_ms,
            "attempts": attempts,
            "templateVersion": filled.template_version,
        },
    }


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
            f"[{r.record_date or '未知日期'} {r.created_at.strftime('%H:%M') if r.created_at else ''}] {r.content[:200]}" for r in recent_records
        )

    # 适配 Hook 管线：设置 content 元数据供 ContentLengthHook 使用
    ctx = HookContext(user_id=current_user.id, request_type="generate")
    ctx.metadata["records"] = [{"content": record.content}]
    ctx = await pipeline.run_pre(ctx)
    if ctx.should_abort:
        raise HTTPException(status_code=429, detail=ctx.abort_reason)

    start_time = time.time()
    record_context = await get_record_context(record, db)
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
        max_tokens=TOKENS_GENERATE,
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
    # 防连续重复生成（2026-08-04 bug①）：取该用户最近 3 次引导的问题文本参与去重判定，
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
    # 已答问题列表（按题序）
    all_qa = []
    last_answered_idx = -1
    target_idx = -1  # follow_up 专用：第一个“已答且未追问”的问题
    target_answered = None
    for i, q in enumerate(questions):
        if q.get("answer"):
            all_qa.append(f"Q: {q['text']}\nA: {q['answer']}")
            last_answered_idx = i
            # follow_up：优先选还没有 follow_up 的问题
            if not q.get("follow_up") and target_idx == -1:
                target_idx = i
                target_answered = q

    if not all_qa:
        raise HTTPException(status_code=400, detail="没有可分析的回答")

    all_qa_text = "\n\n".join(all_qa)

    # follow_up 需要锚点问题；summarize 基于全部问答（P1-6）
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
                f"[{r.record_date or '未知日期'} {r.created_at.strftime('%H:%M') if r.created_at else ''}] {r.content[:200]}" for r in related_records
            )

    # Hook 前置检查（P1-7）：analyze 端点补齐限流与内容长度保护
    ctx = HookContext(user_id=current_user.id, request_type="analyze")
    ctx.metadata["records"] = [{"content": record.content}]
    ctx = await pipeline.run_pre(ctx)
    if ctx.should_abort:
        raise HTTPException(status_code=429, detail=ctx.abort_reason)

    start_time = time.time()
    user_profile = _format_user_profile_for_prompt(current_user.memory)
    record_context = await get_record_context(record, db)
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

    # 按功能差异化 max_tokens；追问内容短，关闭推理防止 reasoning_content 吃满预算
    max_tok = TOKENS_FOLLOW_UP if body.action == "follow_up" else TOKENS_SUMMARIZE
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

        # 单问句校验（P0-2）：追问只保留第一个完整问句，防止一次输出多个问题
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

        # 思想共鸣规范化（P0-3）：剥书名号/剥离 thinker 中的书名/缺省 is_verbatim=false
        if summary.get("thinker_echo"):
            normalized = _normalize_thinker_quote(summary["thinker_echo"])
            summary["thinker_echo"] = normalized

        # 字数硬上限（P1-5，Q6=A）：mirror≤200 / blind_spot≤200 / thread≤120，按句边界裁剪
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
