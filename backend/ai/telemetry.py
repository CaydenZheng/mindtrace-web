"""Persist AI outcomes without retaining prompts, diary text or provider errors."""
import json
import time
import uuid

from models.ai_evaluation import AIEvaluation
from models.fault_snapshot import FaultSnapshot
from ai.tracing import record


def save_outcome(db, user_id, request_type, filled, started, retries=0,
                 *, evaluation=None, accepted=True, fallback=False, error=None, commit=True, checks=None):
    details = evaluation.details.to_dict() if evaluation else {
        "scope": "structure_and_safety_only",
        "accepted": accepted,
    }
    if checks is not None:
        details.update({"scope": "structure_safety_and_explicit_rules", "checks": checks,
                        "semantic_quality_verified": False})
    record("output_decision", request_type=request_type, accepted=accepted,
           fallback=fallback, checks=details, outer_attempts=retries + 1)
    db.add(AIEvaluation(
        id=str(uuid.uuid4()), user_id=user_id, request_type=request_type,
        template_name=filled.template_name if filled else "",
        template_version=filled.template_version if filled else "",
        score=evaluation.score if evaluation else (1.0 if accepted else 0.0),
        level=evaluation.level if evaluation else ("white" if accepted else "black"),
        details_json=json.dumps(details),
        latency_ms=str(int((time.monotonic() - started) * 1000)),
        attempts=str(retries + 1), fallback_used=str(fallback).lower(),
    ))
    if error:
        db.add(FaultSnapshot(
            id=str(uuid.uuid4()), user_id=user_id, request_type=request_type,
            error_message=error, messages_preview="", retry_count=str(retries),
        ))
    if commit:
        db.commit()
