"""Review R1-R9: real sessions/routes, synthetic provider responses and no external I/O."""
import asyncio
import json
import uuid

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from database import Base
from models.user import User
from models.record import Record
from models.think_guidance import ThinkGuidance
from models.echo import Echo
from models.ai_evaluation import AIEvaluation
from routers.ai import generate_questions, analyze_answer_v3, GenerateQuestionsRequest, AnalyzeAnswerRequestV3
from routers.think_guidance import answer_question
from routers.records import update_record, delete_record
from routers.profile import _refresh_profile_logic, update_profile, ProfileUpdate
from schemas.think_guidance import AnswerRequest
from schemas.record import RecordUpdate
from ai.context import get_record_context
from ai.output import validate_output, ProfileOutput

GOOD = '{"main_question":{"text":"加班让你感到疲惫，那份平静又是从哪里来的？","style":"explore"},"extended_questions":[],"focus_topic":"加班"}'


@pytest.fixture
def sessions(tmp_path):
    engine = create_engine("sqlite:///" + (tmp_path / "concurrency.db").as_posix())
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False)
    with factory() as a, factory() as b:
        user = User(id=str(uuid.uuid4()), username="synthetic", hashed_password="unused",
                    memory='{"trait_description":"旧画像","mental_model":{"core_themes":["原主题"]}}')
        a.add(user)
        a.add_all([Record(id=f"r{i}", user_id=user.id, content="加班以后思考工作与休息的关系。", record_date=f"2026-08-0{i}") for i in range(1, 4)])
        a.add(ThinkGuidance(id="g", user_id=user.id, record_id="r1", questions=[
            {"text": "第一个问题？", "answer": "我希望安心休息"}, {"text": "第二个问题？"},
        ]))
        a.commit()
        other = b.get(User, user.id)
        yield a, b, user, other
    engine.dispose()


def change_record(db, user, *, delete=False, record_id="r1"):
    if delete:
        delete_record(record_id, db, user)
    else:
        update_record(record_id, RecordUpdate(revision=db.get(Record, record_id).revision, content="编辑之后的新内容，已经不再是原先的日记。"), True, db, user)


def assert_conflict(awaitable):
    with pytest.raises(HTTPException) as error:
        asyncio.run(awaitable)
    assert error.value.status_code == 409


def test_followup_cannot_overwrite_answer_submitted_while_waiting(sessions, monkeypatch):
    a, b, user, other = sessions

    async def provider(*args, **kwargs):
        answer_question("g", AnswerRequest(question_index=1, answer="等待期间提交的新答案"), b, other)
        return '{"content":{"text":"你说的安心意味着什么？"}}', 0

    monkeypatch.setattr("routers.ai.call_ai_with_retry", provider)
    assert_conflict(analyze_answer_v3(AnalyzeAnswerRequestV3(guidance_id="g"), a, user))
    a.expire_all()
    assert a.get(ThinkGuidance, "g").questions[1]["answer"] == "等待期间提交的新答案"
    assert "follow_up" not in a.get(ThinkGuidance, "g").questions[0]
    assert a.query(AIEvaluation).filter_by(request_type="follow_up").count() == 0


def test_two_answers_from_same_version_conflict_then_retry_preserves_both(sessions):
    a, b, user, other = sessions
    first_snapshot, second_snapshot = a.get(ThinkGuidance, "g"), b.get(ThinkGuidance, "g")
    assert first_snapshot.revision == second_snapshot.revision
    answer_question("g", AnswerRequest(question_index=0, answer="答案一"), a, user)
    with pytest.raises(HTTPException) as error:
        answer_question("g", AnswerRequest(question_index=1, answer="答案二"), b, other)
    assert error.value.status_code == 409
    answer_question("g", AnswerRequest(question_index=1, answer="答案二"), b, other)
    a.expire_all()
    assert [q["answer"] for q in a.get(ThinkGuidance, "g").questions] == ["答案一", "答案二"]


def test_summary_published_during_followup_is_not_overwritten(sessions, monkeypatch):
    a, b, user, other = sessions
    calls = []

    async def provider(*args, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            await analyze_answer_v3(AnalyzeAnswerRequestV3(guidance_id="g", action="summarize"), b, other)
            return '{"content":{"text":"你的安心来自哪里？"}}', 0
        return '{"content":{"mirror":"并发生成的新总结"}}', 0

    monkeypatch.setattr("routers.ai.call_ai_with_retry", provider)
    assert_conflict(analyze_answer_v3(AnalyzeAnswerRequestV3(guidance_id="g"), a, user))
    a.expire_all()
    assert a.get(ThinkGuidance, "g").insight_summary["mirror"] == "并发生成的新总结"
    assert a.get(ThinkGuidance, "g").status == "summarized"


@pytest.mark.parametrize("delete", [False, True])
def test_generation_discards_result_after_edit_or_delete(sessions, monkeypatch, delete):
    a, b, user, other = sessions

    async def provider(*args, **kwargs):
        change_record(b, other, delete=delete)
        return GOOD, 0

    monkeypatch.setattr("routers.ai.call_ai_with_retry", provider)
    assert_conflict(generate_questions(GenerateQuestionsRequest(record_id="r1"), a, user))
    assert a.query(ThinkGuidance).filter_by(record_id="r1").count() == 0


def test_duplicate_generation_publishes_only_one_result(sessions, monkeypatch):
    a, b, user, other = sessions
    calls = []

    async def provider(*args, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            await generate_questions(GenerateQuestionsRequest(record_id="r2"), b, other)
        return GOOD, 0

    monkeypatch.setattr("routers.ai.call_ai_with_retry", provider)
    assert_conflict(generate_questions(GenerateQuestionsRequest(record_id="r2"), a, user))
    assert a.query(ThinkGuidance).filter_by(record_id="r2").count() == 1


def test_condensation_cannot_restore_cache_after_edit(sessions, monkeypatch):
    a, b, user, other = sessions
    record = a.get(Record, "r1")
    record.content = "长记录内容" * 500
    a.commit()

    async def provider(*args, **kwargs):
        change_record(b, other)
        return '{"essence":"已经过期的摘要"}', 0

    monkeypatch.setattr("ai.context.call_ai_with_retry", provider)
    assert_conflict(get_record_context(record, a))
    a.expire_all()
    assert a.get(Record, "r1").ai_summary is None


@pytest.mark.parametrize("delete", [False, True])
def test_echo_cannot_restore_stale_result(sessions, monkeypatch, delete):
    from routers.echo import generate_echo
    a, b, user, other = sessions
    a.get(Record, "r1").keywords = ["加班"]
    a.commit()

    async def provider(*args, **kwargs):
        change_record(b, other, delete=delete)
        return '{"connection":"旧内容的回响","selected_indices":[1]}', 0

    monkeypatch.setattr("routers.echo.call_ai_with_retry", provider)
    assert_conflict(generate_echo("r1", a, user))
    assert a.query(Echo).filter_by(record_id="r1").count() == 0


@pytest.fixture
def echo_sessions(sessions):
    a, b, user, other = sessions
    a.get(Record, "r1").keywords = ["加班"]
    a.commit()
    return a, b, user, other


def echo_response(indices=(1,)):
    return json.dumps({
        "connection": "你在两次加班后都提到了休息。" if indices else "",
        "selected_indices": list(indices),
        "history_snippets": [{"date": "2026-08-02", "excerpt": "加班以后思考工作与休息的关系。"}],
    }, ensure_ascii=False), 0


@pytest.mark.parametrize("change", ["edit", "delete", "soft_delete", "owner"])
@pytest.mark.parametrize("selected", [(1,), (2,), ()])
def test_echo_guards_all_historical_inputs(echo_sessions, monkeypatch, change, selected):
    """Changed candidates must fail even when unselected or AI returns empty."""
    from routers.echo import generate_echo
    a, b, user, other = echo_sessions
    # An unrelated existing result must survive the failed publication.
    a.add(Echo(id="unaffected", user_id=user.id, record_id="r1",
               related_record_ids=["r3"], input_record_ids=["r3"], echo_content="原有有效回响"))
    a.commit()

    async def provider(messages, **kwargs):
        assert "2026-08-02" in str(messages)
        assert "2026-08-03" in str(messages)
        if change in ("edit", "delete"):
            change_record(b, other, delete=change == "delete", record_id="r2")
        else:
            history = b.get(Record, "r2")
            if change == "soft_delete":
                history.is_deleted = True
            else:
                history.user_id = "different-owner"
            b.commit()
        return echo_response(selected)

    monkeypatch.setattr("routers.echo.call_ai_with_retry", provider)
    assert_conflict(generate_echo("r1", a, user))
    a.expire_all()
    assert [(e.id, e.echo_content) for e in a.query(Echo).all()] == [("unaffected", "原有有效回响")]
    assert a.get(Record, "r1").echo_generation == 0
    assert a.query(AIEvaluation).filter_by(request_type="echo").count() == 0


def test_echo_snapshot_survives_session_expiration(echo_sessions, monkeypatch):
    """Even session expiration while waiting must not replace input versions."""
    from routers.echo import generate_echo
    a, b, user, other = echo_sessions
    a.get(Record, "r1").content = "加班以后思考工作与休息的关系。" * 200
    a.commit()

    async def forbidden_condense(*args, **kwargs):
        pytest.fail("Echo must use raw excerpts, not an AI-generated condensation")

    async def provider(messages, **kwargs):
        assert "编辑之后的新内容" not in str(messages)
        change_record(b, other, record_id="r2")
        a.commit()  # Expire ORM objects while the captured prompt is in flight.
        return echo_response()

    monkeypatch.setattr("ai.context.call_ai_with_retry", forbidden_condense)
    monkeypatch.setattr("routers.echo.call_ai_with_retry", provider)
    assert_conflict(generate_echo("r1", a, user))
    assert a.query(Echo).count() == 0
    assert a.get(Record, "r1").echo_generation == 0
    assert a.query(AIEvaluation).filter_by(request_type="echo").count() == 0


@pytest.mark.parametrize("unrelated_change", [False, True])
def test_echo_publishes_with_unchanged_inputs(echo_sessions, monkeypatch, unrelated_change):
    from routers.echo import generate_echo
    a, b, user, other = echo_sessions
    a.add(Record(id="unrelated", user_id=user.id, content="完全不同的人工文本", keywords=[]))
    a.commit()

    async def provider(*args, **kwargs):
        if unrelated_change:
            change_record(b, other, record_id="unrelated")
        return echo_response((2,))

    monkeypatch.setattr("routers.echo.call_ai_with_retry", provider)
    result = asyncio.run(generate_echo("r1", a, user))
    assert result.related_record_ids == ["r3"]
    saved = a.get(Echo, result.id)
    assert saved.input_record_ids == ["r2", "r3"]
    assert saved.history_snippets and saved.echo_content
    assert a.get(Record, "r1").echo_generation == 1
    assert a.get(Record, "r2").revision == a.get(Record, "r3").revision == 0
    assert a.query(AIEvaluation).filter_by(request_type="echo").count() == 1


def test_duplicate_echo_keeps_only_newer_publication(echo_sessions, monkeypatch):
    from routers.echo import generate_echo
    a, b, user, other = echo_sessions
    published = []

    async def provider(*args, **kwargs):
        if not published:
            published.append(None)
            published[0] = await generate_echo("r1", b, other)
        return echo_response()

    monkeypatch.setattr("routers.echo.call_ai_with_retry", provider)
    assert_conflict(generate_echo("r1", a, user))
    assert [e.id for e in a.query(Echo).all()] == [published[0].id]
    assert a.get(Record, "r1").echo_generation == 1
    assert a.query(AIEvaluation).filter_by(request_type="echo").count() == 1


@pytest.mark.parametrize("change", ["content", "title", "record_date", "clear", "delete"])
@pytest.mark.parametrize("history_id", ["r2", "r3"])
def test_saved_echo_expires_for_selected_and_unselected_inputs(echo_sessions, monkeypatch, change, history_id):
    from routers.echo import generate_echo, list_echos_by_record, get_echo
    a, b, user, other = echo_sessions

    async def provider(*args, **kwargs):
        return echo_response()

    monkeypatch.setattr("routers.echo.call_ai_with_retry", provider)
    published = asyncio.run(generate_echo("r1", a, user))
    assert published.related_record_ids == ["r2"]
    if change == "delete":
        delete_record(history_id, b, other)
    else:
        fields = {"content": "新的人工正文", "title": "新的标题", "record_date": "2026-09-01"}
        body = RecordUpdate(revision=b.get(Record, history_id).revision, **({change: fields[change]} if change in fields else {}))
        update_record(history_id, body, change == "clear", b, other)
    a.expire_all()
    assert list_echos_by_record("r1", a, user) == []
    with pytest.raises(HTTPException) as error:
        get_echo(published.id, a, user)
    assert error.value.status_code == 404
    assert a.query(Echo).count() == 0


@pytest.mark.parametrize("delete", [False, True])
def test_echo_invalidation_is_exact_and_user_scoped(echo_sessions, delete):
    a, b, user, other = echo_sessions
    outsider = User(id="outsider", username="outsider", hashed_password="unused")
    a.add(outsider)
    a.add_all([
        Echo(id="own", user_id=user.id, record_id="r2", input_record_ids=[]),
        Echo(id="dependent", user_id=user.id, record_id="r1", input_record_ids=["r2"]),
        Echo(id="legacy", user_id=user.id, record_id="r1", related_record_ids=["r3"]),
        Echo(id="unrelated", user_id=user.id, record_id="r1", input_record_ids=["r3"]),
        Echo(id="substring", user_id=user.id, record_id="r1", input_record_ids=["r20"]),
        Echo(id="other-user", user_id=outsider.id, record_id="other-record", input_record_ids=["r2"]),
        Echo(id="other-legacy", user_id=outsider.id, record_id="other-record"),
    ])
    a.commit()
    change_record(b, other, delete=delete, record_id="r2")
    a.expire_all()
    assert {e.id for e in a.query(Echo).all()} == {"unrelated", "substring", "other-user", "other-legacy"}


@pytest.mark.parametrize("change", ["record", "profile"])
def test_profile_refresh_cannot_replace_newer_inputs(sessions, monkeypatch, change):
    a, b, user, other = sessions

    async def provider(*args, **kwargs):
        if change == "record":
            change_record(b, other)
        else:
            update_profile(ProfileUpdate(trait_description="手动编辑的新画像"), b, other)
        return '{"trait_description":"过期的 AI 画像","mental_model":null}', 0

    monkeypatch.setattr("routers.profile.call_ai_with_retry", provider)
    assert_conflict(_refresh_profile_logic(a, user))
    a.refresh(user)
    assert "过期" not in user.memory
    if change == "record":
        assert "原主题" not in user.memory
        assert json.loads(user.memory)["needs_refresh"] is True
    else:
        assert "原主题" in user.memory
        assert "手动编辑的新画像" in user.memory


@pytest.mark.parametrize("raw", [
    '{"trait_description":"partial","mental_model":{"core_themes":["unfinished',
    '{"trait_description":"missing field"}',
    '{"trait_description":"bad type","mental_model":[]}',
])
def test_incomplete_profile_never_replaces_existing(sessions, monkeypatch, raw):
    a, b, user, other = sessions
    old = user.memory

    async def provider(*args, **kwargs):
        return raw, 0

    monkeypatch.setattr("routers.profile.call_ai_with_retry", provider)
    assert validate_output(raw, ProfileOutput) is None
    with pytest.raises(HTTPException) as error:
        asyncio.run(_refresh_profile_logic(a, user))
    assert error.value.status_code == 502
    a.refresh(user)
    assert user.memory == old


@pytest.mark.parametrize("value", [None, {"core_themes": ["完整主题"]}])
def test_complete_profile_accepts_explicit_null_or_model(value):
    assert validate_output(json.dumps({"trait_description": "完整描述", "mental_model": value}), ProfileOutput) is not None


@pytest.mark.parametrize("json_mode", [False, True])
def test_retry_preserves_output_contract(monkeypatch, json_mode):
    from ai.client import call_ai_with_retry
    calls = []

    async def provider(messages, **kwargs):
        calls.append(list(messages))
        return None if len(calls) == 1 else ('{"answer":"ok"}' if json_mode else "纯文本摘要")

    monkeypatch.setattr("ai.client.call_ai", provider)
    result, attempts = asyncio.run(call_ai_with_retry([{"role": "user", "content": "test"}], json_object=json_mode))
    assert attempts == 1 and result
    retry = calls[1][-1]["content"]
    assert ("严格按照 JSON" in retry) is json_mode
    assert ("返回纯文本" in retry) is not json_mode


@pytest.mark.parametrize("result", ['{"summary":"synthetic profile"}', '```text\nwrapped\n```', "长" * 51, " "])
def test_memory_rejects_wrapping_and_excess_length(monkeypatch, result):
    from ai.memory import compress_memory

    async def provider(*args, **kwargs):
        return result, 1

    monkeypatch.setattr("ai.memory.call_ai_with_retry", provider)
    assert asyncio.run(compress_memory("人工对话记录")) == ""


def test_real_sentry_event_contains_no_private_payload():
    import sentry_sdk
    from sentry_sdk.transport import Transport
    from fastapi import FastAPI, Request
    from fastapi.testclient import TestClient
    from monitoring import init_monitoring

    events = []

    class MemoryTransport(Transport):
        def capture_envelope(self, envelope):
            for item in envelope.items:
                if item.type == "event":
                    events.append(item.payload.json)

    app = FastAPI()
    markers = {key: "PRIVATE_" + key.upper() for key in ("content", "answer", "memory", "prompt", "authorization")}

    @app.post("/api/records")
    async def fail(request: Request):
        payload = await request.json()
        sentry_sdk.add_breadcrumb(message=json.dumps(payload), data=payload)
        sentry_sdk.set_context("private", payload)
        raise ValueError(json.dumps(payload))

    with init_monitoring("https://public@example.invalid/1", transport=MemoryTransport):
        with TestClient(app, raise_server_exceptions=False) as client:
            response = client.post("/api/records?secret=PRIVATE_QUERY", json=markers,
                                   headers={"Authorization": "Bearer PRIVATE_TOKEN", "Cookie": "secret=PRIVATE_COOKIE"})
        sentry_sdk.flush()
    assert response.status_code == 500 and events
    encoded = json.dumps(events)
    for marker in [*markers.values(), "PRIVATE_QUERY", "PRIVATE_TOKEN", "PRIVATE_COOKIE"]:
        assert marker not in encoded
    assert "ValueError" in encoded
    assert "test_review_regressions.py" in encoded
    assert "lineno" in encoded


def test_proxy_trust_preserves_independent_buckets_and_ignores_untrusted_headers():
    from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware
    from middleware.rate_limit import IPRateLimiter
    limiter = IPRateLimiter(max_requests=1)
    seen = []

    async def application(scope, receive, send):
        ip = scope["client"][0]
        seen.append(ip)
        limiter.check(ip)

    middleware = ProxyHeadersMiddleware(application, trusted_hosts=["172.30.241.2"])

    def call(peer, forwarded):
        # Nginx overwrites XFF with the socket remote address; backend trusts only its fixed peer.
        scope = {"type": "http", "scheme": "http", "client": (peer, 1234),
                 "headers": [(b"x-forwarded-for", forwarded.encode())]}
        asyncio.run(middleware(scope, None, None))

    call("172.30.241.2", "198.51.100.1")
    call("172.30.241.2", "198.51.100.2")
    call("198.51.100.3", "spoof-one")
    with pytest.raises(HTTPException) as error:
        call("198.51.100.3", "spoof-two")
    assert error.value.status_code == 429
    assert seen == ["198.51.100.1", "198.51.100.2", "198.51.100.3", "198.51.100.3"]
