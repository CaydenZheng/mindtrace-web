"""
ai/hooks.py — Hook 管线系统
可插拔的 PreHook / PostHook / ErrorHook 架构
"""
import time
import json
from typing import Any, Callable, List, Optional, Dict
from abc import ABC, abstractmethod
from datetime import datetime, timezone


# ============================================================
# Hook 协议
# ============================================================

class HookContext:
    """Hook 执行上下文，贯穿整个调用链"""
    def __init__(self, user_id: str = "", request_type: str = ""):
        self.user_id = user_id
        self.request_type = request_type  # "generate" | "analyze"
        self.start_time = time.time()
        self.messages: list = []
        self.result: Any = None
        self.error: Optional[Exception] = None
        self.metadata: Dict[str, Any] = {}
        self.abort_reason: str = ""
        self.should_abort: bool = False


class PreHook(ABC):
    """前置 Hook — 在 AI 调用前执行"""
    name: str = "pre_hook"
    enabled: bool = True

    @abstractmethod
    async def execute(self, ctx: HookContext) -> HookContext:
        ...


class PostHook(ABC):
    """后置 Hook — 在 AI 返回后执行"""
    name: str = "post_hook"
    enabled: bool = True

    @abstractmethod
    async def execute(self, ctx: HookContext) -> HookContext:
        ...


class ErrorHook(ABC):
    """错误 Hook — 在异常发生时执行"""
    name: str = "error_hook"
    enabled: bool = True

    @abstractmethod
    async def execute(self, ctx: HookContext) -> HookContext:
        ...


# ============================================================
# 内置 PreHook：频率限制
# ============================================================

class RateLimitHook(PreHook):
    """同用户 30s 内超 3 次请求返回 429（P1-7：按请求类型分桶，互不挤占）"""
    name = "rate_limit"
    enabled = True

    def __init__(self, window_seconds: int = 30, max_requests: int = 3):
        self._window = window_seconds
        self._max = max_requests
        self._store: Dict[str, List[float]] = {}

    async def execute(self, ctx: HookContext) -> HookContext:
        now = time.time()
        # 桶键 = (user_id, request_type)，各类型独立配额
        bucket = f"{ctx.user_id}:{ctx.request_type or 'default'}"
        if bucket not in self._store:
            self._store[bucket] = []

        # 清理过期记录
        self._store[bucket] = [t for t in self._store[bucket] if now - t < self._window]

        if len(self._store[bucket]) >= self._max:
            ctx.should_abort = True
            oldest = self._store[bucket][0] if self._store[bucket] else now
            elapsed = int(now - oldest)  # 已等待整秒
            retry_after = max(1, self._window - elapsed)
            ctx.abort_reason = f"频率限制：请 {retry_after} 秒后再试（{self._window}秒内最多{self._max}次）"
            ctx.metadata["rate_limited"] = True
            ctx.metadata["retry_after"] = retry_after
            return ctx

        self._store[bucket].append(now)
        return ctx


# ============================================================
# 内置 PreHook：内容长度检查
# ============================================================

class ContentLengthHook(PreHook):
    """日记 < 5 字直接拦截"""
    name = "content_length"
    enabled = True

    async def execute(self, ctx: HookContext) -> HookContext:
        records = ctx.metadata.get("records", [])
        total_chars = sum(len(r.get("content", "")) for r in records)
        if total_chars < 5:
            ctx.should_abort = True
            ctx.abort_reason = "日记内容过短（少于5字），无法生成有意义的反思"
        return ctx


# ============================================================
# 内置 PostHook：格式校验
# ============================================================

class FormatValidatorHook(PostHook):
    """验证 AI 返回的 JSON 格式"""
    name = "format_validator"
    enabled = True

    async def execute(self, ctx: HookContext) -> HookContext:
        if ctx.result is None:
            ctx.metadata["format_valid"] = False
            return ctx

        from ai.harness import extract_json
        parsed = extract_json(str(ctx.result))
        ctx.metadata["format_valid"] = parsed is not None
        ctx.metadata["parsed_output"] = parsed
        return ctx


# ============================================================
# 内置 PostHook：安全过滤
# ============================================================

class SafetyFilterHook(PostHook):
    """对 AI 返回内容进行安全审批"""
    name = "safety_filter"
    enabled = True

    async def execute(self, ctx: HookContext) -> HookContext:
        if ctx.result is None:
            ctx.metadata["safe"] = False
            return ctx

        from ai.safety import check_safety
        safety = check_safety(str(ctx.result))
        ctx.metadata["safe"] = safety.safe
        if not safety.safe:
            ctx.metadata["safety_matched"] = safety.matched_word
        return ctx


# ============================================================
# 内置 PostHook：审计日志
# ============================================================

class AuditLoggerHook(PostHook):
    """记录每次 AI 调用日志"""
    name = "audit_logger"
    enabled = True

    async def execute(self, ctx: HookContext) -> HookContext:
        latency_ms = int((time.time() - ctx.start_time) * 1000)
        log_entry = {
            "user_id": ctx.user_id,
            "type": ctx.request_type,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "latency_ms": latency_ms,
            "success": ctx.error is None,
            "aborted": ctx.should_abort,
            "abort_reason": ctx.abort_reason,
        }
        ctx.metadata["audit_log"] = log_entry
        return ctx


# ============================================================
# 内置 ErrorHook：重试 + 降级 + 故障快照
# ============================================================

class RetryFallbackHook(ErrorHook):
    """失败后自动重试 2 次，仍失败则保存故障快照"""
    name = "retry_fallback"
    enabled = True

    def __init__(self, max_retries: int = 2):
        self._max_retries = max_retries
        self._fault_store: List[dict] = []  # 内存暂存，后续可持久化

    async def execute(self, ctx: HookContext) -> HookContext:
        retry_count = ctx.metadata.get("retry_count", 0)

        if retry_count < self._max_retries:
            ctx.metadata["retry_count"] = retry_count + 1
            ctx.metadata["will_retry"] = True
            return ctx

        # 超过重试次数，保存故障快照
        snapshot = {
            "user_id": ctx.user_id,
            "request_type": ctx.request_type,
            "error": str(ctx.error) if ctx.error else "unknown",
            "messages_preview": str(ctx.messages)[:200],
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "retry_count": retry_count,
        }
        self._fault_store.append(snapshot)
        ctx.metadata["fault_snapshot"] = snapshot
        ctx.metadata["will_retry"] = False
        return ctx

    def get_recent_faults(self, limit: int = 20) -> List[dict]:
        return self._fault_store[-limit:]


# ============================================================
# Hook 管线
# ============================================================

class HookPipeline:
    """管理所有 Hook 的执行顺序"""

    def __init__(self):
        self.pre_hooks: List[PreHook] = []
        self.post_hooks: List[PostHook] = []
        self.error_hooks: List[ErrorHook] = []

    def register_pre(self, hook: PreHook):
        self.pre_hooks.append(hook)

    def register_post(self, hook: PostHook):
        self.post_hooks.append(hook)

    def register_error(self, hook: ErrorHook):
        self.error_hooks.append(hook)

    def remove_hook(self, name: str):
        """按名称移除 Hook"""
        self.pre_hooks = [h for h in self.pre_hooks if h.name != name]
        self.post_hooks = [h for h in self.post_hooks if h.name != name]
        self.error_hooks = [h for h in self.error_hooks if h.name != name]

    def toggle_hook(self, name: str, enabled: bool):
        """按名称开关 Hook"""
        for h in self.pre_hooks:
            if h.name == name:
                h.enabled = enabled
        for h in self.post_hooks:
            if h.name == name:
                h.enabled = enabled
        for h in self.error_hooks:
            if h.name == name:
                h.enabled = enabled

    async def run_pre(self, ctx: HookContext) -> HookContext:
        for hook in self.pre_hooks:
            if hook.enabled:
                ctx = await hook.execute(ctx)
                if ctx.should_abort:
                    break
        return ctx

    async def run_post(self, ctx: HookContext) -> HookContext:
        for hook in self.post_hooks:
            if hook.enabled:
                ctx = await hook.execute(ctx)
        return ctx

    async def run_error(self, ctx: HookContext) -> HookContext:
        for hook in self.error_hooks:
            if hook.enabled:
                ctx = await hook.execute(ctx)
        return ctx


# ============================================================
# 默认管线工厂
# ============================================================

def create_default_pipeline() -> HookPipeline:
    """创建带有所有内置 Hook 的管线"""
    pipeline = HookPipeline()

    # Pre hooks
    pipeline.register_pre(RateLimitHook(window_seconds=30, max_requests=3))
    pipeline.register_pre(ContentLengthHook())

    # Post hooks
    pipeline.register_post(FormatValidatorHook())
    pipeline.register_post(SafetyFilterHook())
    pipeline.register_post(AuditLoggerHook())

    # Error hooks
    pipeline.register_error(RetryFallbackHook(max_retries=2))

    return pipeline
