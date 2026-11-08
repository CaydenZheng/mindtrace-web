"""
test_anonymize.py — 发送前脱敏（用户自填敏感词）单测

覆盖：命中替换 / 未命中 / 空列表 / 正则特殊字符 / 大小写 / 长词优先 / 规范化
"""
import pytest

from ai.anonymize import anonymize_text, normalize_words, PLACEHOLDER


class TestAnonymizeText:
    def test_no_words_returns_original(self):
        assert anonymize_text("我的电话号码是 13800000000", []) == "我的电话号码是 13800000000"
        assert anonymize_text("我的电话号码是 13800000000", None) == "我的电话号码是 13800000000"

    def test_hit_replaced_with_placeholder(self):
        text = "我的电话号码是 13800000000，记得联系我。"
        result = anonymize_text(text, ["电话号码"])
        assert "电话号码" not in result
        assert f"我的{PLACEHOLDER}是 13800000000" in result
        assert result == f"我的{PLACEHOLDER}是 13800000000，记得联系我。"

    def test_no_hit_unchanged(self):
        text = "今天天气很好。"
        assert anonymize_text(text, ["电话号码"]) == text

    def test_empty_text(self):
        assert anonymize_text("", ["词"]) == ""
        assert anonymize_text(None, ["词"]) is None

    def test_regex_special_chars_are_literal(self):
        # 用户填的正则特殊字符按字面匹配，不做正则注入
        text = "价格 a+b* 套餐，a+b* 很值"
        result = anonymize_text(text, ["a+b*"])
        assert "a+b*" not in result
        assert f"价格 {PLACEHOLDER} 套餐" in result

    def test_case_insensitive(self):
        text = "My name is Alice, ALICE likes hiking."
        result = anonymize_text(text, ["alice"])
        assert "Alice" not in result and "ALICE" not in result
        assert result.count(PLACEHOLDER) == 2

    def test_longer_word_wins(self):
        # 长词优先：先替换「手机号」，避免被「手机」拆成残词
        text = "我的手机号是 138，手机不错。"
        result = anonymize_text(text, ["手机", "手机号"])
        assert result == f"我的{PLACEHOLDER}是 138，{PLACEHOLDER}不错。"

    def test_multiple_words(self):
        text = "电话 138，微信 wx123，邮箱 a@b.com"
        result = anonymize_text(text, ["电话", "微信", "邮箱"])
        assert result.count(PLACEHOLDER) == 3


class TestNormalizeWords:
    def test_trim_dedup_and_drop_empty(self):
        assert normalize_words([" 电话 ", "", "电话", "   ", "微信"]) == ["电话", "微信"]

    def test_non_string_ignored(self):
        assert normalize_words(["电话", 123, None, ["嵌套"]]) == ["电话"]

    def test_overlong_word_dropped(self):
        assert normalize_words(["短词", "长" * 51]) == ["短词"]

    def test_cap_at_max_words(self):
        words = [f"词{i}" for i in range(150)]
        assert len(normalize_words(words)) == 100

    def test_none(self):
        assert normalize_words(None) == []


# 与 test_bugs.py 同款的高分 v3 输出
V3_GOOD_JSON = (
    '{"main_question": {"text": "加班到深夜让你疲惫，但那份平静是从哪里来的？", "style": "explore"}, '
    '"extended_questions": [], "focus_topic": "加班与平静", "reasoning": "smoke"}'
)

SENSITIVE_RECORD = "今天加班到深夜，给家里打了电话 13800000000 报平安。内心很平静。"


def _enable_anonymize(auth_client):
    """开启脱敏并设置敏感词，返回响应"""
    return auth_client.put(
        "/api/auth/preferences",
        json={"expected": {"anonymize": None, "sensitive_words": None}, "anonymize": True, "sensitive_words": ["电话", " 13800000000 "]},
    )


class TestAnonymizePipeline:
    """端到端：出站内容脱敏，原文不落库修改"""

    def test_generate_questions_anonymizes_outbound(self, auth_client, create_record, monkeypatch, db_session):
        _enable_anonymize(auth_client)
        record_id, _ = create_record(SENSITIVE_RECORD)

        captured = {}

        async def fake_ai(messages, **kwargs):
            captured["text"] = "\n".join(m.get("content", "") for m in messages)
            return V3_GOOD_JSON, 0

        monkeypatch.setattr("routers.ai.call_ai_with_retry", fake_ai)

        resp = auth_client.post("/api/ai/generate-questions", json={"record_id": record_id})
        assert resp.status_code == 200, resp.text

        outbound = captured["text"]
        assert "13800000000" not in outbound and "电话" not in outbound
        assert "【已脱敏】" in outbound

        # 原文未被修改（脱敏仅作用于出站）
        from models.record import Record
        stored = db_session.query(Record).filter(Record.id == record_id).first()
        assert stored.content == SENSITIVE_RECORD

    def test_disabled_keeps_original(self, auth_client, create_record, monkeypatch):
        # 不开启脱敏 → 出站内容保持原文
        record_id, _ = create_record(SENSITIVE_RECORD)
        captured = {}

        async def fake_ai(messages, **kwargs):
            captured["text"] = "\n".join(m.get("content", "") for m in messages)
            return V3_GOOD_JSON, 0

        monkeypatch.setattr("routers.ai.call_ai_with_retry", fake_ai)

        resp = auth_client.post("/api/ai/generate-questions", json={"record_id": record_id})
        assert resp.status_code == 200, resp.text
        assert "13800000000" in captured["text"]

    def test_echo_anonymizes_keyword_extraction_and_generation(self, auth_client, create_record, monkeypatch):
        _enable_anonymize(auth_client)
        create_record("过去某次深夜加班后的记录，同样很疲惫。", record_date="2024-03-15")
        record_id, _ = create_record(SENSITIVE_RECORD)

        calls = []

        async def fake_ai(messages, **kwargs):
            calls.append("\n".join(m.get("content", "") for m in messages))
            if len(calls) == 1:
                return '{"keywords": ["加班", "深夜"]}', 0
            return (
                '{"connection": "你今天写加班后的平静，和过去深夜的疲惫遥相呼应。", '
                '"history_snippets": null, "thinker_echo": null, "selected_indices": [1]}',
                0,
            )

        monkeypatch.setattr("routers.echo.call_ai_with_retry", fake_ai)

        resp = auth_client.post(f"/api/echo/generate/{record_id}")
        assert resp.status_code == 200, resp.text
        assert len(calls) == 2
        for text in calls:
            assert "13800000000" not in text and "电话" not in text
            assert "【已脱敏】" in text

    def test_profile_refresh_anonymizes_records(self, auth_client, create_record, monkeypatch):
        _enable_anonymize(auth_client)
        create_record(SENSITIVE_RECORD, record_date="2026-07-01")
        create_record("今天和朋友聊了很久，决定换个工作方向。", record_date="2026-07-20")
        create_record("新的开始，加油。", record_date="2026-08-01")

        captured = {}

        async def fake_ai(messages, **kwargs):
            captured["text"] = "\n".join(m.get("content", "") for m in messages)
            return '{"trait_description": "善于反思", "mental_model": {"core_themes": ["加班"]}}', 0

        monkeypatch.setattr("routers.profile.call_ai_with_retry", fake_ai)

        resp = auth_client.post("/api/profile/refresh")
        assert resp.status_code == 200, resp.text
        assert "13800000000" not in captured["text"] and "电话" not in captured["text"]
        assert "【已脱敏】" in captured["text"]

    def test_preferences_normalize_and_persist(self, auth_client):
        resp = _enable_anonymize(auth_client)
        assert resp.status_code == 200
        prefs = resp.json()["preferences"]
        # trim/去空串已处理：" 13800000000 " → "13800000000"
        assert prefs["sensitive_words"] == ["电话", "13800000000"]
        assert prefs["anonymize"] is True

        # 再次读取仍存在
        me = auth_client.get("/api/auth/me")
        assert me.json()["preferences"]["sensitive_words"] == ["电话", "13800000000"]
