import json
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from sqlalchemy import update

from ai import client as ai_client
from ai.prompts.registry import fill_template, get_version
from models.guidance_feedback import GuidanceFeedback
from models.record import Record
from models.think_guidance import ThinkGuidance


@pytest.fixture
def feedback_case(auth_client, create_record, db_session, monkeypatch):
    record_id, _ = create_record("今天加班到深夜，回家后感到疲惫，终于有了自己的时间。")
    record = db_session.get(Record, record_id)
    source = ThinkGuidance(id=str(uuid4()), record_id=record_id, user_id=record.user_id, questions=[
        {"text": "加班到深夜之后，你最想留给自己的是什么？", "style": "explore", "answer": "想安静地休息。", "follow_up": "安静意味着什么？"},
        {"text": "你会怎样安排自己的时间？", "style": "explore", "answer": "先睡一觉。"},
    ], insight_summary={"mirror": "旧总结"}, status="summarized")
    db_session.add(source)
    db_session.commit()
    monkeypatch.setattr(ai_client, "AI_API_KEY", "dummy")
    calls = []

    async def provider(url, payload):
        calls.append(payload)
        return {"id": "test-response", "model": "test-model", "choices": [{"message": {"content": json.dumps({
            "main_question": {"text": "加班后的疲惫里，你希望为自己留出怎样的空间？", "style": "explore"},
            "extended_questions": [], "focus_topic": "加班"}, ensure_ascii=False)}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}}

    monkeypatch.setattr(ai_client, "_post_chat", provider)
    request = {"operation_id": str(uuid4()), "question_index": 0, "question_text": source.questions[0]["text"],
               "action": "regenerate", "rating": "rejected", "reason": "no_progress", "comment": "我已经说了想休息。", "visible_elapsed_ms": 900}
    return source.id, record_id, request, calls


def test_acceptance_is_idempotent_and_never_calls_provider(auth_client, db_session, feedback_case):
    guidance_id, _, body, calls = feedback_case
    body.update(action="accepted", rating="accepted")
    first = auth_client.post(f"/api/think-guidance/{guidance_id}/feedback", json=body)
    second = auth_client.post(f"/api/think-guidance/{guidance_id}/feedback", json=body)
    assert first.status_code == second.status_code == 200
    assert first.json()["id"] == second.json()["id"]
    assert db_session.query(GuidanceFeedback).count() == 1
    assert calls == []
    body["comment"] = "changed"
    assert auth_client.post(f"/api/think-guidance/{guidance_id}/feedback", json=body).status_code == 409


def test_negative_rating_is_saved_without_generation(auth_client, db_session, feedback_case):
    guidance_id, _, body, calls = feedback_case
    body.update(action="rejected", rating="rejected")
    response = auth_client.post(f"/api/think-guidance/{guidance_id}/feedback", json=body)
    assert response.status_code == 200
    assert response.json()["status"] == "recorded"
    assert db_session.query(ThinkGuidance).count() == 1
    assert calls == []
    body.update(operation_id=str(uuid4()), rating="accepted")
    assert auth_client.post(f"/api/think-guidance/{guidance_id}/feedback", json=body).status_code == 422


def test_regeneration_preserves_original_answers_and_records_costs(auth_client, db_session, feedback_case):
    guidance_id, record_id, body, calls = feedback_case
    response = auth_client.post(f"/api/think-guidance/{guidance_id}/feedback", json=body)
    assert response.status_code == 200, response.text
    event = response.json()
    assert event["status"] == "succeeded", event
    assert event["metrics"]["usage_summary"]["total_tokens"] == 15
    assert event["trace_id"]
    assert event["metrics"]["provider_calls"][0]["response_id"] == "test-response"
    assert "messages" not in event["metrics"]["provider_calls"][0]
    assert len(calls) == 1
    assert body["comment"] in calls[0]["messages"][1]["content"]
    replacement = event["guidance"]
    assert replacement["questions"][0].get("answer") is None
    assert replacement["questions"][1]["answer"] == "先睡一觉。"
    assert replacement["insight_summary"] is None
    db_session.expire_all()
    original = db_session.get(ThinkGuidance, guidance_id)
    assert original.questions[0]["answer"] == "想安静地休息。"
    assert original.insight_summary == {"mirror": "旧总结"}
    saved = db_session.get(ThinkGuidance, event['result_guidance_id'])
    assert saved.generation_snapshot['messages'] == calls[0]['messages']
    assert saved.generation_snapshot['feedback_id'] == event['id']
    assert saved.generation_snapshot['source_generation_id'] is None  # legacy origin remains unknown
    assert saved.generation_snapshot['output_ids'] == [event['result_question']['id']]
    assert event['result_question']['generation_id'] == saved.id
    assert 'generation_snapshot' not in replacement
    replay = auth_client.post(f"/api/think-guidance/{guidance_id}/feedback", json=body)
    assert replay.json()["result_guidance_id"] == event["result_guidance_id"]
    assert len(calls) == 1
    assert len(auth_client.get(f"/api/think-guidance/record/{record_id}").json()) == 2


def test_failed_generation_keeps_feedback_and_old_question(auth_client, db_session, feedback_case, monkeypatch):
    guidance_id, _, body, _ = feedback_case

    async def invalid(url, payload):
        return {"choices": [{"message": {"content": "{invalid"}}]}

    monkeypatch.setattr(ai_client, "_post_chat", invalid)
    event = auth_client.post(f"/api/think-guidance/{guidance_id}/feedback", json=body).json()
    assert event["status"] == "failed"
    assert event["error_code"] == "output_rejected"
    assert event["metrics"]["usage_summary"]["total_tokens"] is None
    assert event["result_guidance_id"] is None
    assert db_session.query(ThinkGuidance).count() == 1
    assert db_session.query(GuidanceFeedback).count() == 1


def test_concurrent_answer_update_prevents_stale_copy(auth_client, db_session, feedback_case, monkeypatch):
    guidance_id, _, body, _ = feedback_case
    provider = ai_client._post_chat

    async def concurrent(url, payload):
        db_session.execute(update(ThinkGuidance).where(ThinkGuidance.id == guidance_id).values(revision=ThinkGuidance.revision + 1))
        db_session.commit()
        return await provider(url, payload)

    monkeypatch.setattr(ai_client, "_post_chat", concurrent)
    event = auth_client.post(f"/api/think-guidance/{guidance_id}/feedback", json=body).json()
    assert event["status"] == "failed"
    assert event["error_code"] == "input_changed"
    assert db_session.query(ThinkGuidance).count() == 1
    assert event["metrics"]["usage_summary"]["total_tokens"] == 15


def test_repeated_question_is_rejected(auth_client, feedback_case, monkeypatch):
    guidance_id, _, body, _ = feedback_case

    async def repeated(url, payload):
        return {"choices": [{"message": {"content": json.dumps({"main_question": {"text": body["question_text"]}, "extended_questions": []})}}]}

    monkeypatch.setattr(ai_client, "_post_chat", repeated)
    event = auth_client.post(f"/api/think-guidance/{guidance_id}/feedback", json=body).json()
    assert event["status"] == "failed"


def test_comparison_metrics_and_receipt_keep_missing_data_distinct(auth_client, feedback_case):
    guidance_id, _, body, _ = feedback_case
    event = auth_client.post(f"/api/think-guidance/{guidance_id}/feedback", json=body).json()
    event_id = event["id"]
    compared = auth_client.post(f"/api/think-guidance/feedback/{event_id}/comparison", json={"choice": "new", "revision": 0})
    assert compared.status_code == 200
    assert compared.json()["revision"] == 1
    assert auth_client.post(f"/api/think-guidance/feedback/{event_id}/comparison", json={"choice": "old", "revision": 0}).status_code == 409
    assert auth_client.post(f"/api/think-guidance/feedback/{event_id}/receipt", json={"elapsed_ms": 1200}).status_code == 200
    metrics = auth_client.get("/api/think-guidance/feedback/metrics").json()
    assert metrics["question_count"] == 3  # Two original questions plus one replacement.
    assert metrics["rated_questions"] == 1
    assert metrics["rating_coverage"] == 1 / 3
    assert metrics["acceptance_rate_among_rated"] == 0
    assert metrics["comparisons"]["new"] == 1
    assert metrics["new_preferred_rate_among_compared"] == 1
    assert metrics["regeneration_success_rate_among_finished"] == 1
    assert metrics["total_tokens"] == 15


def test_other_user_cannot_access_feedback(auth_client, feedback_case):
    guidance_id, record_id, body, _ = feedback_case
    body.update(action="accepted", rating="accepted")
    event = auth_client.post(f"/api/think-guidance/{guidance_id}/feedback", json=body).json()
    registration = auth_client.post("/api/auth/register", json={"username": "another", "password": "secret123"}).json()
    auth_client.headers["Authorization"] = "Bearer " + registration["access_token"]
    assert auth_client.get(f"/api/think-guidance/feedback/{event['id']}").status_code == 404
    assert auth_client.get(f"/api/think-guidance/record/{record_id}/feedback").json() == []
    assert auth_client.post(f"/api/think-guidance/{guidance_id}/feedback", json={**body, "operation_id": str(uuid4())}).status_code == 404


def test_export_and_record_deletion_include_feedback(auth_client, db_session, feedback_case):
    guidance_id, record_id, body, _ = feedback_case
    body.update(action="accepted", rating="accepted")
    auth_client.post(f"/api/think-guidance/{guidance_id}/feedback", json=body)
    exported = auth_client.get("/api/auth/export").json()
    assert len(exported["guidance_feedback"]) == 1
    assert auth_client.delete(f"/api/records/{record_id}").status_code == 204
    assert db_session.query(GuidanceFeedback).count() == 0


def test_feedback_template_is_versioned_and_renders_all_inputs():
    values = dict(recordContent="正文", previousQuestion="原问题", otherQuestions="其他问题", feedbackReason="原因", feedbackComment="反馈", toneInstruction="温和")
    template = get_version("regenerate_question", "1.0")
    assert set(template.variables) == set(values)
    filled = fill_template("regenerate_question", values)
    for value in values.values():
        assert value in "\n".join(message["content"] for message in filled.messages)


def test_pending_replay_and_abandoned_operation_recovery(auth_client, db_session, feedback_case):
    guidance_id, record_id, body, calls = feedback_case
    item = GuidanceFeedback(id=body["operation_id"], user_id=db_session.get(Record, record_id).user_id,
        record_id=record_id, guidance_id=guidance_id, question_index=0, action="regenerate",
        status="pending", request=body, source_question={"id": f"{guidance_id}:0", "text": body["question_text"]})
    db_session.add(item)
    db_session.commit()
    replay = auth_client.post(f"/api/think-guidance/{guidance_id}/feedback", json=body)
    assert replay.json()["status"] == "pending"
    assert auth_client.get("/api/think-guidance/feedback/metrics").json()["provider_attempts"] is None
    assert calls == []
    item.created_at = datetime.now(timezone.utc) - timedelta(seconds=601)
    db_session.commit()
    recovered = auth_client.get(f"/api/think-guidance/feedback/{item.id}").json()
    assert recovered["error_code"] == "interrupted"
    metrics = auth_client.get("/api/think-guidance/feedback/metrics").json()
    assert metrics["incomplete_regenerations"] == 1
    assert metrics["total_tokens"] is None
    assert metrics["provider_attempts"] is None
    assert calls == []


def test_deletion_during_generation_does_not_resurrect_data(auth_client, db_session, feedback_case, monkeypatch):
    guidance_id, record_id, body, _ = feedback_case
    provider = ai_client._post_chat

    async def deleted(url, payload):
        db_session.query(GuidanceFeedback).filter_by(record_id=record_id).delete()
        db_session.query(ThinkGuidance).filter_by(record_id=record_id).delete()
        db_session.execute(update(Record).where(Record.id == record_id).values(is_deleted=True, revision=Record.revision + 1))
        db_session.commit()
        return await provider(url, payload)

    monkeypatch.setattr(ai_client, "_post_chat", deleted)
    assert auth_client.post(f"/api/think-guidance/{guidance_id}/feedback", json=body).status_code == 404
    assert db_session.query(GuidanceFeedback).count() == 0
    assert db_session.query(ThinkGuidance).count() == 0


def test_long_record_aggregates_condensation_and_regeneration_usage(auth_client, db_session, feedback_case, monkeypatch):
    guidance_id, record_id, body, calls = feedback_case
    record = db_session.get(Record, record_id)
    record.content *= 100
    db_session.commit()
    provider = ai_client._post_chat
    condensed = []

    async def long_context(url, payload):
        if not condensed:
            condensed.append(payload)
            return {"choices": [{"message": {"content": json.dumps({"essence": "加班后疲惫，希望休息。"})}}],
                    "usage": {"prompt_tokens": 20, "completion_tokens": 10, "total_tokens": 30}}
        return await provider(url, payload)

    monkeypatch.setattr(ai_client, "_post_chat", long_context)
    event = auth_client.post(f"/api/think-guidance/{guidance_id}/feedback", json=body).json()
    assert event["status"] == "succeeded", event
    assert event["metrics"]["usage_summary"]["provider_attempts"] == 2
    assert event["metrics"]["usage_summary"]["total_tokens"] == 45
    assert len(condensed) == len(calls) == 1
