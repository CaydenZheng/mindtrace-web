"""
test_sentry.py — Sentry 后端集成测试（P1-9）

覆盖：AI 调用最终失败时上报 Sentry（未配置 DSN 时为 no-op，不影响主流程）。
"""
import asyncio

import pytest


class TestSentryIntegration:
    def test_ai_failure_reports_to_sentry(self, monkeypatch):
        """AI 调用最终失败 → capture_message 上报（含重试次数信息）"""
        import ai.client as ai_client

        monkeypatch.setattr(ai_client, "AI_API_KEY", "test-key")

        async def boom(url, payload):
            raise RuntimeError("connection refused")

        monkeypatch.setattr(ai_client, "_post_chat", boom)

        captured = {}
        monkeypatch.setattr(
            ai_client.sentry_sdk,
            "capture_message",
            lambda msg, **kw: captured.setdefault("msg", msg),
        )

        raw, attempts = asyncio.run(ai_client.call_ai_with_retry(
            [{"role": "user", "content": "hi"}]
        ))

        assert raw is None
        assert attempts == ai_client.MAX_RETRIES
        assert "最终失败" in captured.get("msg", "")
        assert "3 次尝试" in captured["msg"]

    def test_ai_failure_without_sentry_dsn_no_error(self, monkeypatch):
        """未配置 DSN（sentry 未初始化）时，上报调用不应抛错"""
        import ai.client as ai_client

        monkeypatch.setattr(ai_client, "AI_API_KEY", "test-key")

        async def boom(url, payload):
            raise RuntimeError("boom")

        monkeypatch.setattr(ai_client, "_post_chat", boom)

        # 不 mock capture_message：真实验证未初始化时调用是安全的（sentry-sdk 保证 no-op）
        raw, attempts = asyncio.run(ai_client.call_ai_with_retry(
            [{"role": "user", "content": "hi"}]
        ))
        assert raw is None
        assert attempts == ai_client.MAX_RETRIES
