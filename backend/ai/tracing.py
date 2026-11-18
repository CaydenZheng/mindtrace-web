"""Local, opt-in execution traces. Content capture requires explicit private mode.

Set MINDTRACE_TRACE_DIR to enable. MINDTRACE_TRACE_CONTENT=private includes
the allowlisted model input/output. Credentials and exception messages are omitted.
"""
import asyncio
import functools
import hashlib
import inspect
import json
import logging
import os
import threading
import time
import uuid
from contextlib import contextmanager, nullcontext
from contextvars import ContextVar
from datetime import datetime, timezone
from pathlib import Path

logger = logging.getLogger("mindtrace.trace")
_current = ContextVar("mindtrace_trace", default=None)
_parent = ContextVar("mindtrace_span", default=None)
_labels = ContextVar("mindtrace_eval_labels", default={})


class ProviderDispatchBlocked(RuntimeError):
    """Evaluation transport refused a request before contacting the provider."""


def timestamp():
    return datetime.now(timezone.utc).isoformat()


def digest(value):
    data = json.dumps(value, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def summarize_usage(spans):
    calls = [item for item in spans if item["name"] == "provider_call"
             and not item["attributes"].get("dispatch_blocked")]
    usages = [item["attributes"].get("usage") for item in calls]
    known = [usage for usage in usages if isinstance(usage, dict) and isinstance(usage.get("total_tokens"), int)]
    total = sum(usage["total_tokens"] for usage in known)
    return {
        "provider_attempts": len(calls), "usage_known_attempts": len(known),
        "usage_unknown_attempts": len(calls) - len(known),
        "known_total_tokens": total, "total_tokens": total if len(known) == len(calls) else None,
    }


@contextmanager
def capture_usage(name):
    """Capture one operation's metadata while preserving an enclosing trace."""
    existing = _current.get()
    context = nullcontext(existing) if existing else trace_scope(name, in_memory=True)
    with context as trace:
        offset = len(trace.document["spans"])
        started = time.monotonic()
        metrics = {"trace_id": trace.document["trace_id"], "scope": name}
        try:
            yield metrics
        finally:
            metrics["elapsed_ms"] = round((time.monotonic() - started) * 1000, 3)
            metrics["usage_summary"] = summarize_usage(trace.document["spans"][offset:])


def artifact(value):
    """Record content only under the local operator's explicit capture setting."""
    trace = _current.get()
    if trace is None:
        return {}
    result = {"sha256": digest(value), "characters": len(str(value))}
    if trace and trace.document["capture_mode"] == "private":
        result["value"] = value
    return result


@contextmanager
def evaluation_labels(**labels):
    token = _labels.set(dict(labels))
    try:
        yield
    finally:
        _labels.reset(token)


class Trace:
    def __init__(self, name, directory, capture_mode="metadata"):
        self.directory = Path(directory) if directory else None
        self.lock = threading.RLock()
        previous = _current.get()
        self.document = {
            "schema_version": "1.0", "trace_id": uuid.uuid4().hex,
            "trigger_trace_id": previous.document["trace_id"] if previous else None,
            "name": name, "labels": dict(_labels.get()),
            "capture_mode": capture_mode, "started_at": timestamp(),
            "status": "running", "spans": [], "persistence_errors": 0,
        }

    def persist(self):
        """Diagnostics must not change the business result if storage fails."""
        if self.directory is None:
            return
        with self.lock:
            path = self.directory / (self.document["trace_id"] + ".json")
            temporary = path.with_suffix(".tmp")
            try:
                self.directory.mkdir(parents=True, exist_ok=True)
                temporary.write_text(json.dumps(self.document, ensure_ascii=False, indent=2), encoding="utf-8")
                temporary.replace(path)
            except (OSError, TypeError, ValueError):
                self.document["persistence_errors"] += 1
                logger.warning("Trace persistence failed; trace_id=%s", self.document["trace_id"])


@contextmanager
def trace_scope(name, directory=None, capture_mode=None, *, in_memory=False):
    directory = directory or os.getenv("MINDTRACE_TRACE_DIR")
    if not directory and not in_memory:
        yield None
        return
    mode = capture_mode or os.getenv("MINDTRACE_TRACE_CONTENT", "metadata")
    trace = Trace(name, directory, "private" if mode == "private" else "metadata")
    token = _current.set(trace)
    parent_token = _parent.set(None)
    started = time.monotonic()
    trace.persist()
    try:
        yield trace
        trace.document["status"] = "completed"
    except BaseException as error:
        trace.document["status"] = "cancelled" if isinstance(error, asyncio.CancelledError) else "failed"
        trace.document["error_type"] = type(error).__name__
        raise
    finally:
        trace.document["finished_at"] = timestamp()
        trace.document["elapsed_ms"] = round((time.monotonic() - started) * 1000, 3)
        trace.document["usage_summary"] = summarize_usage(trace.document["spans"])
        trace.persist()
        _parent.reset(parent_token)
        _current.reset(token)


@contextmanager
def span(name, **attributes):
    trace = _current.get()
    row = {"span_id": uuid.uuid4().hex, "parent_span_id": _parent.get(),
           "name": name, "started_at": timestamp(), "status": "running", "attributes": attributes}
    if trace is None:
        yield row
        return
    with trace.lock:
        trace.document["spans"].append(row)
    token = _parent.set(row["span_id"])
    started = time.monotonic()
    trace.persist()
    try:
        yield row
        row["status"] = "completed"
    except BaseException as error:
        row["status"] = "cancelled" if isinstance(error, asyncio.CancelledError) else "failed"
        row["error_type"] = type(error).__name__
        if hasattr(error, "status_code"):
            row["http_status"] = error.status_code
        raise
    finally:
        row["finished_at"] = timestamp()
        row["elapsed_ms"] = round((time.monotonic() - started) * 1000, 3)
        trace.persist()
        _parent.reset(token)


def record(name, **attributes):
    if _current.get() is not None:
        with span(name, **attributes):
            pass


def traced(name):
    def decorate(function):
        if inspect.iscoroutinefunction(function):
            @functools.wraps(function)
            async def asynchronous(*args, **kwargs):
                with span(name):
                    return await function(*args, **kwargs)
            return asynchronous

        @functools.wraps(function)
        def synchronous(*args, **kwargs):
            with span(name):
                return function(*args, **kwargs)
        return synchronous
    return decorate


class TraceMiddleware:
    """Pure ASGI middleware also observes rejected requests and response completion."""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "")
        enabled = scope["type"] == "http" and scope.get("method") in {"POST", "PUT", "DELETE"}
        enabled = enabled and path.startswith(("/api/ai/", "/api/echo/", "/api/profile", "/api/records", "/api/memory/", "/api/think-guidance/"))
        if not enabled or not os.getenv("MINDTRACE_TRACE_DIR"):
            await self.app(scope, receive, send)
            return
        # Route pattern avoids copying arbitrary user-supplied URL text into logs.
        name = "/".join(path.split("/")[:3])
        with trace_scope(name) as trace:
            started = time.monotonic()

            async def observed_send(message):
                if message["type"] == "http.response.start":
                    trace.document["http_status"] = message["status"]
                    trace.document["business_status"] = "success" if message["status"] < 400 else "http_error"
                    message = dict(message)
                    message["headers"] = list(message.get("headers", [])) + [(b"x-trace-id", trace.document["trace_id"].encode())]
                await send(message)
                if message["type"] == "http.response.body" and not message.get("more_body", False):
                    trace.document["response_elapsed_ms"] = round((time.monotonic() - started) * 1000, 3)

            await self.app(scope, receive, observed_send)
