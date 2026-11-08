"""
test_ai_params.py — max_tokens 调配器测试

覆盖：resolve_max_tokens 默认/覆盖/钳制、/api/ai/params 端点、端到端生效与恢复默认
"""
import pytest

from ai.client import (
    TOKEN_LIMITS,
    TOKEN_MIN,
    TOKEN_MAX,
    resolve_max_tokens,
)

V3_GOOD_JSON = (
    '{"main_question": {"text": "加班到深夜让你疲惫，但那份平静是从哪里来的？", "style": "explore"}, '
    '"extended_questions": [], "focus_topic": "加班与平静", "reasoning": "params"}'
)


class TestResolveMaxTokens:
    def test_no_prefs_returns_default(self):
        for key, default in TOKEN_LIMITS.items():
            assert resolve_max_tokens(key, None) == default
            assert resolve_max_tokens(key, {}) == default

    def test_override_wins(self):
        prefs = {"max_tokens": {"generate_questions": 4096}}
        assert resolve_max_tokens("generate_questions", prefs) == 4096

    def test_clamp_too_large(self):
        prefs = {"max_tokens": {"echo": 99999}}
        assert resolve_max_tokens("echo", prefs) == TOKEN_MAX

    def test_clamp_too_small(self):
        prefs = {"max_tokens": {"summarize": 1}}
        assert resolve_max_tokens("summarize", prefs) == TOKEN_MIN

    def test_invalid_override_falls_back_to_default(self):
        prefs = {"max_tokens": {"profile": "abc"}}
        assert resolve_max_tokens("profile", prefs) == TOKEN_LIMITS["profile"]

    def test_other_function_unaffected(self):
        prefs = {"max_tokens": {"generate_questions": 4096}}
        assert resolve_max_tokens("follow_up", prefs) == TOKEN_LIMITS["follow_up"]


class TestParamsEndpoint:
    def test_defaults_and_empty_overrides(self, auth_client):
        resp = auth_client.get("/api/ai/params")
        assert resp.status_code == 200
        body = resp.json()
        assert body["defaults"] == TOKEN_LIMITS
        assert body["overrides"] == {}

    def test_overrides_reflect_preferences(self, auth_client):
        auth_client.put(
            "/api/auth/preferences",
            json={"expected": {"max_tokens": None}, "max_tokens": {"generate_questions": 4096, "bad_key": 123, "echo": "x"}},
        )
        body = auth_client.get("/api/ai/params").json()
        # 非法 key 与非法值不入覆盖
        assert body["overrides"] == {"generate_questions": 4096}


class TestPipelineUsesOverride:
    def test_generate_questions_uses_override(self, auth_client, create_record, monkeypatch):
        auth_client.put(
            "/api/auth/preferences",
            json={"expected": {"max_tokens": None}, "max_tokens": {"generate_questions": 4096}},
        )
        record_id, _ = create_record("加班到深夜，回家路上很安静，但内心有一种平静。")

        captured = {}

        async def fake_ai(messages, **kwargs):
            captured["max_tokens"] = kwargs.get("max_tokens")
            return V3_GOOD_JSON, 0

        monkeypatch.setattr("routers.ai.call_ai_with_retry", fake_ai)

        resp = auth_client.post("/api/ai/generate-questions", json={"record_id": record_id})
        assert resp.status_code == 200, resp.text
        assert captured["max_tokens"] == 4096

    def test_reset_to_default(self, auth_client, create_record, monkeypatch):
        # 恢复默认：覆盖置空 → 回到默认定档
        auth_client.put("/api/auth/preferences", json={"expected": {"max_tokens": None}, "max_tokens": {}})
        record_id, _ = create_record("加班到深夜，回家路上很安静，但内心有一种平静。")

        captured = {}

        async def fake_ai(messages, **kwargs):
            captured["max_tokens"] = kwargs.get("max_tokens")
            return V3_GOOD_JSON, 0

        monkeypatch.setattr("routers.ai.call_ai_with_retry", fake_ai)

        resp = auth_client.post("/api/ai/generate-questions", json={"record_id": record_id})
        assert resp.status_code == 200, resp.text
        assert captured["max_tokens"] == TOKEN_LIMITS["generate_questions"]
