"""
test_bugs.py — 两个已知 bug 的回归测试（TDD：先写失败测试再修复）

bug ① generate-questions 的 recent_questions 去重检查传空数组
       → 连续生成完全相同/高度相似的问题时，去重惩罚从未生效
bug ② 回响 history_snippets 字段 AI 已生成但模型未存储、被丢弃
"""
import pytest

from models.echo import Echo

# 与 test_health.py 同款的高分 v3 输出（引用关键词「加班」，开放式，12-60 字）
V3_GOOD_JSON = (
    '{"main_question": {"text": "加班到深夜让你疲惫，但那份平静是从哪里来的？", "style": "explore"}, '
    '"extended_questions": [], "focus_topic": "加班与平静", "reasoning": "regression"}'
)


class TestBug1RecentQuestionsDedup:
    """回归：连续生成相似问题应触发去重惩罚（harness_score 下降）"""

    def test_consecutive_generation_penalizes_duplicate(self, auth_client, create_record, monkeypatch):
        # AI 始终返回同一个问题（模拟连续生成相同问题）
        async def fake_ai(messages, **kwargs):
            return V3_GOOD_JSON, 0
        monkeypatch.setattr("routers.ai.call_ai_with_retry", fake_ai)

        record_id, _ = create_record("加班到深夜，回家路上很安静，但内心有一种平静。")

        # 第一次生成：无历史问题 → 无去重惩罚
        first = auth_client.post("/api/ai/generate-questions", json={"record_id": record_id})
        assert first.status_code == 200
        assert first.json()["harness_score"] == pytest.approx(1.0)

        # 第二次生成：应与最近问题重复 → is_duplicate=False → 0.15 分惩罚
        second = auth_client.post("/api/ai/generate-questions", json={"record_id": record_id})
        assert second.status_code == 200
        # bug ① 修复前：recent_questions 传空数组 → 永远 1.0（本行失败）
        assert second.json()["harness_score"] == pytest.approx(0.85)


class TestBug2HistorySnippetsPersisted:
    """回归：历史原文应落库并返回，模型生成的片段和日期不能冒充原文"""

    def test_echo_generate_stores_history_snippets(self, auth_client, create_record, monkeypatch, db_session):
        # 第二条记录：与当前记录主题相关，保证匹配候选非空
        history_id, _ = create_record("过去某次深夜加班后的记录，同样很疲惫。", record_date="2024-03-15")
        record_id, _ = create_record("加班到深夜，回家路上很安静，但内心有一种平静。")

        call_count = {"n": 0}

        async def fake_ai(messages, **kwargs):
            call_count["n"] += 1
            if call_count["n"] == 1:
                # 第一次调用：关键词提取
                return '{"keywords": ["加班", "深夜"]}', 0
            # 第二次调用：回响生成（含 history_snippets）
            return (
                '{"connection": "你今天写加班后的平静，和过去深夜的疲惫遥相呼应。", '
                '"history_snippets": [{"date": "2024年3月", "excerpt": "深夜加班后的疲惫"}], '
                '"thinker_echo": null, "selected_indices": [1]}',
                0,
            )

        monkeypatch.setattr("routers.echo.call_ai_with_retry", fake_ai)

        resp = auth_client.post(f"/api/echo/generate/{record_id}")
        # bug ② 修复前：响应无 history_snippets 字段（本行失败）
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body.get("history_snippets") == [
            {"record_id": history_id, "title": "", "date": "2024-03-15",
             "excerpt": "过去某次深夜加班后的记录，同样很疲惫。", "verified": True}
        ]

        # 落库核对（与 TestClient 共享同一内存库会话）
        echo = db_session.query(Echo).first()
        assert echo is not None
        assert echo.history_snippets == [
            {"record_id": history_id, "title": "", "date": "2024-03-15",
             "excerpt": "过去某次深夜加班后的记录，同样很疲惫。", "verified": True}
        ]
