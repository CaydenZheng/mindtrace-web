"""Regressions for output gates, outbound privacy, history selection and operations."""
import asyncio
import json
import sqlite3
from contextlib import closing
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from ai.anonymize import get_sensitive_words
from ai.client import call_ai_with_retry
from ai.context import get_record_context
from ai.harness import extract_json
from ai.output import validate_output, FollowUpOutput
from models.ai_evaluation import AIEvaluation
from models.fault_snapshot import FaultSnapshot
from models.record import Record
from models.think_guidance import ThinkGuidance
from models.user import User
from sqlite_backup import backup_database


GOOD_QUESTION = json.dumps({
    "main_question": {"text": "加班到深夜让你疲惫，但那份平静是从哪里来的？", "style": "explore"},
    "extended_questions": [], "focus_topic": "加班与平静",
}, ensure_ascii=False)


def seed_history(db, user_id, count):
    records = [Record(user_id=user_id, content=f"历史标记{i:02d}：加班后思考工作的意义。",
                      record_date=f"2026-08-{i:02d}") for i in range(1, count + 1)]
    db.add_all(records)
    db.commit()
    return records


@pytest.mark.parametrize("raw", [
    '{"main_question":"类型错误"}', '[]', '"text"',
    GOOD_QUESTION.replace("加班到深夜让你疲惫", "你必须辞职并离开"),
])
def test_invalid_generation_falls_back_and_records_fault(auth_client, create_record, db_session, monkeypatch, raw):
    record_id, _ = create_record("加班到深夜，回家后思考自己的选择。")

    async def fake_ai(*args, **kwargs):
        return raw, 1

    monkeypatch.setattr("routers.ai.call_ai_with_retry", fake_ai)
    response = auth_client.post("/api/ai/generate-questions", json={"record_id": record_id})
    assert response.status_code == 200, response.text
    assert response.json()["harness_score"] == 0.3
    assert "你必须" not in response.text
    evaluation = db_session.query(AIEvaluation).one()
    assert evaluation.level == "black"
    assert evaluation.fallback_used == "true"
    assert evaluation.attempts == "2"
    fault = db_session.query(FaultSnapshot).one()
    assert fault.messages_preview == ""
    assert fault.error_message == "AI output rejected"


@pytest.mark.parametrize("raw", ['[]', '42', 'null', '"text"', '```json\n[]\n```'])
def test_json_extraction_rejects_non_objects(raw):
    assert extract_json(raw) is None


def test_escaped_prohibited_text_and_blank_text_rejected():
    assert validate_output(json.dumps({"content": {"text": "你必须立刻辞职"}}), FollowUpOutput) is None
    assert validate_output('{"content":{"text":"   "}}', FollowUpOutput) is None


@pytest.mark.parametrize("action,raw", [
    ("follow_up", '{"content":{"text":[]}}'),
    ("summarize", '{"content":{"mirror":"新内容","thread":[]}}'),
])
def test_invalid_analysis_preserves_existing_guidance(auth_client, create_record, db_session, monkeypatch, action, raw):
    record_id, _ = create_record("加班之后，我想慢下来思考。")
    user = db_session.query(User).one()
    original_summary = {"mirror": "已有总结"}
    original_questions = [{"text": "什么让你想慢下来？", "answer": "我想看清自己的想法"}]
    guidance = ThinkGuidance(id="invalid-analysis", user_id=user.id, record_id=record_id,
                            questions=original_questions, insight_summary=original_summary)
    db_session.add(guidance)
    db_session.commit()

    async def fake_ai(*args, **kwargs):
        return raw, 0

    monkeypatch.setattr("routers.ai.call_ai_with_retry", fake_ai)
    response = auth_client.post("/api/ai/analyze-answer", json={"guidance_id": guidance.id, "action": action})
    assert response.status_code == 502, response.text
    db_session.refresh(guidance)
    assert guidance.insight_summary == original_summary
    assert guidance.questions == original_questions


def test_invalid_manual_profile_rejected_before_persistence(auth_client, db_session):
    response = auth_client.put("/api/profile", json={"mental_model": {"core_themes": [123]}})
    assert response.status_code == 422
    assert not db_session.query(User).one().memory


@pytest.mark.parametrize("enabled", [True, False])
def test_followup_redacts_all_rendered_fields_only_when_enabled(auth_client, create_record, db_session, monkeypatch, enabled):
    secret = "私人名字甲乙"
    user = db_session.query(User).one()
    user.preferences = {"anonymize": enabled, "sensitive_words": [secret]}
    user.memory = json.dumps({"trait_description": secret, "mental_model": {"core_themes": [secret]}})
    record_id, _ = create_record((secret + "很长的一段生活记录。") * 200)
    record = db_session.get(Record, record_id)
    record.ai_summary = "旧缓存里也有" + secret
    guidance = ThinkGuidance(id="guide", user_id=user.id, record_id=record_id,
                            questions=[{"text": secret + "如何影响你？", "answer": secret + "让我安心"}])
    db_session.add(guidance)
    db_session.commit()
    captured = []

    async def fake_ai(messages, **kwargs):
        captured.extend(messages)
        return '{"content":{"text":"这份安心让你想到了什么？"}}', 0

    monkeypatch.setattr("routers.ai.call_ai_with_retry", fake_ai)
    response = auth_client.post("/api/ai/analyze-answer", json={"guidance_id": "guide", "action": "follow_up"})
    assert response.status_code == 200, response.text
    outbound = json.dumps(captured, ensure_ascii=False)
    assert (secret in outbound) is not enabled
    assert secret in record.content
    assert secret in record.ai_summary
    assert db_session.query(AIEvaluation).one().request_type == "follow_up"


def test_cache_respects_changed_sensitive_words(db_session):
    record = SimpleNamespace(content="生活记录" * 600, ai_summary="旧名字和新名字")
    context = asyncio.run(get_record_context(record, db_session, ["新名字"]))
    assert "新名字" not in context
    assert "旧名字" in context
    assert get_sensitive_words(SimpleNamespace(preferences={"anonymize": False, "sensitive_words": ["旧名字"]})) == []


def test_profile_uses_latest_twenty_and_reports_total(auth_client, db_session, monkeypatch):
    user = db_session.query(User).one()
    seed_history(db_session, user.id, 21)
    user.preferences = {"anonymize": True, "sensitive_words": ["秘密姓名"]}
    user.memory = json.dumps({"trait_description": "秘密姓名喜欢读书"})
    db_session.commit()
    captured = []

    async def fake_ai(messages, **kwargs):
        captured.extend(messages)
        return '{"trait_description":"正在探索工作与生活的关系","mental_model":null}', 0

    monkeypatch.setattr("routers.profile.call_ai_with_retry", fake_ai)
    response = auth_client.post("/api/profile/refresh")
    assert response.status_code == 200, response.text
    assert response.json()["record_count"] == 21
    outbound = json.dumps(captured, ensure_ascii=False)
    assert "历史标记01" not in outbound
    assert outbound.index("历史标记02") < outbound.index("历史标记21")
    assert "秘密姓名" not in outbound


def test_invalid_profile_does_not_replace_existing_memory(auth_client, db_session, monkeypatch):
    user = db_session.query(User).one()
    seed_history(db_session, user.id, 3)
    original = '{"trait_description":"原画像","mental_model":{"core_themes":["阅读"]}}'
    user.memory = original
    db_session.commit()

    async def fake_ai(*args, **kwargs):
        return '{"trait_description": ["错误类型"]}', 0

    monkeypatch.setattr("routers.profile.call_ai_with_retry", fake_ai)
    for _ in range(3):
        assert auth_client.post("/api/profile/refresh").status_code == 502
    assert auth_client.post("/api/profile/refresh").status_code == 429
    db_session.refresh(user)
    assert user.memory == original


def test_generate_uses_latest_five(auth_client, db_session, monkeypatch):
    user = db_session.query(User).one()
    records = seed_history(db_session, user.id, 8)
    captured = []

    async def fake_ai(messages, **kwargs):
        captured.extend(messages)
        return GOOD_QUESTION, 0

    monkeypatch.setattr("routers.ai.call_ai_with_retry", fake_ai)
    response = auth_client.post("/api/ai/generate-questions", json={"record_id": records[0].id})
    assert response.status_code == 200
    outbound = json.dumps(captured, ensure_ascii=False)
    assert "历史标记02" not in outbound and "历史标记03" not in outbound
    assert outbound.index("历史标记04") < outbound.index("历史标记08")


def test_echo_indices_match_prompt_order(auth_client, db_session, monkeypatch):
    user = db_session.query(User).one()
    old, recent, current = seed_history(db_session, user.id, 3)
    current.keywords = ["加班"]
    db_session.commit()
    monkeypatch.setattr("routers.echo._match_related_records", lambda *args: [recent, old])
    captured = []

    async def fake_ai(messages, **kwargs):
        captured.extend(messages)
        return '{"connection":"你在这些记录中都写到了加班后的思考。","selected_indices":[1,1]}', 0

    monkeypatch.setattr("routers.echo.call_ai_with_retry", fake_ai)
    response = auth_client.post(f"/api/echo/generate/{current.id}")
    assert response.status_code == 200, response.text
    assert response.json()["related_record_ids"] == [old.id]
    outbound = json.dumps(captured, ensure_ascii=False)
    assert outbound.index("历史标记01") < outbound.index("历史标记02")


def test_failed_keyword_extraction_without_candidates_returns_empty(auth_client, create_record, monkeypatch):
    record_id, _ = create_record("今天我想慢下来看看周围。")

    async def fake_ai(*args, **kwargs):
        return None, 2

    monkeypatch.setattr("routers.echo.call_ai_with_retry", fake_ai)
    response = auth_client.post(f"/api/echo/generate/{record_id}")
    assert response.status_code == 200, response.text
    assert response.json()["empty"] is True
    assert "theme" in response.json()


def test_calendar_and_date_query_include_unloaded_history_and_isolate_users(auth_client, db_session):
    user = db_session.query(User).one()
    records = seed_history(db_session, user.id, 25)
    records[1].is_deleted = True
    db_session.add(Record(user_id="another-user", content="别人的日记", record_date="2026-08-01"))
    db_session.add(Record(user_id=user.id, content="另一个月", record_date="2026-07-01"))
    db_session.commit()
    page = auth_client.get("/api/records?limit=20").json()
    assert records[0].id not in [r["id"] for r in page]
    calendar = auth_client.get("/api/records/calendar?month=2026-08").json()
    assert calendar["2026-08-01"] == 1
    assert sum(calendar.values()) == 24
    assert "2026-08-02" not in calendar
    day = auth_client.get("/api/records?record_date=2026-08-01").json()
    assert [r["id"] for r in day] == [records[0].id]
    assert auth_client.get("/api/records/calendar?month=2026-13").status_code == 422


def test_health_reports_db_failure(client, monkeypatch):
    engine = Mock()
    engine.connect.side_effect = RuntimeError("unavailable")
    monkeypatch.setattr("main.engine", engine)
    response = client.get("/api/health")
    assert response.status_code == 503
    assert response.json()["database"] == "error"


def test_users_cannot_disable_global_protection(auth_client):
    response = auth_client.post("/api/ai/hooks/toggle", json={"name": "rate_limit", "enabled": False})
    assert response.status_code == 403
    hooks = auth_client.get("/api/ai/hooks").json()["hooks"]
    assert next(h for h in hooks if h["name"] == "rate_limit")["enabled"] is True


def test_retry_does_not_mutate_input_and_timeout_cancels(monkeypatch):
    original = [{"role": "user", "content": "synthetic input"}]
    calls = []

    async def fails(messages, **kwargs):
        calls.append(list(messages))
        return None

    monkeypatch.setattr("ai.client.call_ai", fails)
    result, retries = asyncio.run(call_ai_with_retry(original))
    assert result is None and retries == 2
    assert len(original) == 1 and len(calls) == 3
    cancelled = []

    async def slow(*args, **kwargs):
        try:
            await asyncio.sleep(60)
        finally:
            cancelled.append(True)

    monkeypatch.setattr("ai.client.call_ai", slow)
    monkeypatch.setattr("ai.client.AI_CALL_TIMEOUT_SECONDS", 0.01)
    assert asyncio.run(call_ai_with_retry(original)) == (None, 0)
    assert cancelled == [True]


def test_memory_preserves_structured_profile_and_redacts(auth_client, db_session, monkeypatch):
    user = db_session.query(User).one()
    user.preferences = {"anonymize": True, "sensitive_words": ["秘密姓名"]}
    user.memory = '{"trait_description":"原画像","mental_model":{"core_themes":["阅读"]}}'
    db_session.commit()
    captured = []

    async def fake_ai(messages, **kwargs):
        captured.extend(messages)
        return "新的简短画像", 0

    monkeypatch.setattr("ai.memory.call_ai_with_retry", fake_ai)
    response = auth_client.post("/api/memory/compress", json={"conversation_history": "秘密姓名今天阅读了一本书"})
    assert response.status_code == 200, response.text
    assert "秘密姓名" not in json.dumps(captured, ensure_ascii=False)
    db_session.refresh(user)
    assert json.loads(user.memory)["mental_model"] == {"core_themes": ["阅读"]}


def test_sqlite_backup_captures_committed_wal_and_refuses_overwrite(tmp_path):
    source, destination = tmp_path / "live.db", tmp_path / "backup.db"
    with closing(sqlite3.connect(source)) as writer:
        writer.execute("PRAGMA journal_mode=WAL")
        writer.execute("CREATE TABLE records (content TEXT)")
        writer.execute("INSERT INTO records VALUES ('committed')")
        writer.commit()
        writer.execute("INSERT INTO records VALUES ('uncommitted')")
        backup_database(str(source), str(destination))
        with closing(sqlite3.connect(destination)) as snapshot:
            assert snapshot.execute("SELECT content FROM records").fetchall() == [("committed",)]
            assert snapshot.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        with pytest.raises(FileExistsError):
            backup_database(str(source), str(destination))
