import asyncio
import json

import pytest

from ai import client as ai_client
from ai.tracing import artifact, evaluation_labels, record, span, trace_scope


def documents(directory):
    return [json.loads(path.read_text(encoding="utf-8")) for path in directory.glob("*.json")]


def test_metadata_mode_hashes_content_and_private_mode_is_explicit(tmp_path):
    with trace_scope("metadata", tmp_path):
        record("example", content=artifact("private diary"))
    with trace_scope("private", tmp_path, "private"):
        record("example", content=artifact("private diary"))
    traces = {item["name"]: item for item in documents(tmp_path)}
    assert "private diary" not in json.dumps(traces["metadata"])
    assert traces["private"]["spans"][0]["attributes"]["content"]["value"] == "private diary"


def test_concurrent_traces_keep_labels_and_parent_spans_isolated(tmp_path):
    async def work(identifier):
        with evaluation_labels(case_id=identifier):
            with trace_scope("case", tmp_path):
                with span("outer"):
                    await asyncio.sleep(0)
                    record("child", case_id=identifier)

    async def together():
        await asyncio.gather(work("a"), work("b"))

    asyncio.run(together())
    traces = documents(tmp_path)
    assert len(traces) == 2
    for trace in traces:
        outer, child = trace["spans"]
        assert child["parent_span_id"] == outer["span_id"]
        assert child["attributes"]["case_id"] == trace["labels"]["case_id"]


def test_cancelled_trace_is_finalized_without_exception_text(tmp_path):
    async def operation():
        with trace_scope("cancel", tmp_path):
            with span("waiting"):
                raise asyncio.CancelledError("private detail")
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(operation())
    trace = documents(tmp_path)[0]
    assert trace["status"] == trace["spans"][0]["status"] == "cancelled"
    assert "private detail" not in json.dumps(trace)


def test_failed_sink_preserves_business_result(tmp_path):
    blocked = tmp_path / "file"
    blocked.write_text("occupied")
    with trace_scope("operation", blocked) as trace:
        record("still_working")
    assert trace.document["status"] == "completed"
    assert trace.document["persistence_errors"] > 0


def test_transport_retry_usage_and_payload_are_recorded(tmp_path, monkeypatch):
    monkeypatch.setattr(ai_client, "AI_API_KEY", "dummy")
    calls = 0

    async def provider(url, payload):
        nonlocal calls
        calls += 1
        message = {"content": "", "reasoning_content": "hidden"} if calls == 1 else {"content": "{}"}
        return {"id": str(calls), "model": "stub", "choices": [{"message": message, "finish_reason": "stop"}],
                "usage": {"total_tokens": 12, "prompt_tokens": 10, "completion_tokens": 2}}

    monkeypatch.setattr(ai_client, "_post_chat", provider)
    with trace_scope("retry", tmp_path, "private"):
        result, retries = asyncio.run(ai_client.call_ai_with_retry([{"role": "user", "content": "diary"}]))
    trace = documents(tmp_path)[0]
    assert result == "{}" and retries == 0
    assert trace["usage_summary"]["provider_attempts"] == 2
    assert trace["usage_summary"]["total_tokens"] == 24
    assert "hidden" not in json.dumps(trace)
    attempts = [s for s in trace["spans"] if s["name"] == "provider_call"]
    assert attempts[1]["attributes"]["reason"] == "empty_content_disable_thinking"
    assert attempts[0]["attributes"]["response_id"] == "1"


def test_unknown_usage_remains_unknown(tmp_path):
    with trace_scope("partial", tmp_path):
        with span("provider_call", usage={"total_tokens": 10}):
            pass
        with span("provider_call"):
            pass
    usage = documents(tmp_path)[0]["usage_summary"]
    assert usage["known_total_tokens"] == 10
    assert usage["total_tokens"] is None
    assert usage["usage_unknown_attempts"] == 1


@pytest.mark.parametrize("long_record", [False, True])
@pytest.mark.parametrize("usage_known", [False, True])
def test_first_generation_persists_usage_without_trace_files(auth_client, create_record, monkeypatch, long_record, usage_known, db_session):
    monkeypatch.delenv("MINDTRACE_TRACE_DIR", raising=False)
    monkeypatch.setattr(ai_client, "AI_API_KEY", "dummy")
    content = "加班到深夜，回家路上很安静，但内心有一种平静。"
    record_id, _ = create_record(content * (100 if long_record else 1))
    calls = []

    async def provider(url, payload):
        calls.append(payload)
        if long_record and len(calls) == 1:
            value = {"essence": content}
        else:
            value = {"main_question": {"text": "加班到深夜让你疲惫，但那份平静是从哪里来的？", "style": "explore"},
                     "extended_questions": []}
        response = {"choices": [{"message": {"content": json.dumps(value, ensure_ascii=False)}}]}
        if usage_known:
            response["usage"] = {"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12}
        return response

    monkeypatch.setattr(ai_client, "_post_chat", provider)
    response = auth_client.post("/api/ai/generate-questions", json={"record_id": record_id})
    assert response.status_code == 200
    generated = response.json()
    metrics = generated["questions"][0]["generation_metrics"]
    assert metrics["scope"] == "guidance_generation"
    assert metrics["elapsed_ms"] >= 0
    count = 2 if long_record else 1
    assert metrics["usage_summary"]["provider_attempts"] == count
    assert metrics["usage_summary"]["total_tokens"] == (12 * count if usage_known else None)
    assert "messages" not in json.dumps(metrics)
    reloaded = auth_client.get(f"/api/think-guidance/{generated['id']}").json()
    assert reloaded["questions"][0]["generation_metrics"] == metrics
    from models.think_guidance import ThinkGuidance
    from models.record import Record
    frozen = db_session.get(ThinkGuidance, generated['id']).generation_snapshot
    assert frozen['messages'] == calls[-1]['messages']
    assert frozen['output_ids'] == [q['id'] for q in generated['questions']]
    assert frozen['generation_id'] == generated['id']
    assert 'generation_snapshot' not in reloaded
    assert frozen['content'] == content * (100 if long_record else 1)
    record_row = db_session.get(Record, record_id)
    record_row.content = '编辑后的日记'
    db_session.commit()
    db_session.expire_all()
    assert db_session.get(ThinkGuidance, generated['id']).generation_snapshot == frozen


def test_budget_block_is_excluded_from_dispatched_usage(tmp_path, monkeypatch):
    from ai.tracing import ProviderDispatchBlocked
    monkeypatch.setattr(ai_client, "AI_API_KEY", "dummy")

    async def blocked(url, payload):
        raise ProviderDispatchBlocked()

    monkeypatch.setattr(ai_client, "_post_chat", blocked)
    with trace_scope("blocked", tmp_path):
        result, _ = asyncio.run(ai_client.call_ai_with_retry([{"role": "user", "content": "test"}]))
    trace = documents(tmp_path)[0]
    assert result is None
    assert trace["usage_summary"]["provider_attempts"] == 0
    assert trace["usage_summary"]["usage_unknown_attempts"] == 0
    assert all(s["attributes"]["dispatch_blocked"] for s in trace["spans"] if s["name"] == "provider_call")


def test_middleware_captures_rejected_request(auth_client, tmp_path, monkeypatch):
    monkeypatch.setenv("MINDTRACE_TRACE_DIR", str(tmp_path))
    response = auth_client.post("/api/ai/generate-questions", json={})
    assert response.status_code == 422
    trace = documents(tmp_path)[0]
    assert trace["http_status"] == 422
    assert trace["business_status"] == "http_error"
    assert trace["response_elapsed_ms"] >= 0
    assert response.headers["x-trace-id"] == trace["trace_id"]


def test_normal_entry_preserves_answer_and_captures_outcome(auth_client, create_record, tmp_path, monkeypatch):
    monkeypatch.setenv("MINDTRACE_TRACE_DIR", str(tmp_path))
    monkeypatch.setenv("MINDTRACE_TRACE_CONTENT", "private")
    monkeypatch.setattr(ai_client, "AI_API_KEY", "dummy")
    record_id, _ = create_record("加班到深夜，回家路上很安静，但内心有一种平静。")

    async def provider(url, payload):
        value = {"main_question": {"text": "加班到深夜让你疲惫，但那份平静是从哪里来的？", "style": "explore"},
                 "extended_questions": [], "focus_topic": "加班与平静"}
        return {"choices": [{"message": {"content": json.dumps(value, ensure_ascii=False)}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12}}
    monkeypatch.setattr(ai_client, "_post_chat", provider)
    response = auth_client.post("/api/ai/generate-questions", json={"record_id": record_id})
    assert response.status_code == 200
    trace = next(t for t in documents(tmp_path) if t["trace_id"] == response.headers["x-trace-id"])
    assert trace["usage_summary"]["total_tokens"] == 12
    result = next(s for s in trace["spans"] if s["name"] == "business_result")
    assert result["attributes"]["persisted"] is True
    assert result["attributes"]["output"]["value"]["id"] == response.json()["id"]


def test_rate_limit_rejection_has_trace_without_provider_call(auth_client, create_record, tmp_path, monkeypatch):
    from routers.ai import pipeline
    from ai.hooks import RateLimitHook
    record_id, _ = create_record("今天想整理工作中的感受。")
    monkeypatch.setenv("MINDTRACE_TRACE_DIR", str(tmp_path))
    limiter = next(hook for hook in pipeline.pre_hooks if isinstance(hook, RateLimitHook))
    monkeypatch.setattr(limiter, "_max", 0)
    response = auth_client.post("/api/ai/generate-questions", json={"record_id": record_id})
    assert response.status_code == 429
    trace = documents(tmp_path)[0]
    assert trace["http_status"] == 429
    assert trace["usage_summary"]["provider_attempts"] == 0


def test_provider_cancellation_propagates_and_finalizes_trace(tmp_path, monkeypatch):
    monkeypatch.setattr(ai_client, "AI_API_KEY", "dummy")

    async def provider(url, payload):
        raise asyncio.CancelledError()

    monkeypatch.setattr(ai_client, "_post_chat", provider)
    with pytest.raises(asyncio.CancelledError):
        with trace_scope("cancel_provider", tmp_path):
            asyncio.run(ai_client.call_ai_with_retry([{"role": "user", "content": "test"}]))
    trace = documents(tmp_path)[0]
    provider_span = next(s for s in trace["spans"] if s["name"] == "provider_call")
    assert trace["status"] == provider_span["status"] == "cancelled"
    assert trace["usage_summary"]["total_tokens"] is None


def test_background_profile_trace_links_to_creating_request(create_record, db_engine, tmp_path, monkeypatch):
    from sqlalchemy.orm import sessionmaker
    from routers import profile
    monkeypatch.setattr(profile, "SessionLocal", sessionmaker(bind=db_engine))
    monkeypatch.setattr(ai_client, "AI_API_KEY", "dummy")

    async def provider(url, payload):
        return {"choices": [{"message": {"content": json.dumps({
            "trait_description": "近期关注自己的时间", "mental_model": None}, ensure_ascii=False)}}],
            "usage": {"total_tokens": 12}}

    monkeypatch.setattr(ai_client, "_post_chat", provider)
    for _ in range(9):
        create_record("今天想安排自己的时间。")
    monkeypatch.setenv("MINDTRACE_TRACE_DIR", str(tmp_path))
    create_record("今天继续观察工作和生活中的感受。")
    traces = documents(tmp_path)
    background = next(t for t in traces if t["name"] == "background_profile")
    request = next(t for t in traces if t["name"] == "/api/records")
    assert background["trigger_trace_id"] == request["trace_id"]
    assert background["status"] == "completed"
    assert background["usage_summary"]["provider_attempts"] == 1
