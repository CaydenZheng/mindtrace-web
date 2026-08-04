"""
test_hooks.py — ai/hooks.py 单测
覆盖：RateLimitHook 按 user+request_type 分桶、ContentLengthHook 超限拦截
"""
import time

from ai.hooks import RateLimitHook, ContentLengthHook, HookContext


# ============================================================
# RateLimitHook：按 (user_id, request_type) 分桶
# ============================================================

class TestRateLimitHook:
    def _make_ctx(self, user_id: str = "u1", request_type: str = "generate") -> HookContext:
        return HookContext(user_id=user_id, request_type=request_type)

    async def _run(self, hook: RateLimitHook, ctx: HookContext) -> HookContext:
        return await hook.execute(ctx)

    def test_fourth_request_within_window_aborts(self):
        hook = RateLimitHook(window_seconds=30, max_requests=3)
        ctx = self._make_ctx()

        for _ in range(3):
            result = self._run_sync(hook, ctx)
            assert result.should_abort is False

        blocked = self._run_sync(hook, ctx)
        assert blocked.should_abort is True
        assert "频率限制" in blocked.abort_reason
        assert blocked.metadata["rate_limited"] is True
        assert 1 <= blocked.metadata["retry_after"] <= 30

    def test_bucket_isolated_by_user(self):
        hook = RateLimitHook(window_seconds=30, max_requests=3)
        for _ in range(3):
            self._run_sync(hook, self._make_ctx(user_id="u1"))

        # 另一用户不受影响
        other = self._run_sync(hook, self._make_ctx(user_id="u2"))
        assert other.should_abort is False

    def test_bucket_isolated_by_request_type(self):
        hook = RateLimitHook(window_seconds=30, max_requests=3)
        for _ in range(3):
            self._run_sync(hook, self._make_ctx(user_id="u1", request_type="generate"))

        # 同用户不同请求类型（analyze/echo）互不挤占
        analyze = self._run_sync(hook, self._make_ctx(user_id="u1", request_type="analyze"))
        assert analyze.should_abort is False

    def test_expired_window_allows_request(self):
        hook = RateLimitHook(window_seconds=30, max_requests=3)
        # 塞入 3 个已过期的时间戳
        old = time.time() - 60
        hook._store["u1:generate"] = [old, old, old]

        ctx = self._make_ctx()
        result = self._run_sync(hook, ctx)
        assert result.should_abort is False

    def _run_sync(self, hook: RateLimitHook, ctx: HookContext) -> HookContext:
        """同步执行 async hook（内部小工具，避免每用例重复 asyncio 样板）"""
        import asyncio
        return asyncio.run(hook.execute(ctx))


# ============================================================
# ContentLengthHook：内容过短直接拦截
# ============================================================

class TestContentLengthHook:
    def test_short_content_aborts(self):
        hook = ContentLengthHook()
        ctx = HookContext(user_id="u1", request_type="generate")
        ctx.metadata["records"] = [{"content": "太短"}]
        result = asyncio_run(hook.execute(ctx))
        assert result.should_abort is True
        assert "少于5字" in result.abort_reason

    def test_empty_records_aborts(self):
        hook = ContentLengthHook()
        ctx = HookContext(user_id="u1", request_type="generate")
        ctx.metadata["records"] = []
        result = asyncio_run(hook.execute(ctx))
        assert result.should_abort is True

    def test_normal_content_passes(self):
        hook = ContentLengthHook()
        ctx = HookContext(user_id="u1", request_type="generate")
        ctx.metadata["records"] = [{"content": "今天加班到深夜，回家路上很安静。"}]
        result = asyncio_run(hook.execute(ctx))
        assert result.should_abort is False


def asyncio_run(coro):
    import asyncio
    return asyncio.run(coro)
