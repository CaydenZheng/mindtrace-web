"""Explicit author feedback, bounded regeneration and paired outcome records."""
import asyncio
from copy import deepcopy
from datetime import datetime, timezone
import re
import time
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ai.anonymize import anonymize_messages, anonymize_text, get_sensitive_words
from ai.generation_snapshot import snapshot as generation_snapshot
from ai.client import call_ai_with_retry, resolve_max_tokens
from ai.context import get_record_context
from ai.harness import _extract_keywords, evaluate_generate_question
from ai.hooks import HookContext, create_default_pipeline
from ai.output import QuestionsOutput, validate_output
from ai.prompts.registry import fill_template
from ai.telemetry import save_outcome
from ai.tones import get_tone_instruction
from ai.tracing import artifact, record as trace_event, trace_scope
from concurrency import guard_record, update_guidance
from database import get_db
from feedback_metrics import summarize_feedback
from middleware.auth import get_current_user
from models.guidance_feedback import GuidanceFeedback
from models.record import Record
from models.think_guidance import ThinkGuidance
from models.user import User
from routers.think_guidance import _to_out as guidance_out
from utils import fmt_datetime

router = APIRouter(prefix="/api/think-guidance", tags=["提问反馈"])
pipeline = create_default_pipeline()
REASONS = {
    "unspecified": "希望换一种有依据的提问角度",
    "misunderstood": "原问题没有理解作者已经表达的意思",
    "unclear": "原问题表达绕、不自然或难以回答",
    "no_progress": "原问题重复已知信息，缺少思考推进",
}


class FeedbackRequest(BaseModel):
    operation_id: UUID
    question_index: int = Field(ge=0)
    question_text: str = Field(min_length=1, max_length=2000)
    action: Literal["accepted", "rejected", "regenerate"]
    rating: Literal["accepted", "rejected"] | None = None
    reason: Literal["unspecified", "misunderstood", "unclear", "no_progress"] = "unspecified"
    comment: str = Field(default="", max_length=1000)
    visible_elapsed_ms: int | None = Field(default=None, ge=0, le=86400000)

    @model_validator(mode="after")
    def consistent_rating(self):
        if self.action in {"accepted", "rejected"} and self.rating != self.action:
            raise ValueError("A rating action requires the matching explicit rating")
        return self


class ComparisonRequest(BaseModel):
    choice: Literal["new", "old", "tie", "both_bad"]
    revision: int = Field(ge=0)


class ReceiptRequest(BaseModel):
    elapsed_ms: int = Field(ge=0, le=86400000)


def owned_feedback(db, user_id, feedback_id):
    item = db.query(GuidanceFeedback).filter_by(id=feedback_id, user_id=user_id).first()
    if item is None:
        raise HTTPException(404, "反馈记录不存在")
    return item


def expire_interrupted(db, items):
    """The two model operations each have a 120s deadline; recover abandoned claims."""
    now = datetime.now(timezone.utc)
    for item in items:
        created = item.created_at.replace(tzinfo=timezone.utc) if item.created_at.tzinfo is None else item.created_at
        if item.status == "pending" and (now - created).total_seconds() > 600:
            db.execute(update(GuidanceFeedback).where(
                GuidanceFeedback.id == item.id, GuidanceFeedback.status == "pending",
            ).values(status="failed", error_code="interrupted", metrics={"usage_incomplete": True}))
            db.commit()
            db.refresh(item)


def feedback_out(item, db, *, include_guidance=False):
    result = {key: getattr(item, key) for key in [
        "id", "guidance_id", "record_id", "question_index", "action", "status", "request",
        "source_question", "result_guidance_id", "result_question", "comparison", "revision",
        "trace_id", "metrics", "error_code", "client_elapsed_ms",
    ]}
    result["created_at"] = fmt_datetime(item.created_at)
    if include_guidance and item.result_guidance_id:
        guidance = db.query(ThinkGuidance).filter_by(id=item.result_guidance_id, user_id=item.user_id).first()
        result["guidance"] = guidance_out(guidance).model_dump() if guidance else None
    return result


@router.get("/record/{record_id}/feedback")
def feedback_history(record_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    items = db.query(GuidanceFeedback).filter_by(user_id=user.id, record_id=record_id).order_by(
        GuidanceFeedback.created_at, GuidanceFeedback.id).all()
    expire_interrupted(db, items)
    return [feedback_out(item, db) for item in items]


@router.get("/feedback/metrics")
def feedback_metrics(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    items = db.query(GuidanceFeedback).filter_by(user_id=user.id).order_by(GuidanceFeedback.created_at, GuidanceFeedback.id).all()
    expire_interrupted(db, items)
    guidances = db.query(ThinkGuidance).filter_by(user_id=user.id).all()
    guidance_rows = [{"id": item.id, "questions": item.questions} for item in guidances]
    event_rows = [{key: getattr(item, key) for key in [
        "id", "action", "status", "request", "source_question", "result_guidance_id",
        "comparison", "comparison_history", "metrics", "error_code", "client_elapsed_ms", "created_at",
    ]} for item in items]
    return summarize_feedback(guidance_rows, event_rows)

@router.get("/feedback/{feedback_id}")
def feedback_status(feedback_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    item = owned_feedback(db, user.id, feedback_id)
    expire_interrupted(db, [item])
    return feedback_out(item, db, include_guidance=True)


@router.post("/feedback/{feedback_id}/comparison")
def compare(feedback_id: str, body: ComparisonRequest, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    item = owned_feedback(db, user.id, feedback_id)
    if item.status != "succeeded" or item.action != "regenerate":
        raise HTTPException(409, "重生成完成后可以比较")
    if item.comparison == body.choice:
        return feedback_out(item, db)
    history = [*(item.comparison_history or []), {"choice": body.choice, "at": datetime.now(timezone.utc).isoformat()}]
    result = db.execute(update(GuidanceFeedback).where(
        GuidanceFeedback.id == item.id, GuidanceFeedback.revision == body.revision,
    ).values(comparison=body.choice, comparison_history=history, revision=GuidanceFeedback.revision + 1))
    if result.rowcount != 1:
        db.rollback()
        raise HTTPException(409, "评价已变化，请刷新后重试")
    db.commit()
    db.refresh(item)
    trace_event("author_comparison", feedback_id=item.id, choice=body.choice)
    return feedback_out(item, db)


@router.post("/feedback/{feedback_id}/receipt")
def receipt(feedback_id: str, body: ReceiptRequest, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    item = owned_feedback(db, user.id, feedback_id)
    if item.action != "regenerate" or item.status == "pending":
        raise HTTPException(409, "本次请求尚未完成")
    db.execute(update(GuidanceFeedback).where(GuidanceFeedback.id == item.id, GuidanceFeedback.client_elapsed_ms.is_(None)).values(
        client_elapsed_ms=body.elapsed_ms))
    db.commit()
    return {"saved": True}


@router.post("/{guidance_id}/feedback")
async def submit_feedback(guidance_id: str, body: FeedbackRequest, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    operation_id = str(body.operation_id)
    request = body.model_dump(mode="json")
    existing = db.get(GuidanceFeedback, operation_id)
    if existing:
        if existing.user_id != user.id or existing.guidance_id != guidance_id or existing.request != request:
            raise HTTPException(409, "反馈请求标识已被使用")
        expire_interrupted(db, [existing])
        return feedback_out(existing, db, include_guidance=True)
    guidance = db.query(ThinkGuidance).filter_by(id=guidance_id, user_id=user.id).first()
    if guidance is None:
        raise HTTPException(404, "思考引导不存在")
    record = db.query(Record).filter_by(id=guidance.record_id, user_id=user.id, is_deleted=False).first()
    if record is None:
        raise HTTPException(404, "记录不存在")
    questions = deepcopy(guidance.questions or [])
    if body.question_index >= len(questions) or questions[body.question_index].get("text") != body.question_text:
        raise HTTPException(409, "问题已变化，请刷新后重试")
    for index, question in enumerate(questions):
        question["id"] = question.get("id") or f"{guidance.id}:{index}"
    record_id, user_id = record.id, user.id
    record_revision, generation, guidance_revision = record.revision, record.guidance_generation, guidance.revision
    if body.action == "regenerate":
        context = HookContext(user_id=user_id, request_type="regenerate")
        context.metadata["records"] = [{"content": record.content}]
        context = await pipeline.run_pre(context)
        if context.should_abort:
            raise HTTPException(429, context.abort_reason)
    guard_record(db, record_id, user_id, record_revision)
    item = GuidanceFeedback(id=operation_id, user_id=user_id, record_id=record_id, guidance_id=guidance_id,
                            question_index=body.question_index, action=body.action,
                            status="pending" if body.action == "regenerate" else "recorded",
                            request=request, source_question=questions[body.question_index])
    db.add(item)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = owned_feedback(db, user_id, operation_id)
        if existing.guidance_id != guidance_id or existing.request != request:
            raise HTTPException(409, "反馈请求标识已被使用")
        return feedback_out(existing, db, include_guidance=True)
    trace_event("author_feedback", feedback_id=operation_id, action=body.action, rating=body.rating)
    if body.action != "regenerate":
        return feedback_out(item, db)

    started = time.monotonic()
    outcome, error_code, result_id, new_question = "failed", None, None, None
    trace = None
    try:
        with trace_scope("feedback_regeneration", in_memory=True) as trace:
            trace_event("regeneration_source", feedback_id=operation_id, guidance_id=guidance_id,
                        record_revision=record_revision, guidance_revision=guidance_revision,
                        question=artifact(questions[body.question_index]))
            sensitive_words = get_sensitive_words(user)
            content = await get_record_context(record, db, sensitive_words)
            filled = fill_template("regenerate_question", {
                "recordContent": content, "previousQuestion": body.question_text,
                "otherQuestions": "\n".join(question["text"] for index, question in enumerate(questions) if index != body.question_index),
                "feedbackReason": REASONS[body.reason], "feedbackComment": body.comment,
                "toneInstruction": get_tone_instruction(user.preferences),
            })
            if filled is None:
                raise HTTPException(503, "template_unavailable")
            messages = anonymize_messages(filled.messages, sensitive_words)
            max_tokens = resolve_max_tokens("generate_questions", user.preferences)
            raw, retries = await call_ai_with_retry(messages,
                max_tokens=max_tokens, json_object=True, reasoning_effort="low")
            parsed = validate_output(raw, QuestionsOutput)
            evaluation = evaluate_generate_question(raw, _extract_keywords([{"content": record.content}]),
                                                     [q["text"] for q in questions]) if parsed else None
            repeated = parsed is not None and any(
                re.sub(r"\W", "", parsed["main_question"]["text"]) == re.sub(r"\W", "", q["text"]) for q in questions)
            accepted = parsed is not None and not parsed["extended_questions"] and not repeated and evaluation.level == "white"
            save_outcome(db, user_id, "regenerate", filled, started, retries, accepted=accepted,
                         evaluation=evaluation, commit=False, error=None if accepted else "AI output rejected")
            if not accepted:
                raise HTTPException(502, "output_rejected")
            guard_record(db, record_id, user_id, record_revision, generation=("guidance_generation", generation))
            update_guidance(db, guidance_id, user_id, guidance_revision, {})
            result_id = str(uuid4())
            new_question = {**parsed["main_question"], "id": str(uuid4()), "generation_id": result_id}
            questions[body.question_index] = new_question
            frozen_input = generation_snapshot(generation_id=result_id, operation="regenerate",
                record_id=record_id, record_revision=record_revision,
                content=anonymize_text(record.content, sensitive_words), messages=messages,
                filled=filled, max_tokens=max_tokens, output_ids=[new_question["id"]],
                source_generation_id=item.source_question.get("generation_id"))
            frozen_input.update(source_guidance_id=guidance_id, feedback_id=operation_id,
                                outputs=[deepcopy(new_question)], accepted=True)
            replacement = ThinkGuidance(id=result_id, record_id=record_id, user_id=user_id, questions=questions,
                generation_snapshot=frozen_input,
                harness_score=evaluation.score, status="answered" if any(q.get("answer") for q in questions) else "pending")
            db.add(replacement)
            db.flush()
            outcome = "succeeded"
            trace_event("business_result", feedback_id=operation_id, guidance_id=result_id, output=artifact(questions), prepared=True)
    except asyncio.CancelledError:
        error_code = "cancelled"
        db.rollback()
        raise
    except HTTPException as error:
        error_code = "input_changed" if error.status_code in {404, 409} else "output_rejected"
        db.rollback()
    except Exception:
        error_code = "unavailable"
        db.rollback()
    finally:
        metrics = {"elapsed_ms": round((time.monotonic() - started) * 1000, 3)}
        if trace:
            metrics["usage_summary"] = trace.document["usage_summary"]
            metrics["provider_calls"] = [span["attributes"] for span in trace.document["spans"] if span["name"] == "provider_call"]
            # Persist cost/config metadata; model messages and content stay in opt-in trace files.
            metrics["provider_calls"] = [{key: value for key, value in call.items() if key in {
                "request", "usage", "provider_model", "response_id", "finish_reason", "reason", "http_status"
            }} for call in metrics["provider_calls"]]
            metrics["template"] = {"name": "regenerate_question", "version": "1.0"}
        changed = db.execute(update(GuidanceFeedback).where(GuidanceFeedback.id == operation_id, GuidanceFeedback.status == "pending").values(
            status=outcome, error_code=error_code, result_guidance_id=result_id if outcome == "succeeded" else None,
            result_question=new_question if outcome == "succeeded" else None,
            trace_id=trace.document["trace_id"] if trace else None, metrics=metrics))
        if changed.rowcount:
            db.commit()
            if trace:
                trace.document["result_persisted"] = outcome == "succeeded"
                trace.persist()
        else:
            db.rollback()
    db.expire_all()
    return feedback_out(owned_feedback(db, user_id, operation_id), db, include_guidance=True)
