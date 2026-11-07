"""Sentry gets diagnostic metadata only, never arbitrary application payloads."""
import re
import builtins
from pathlib import Path

_ERROR_TYPES = {name for name, value in vars(builtins).items()
                if isinstance(value, type) and issubclass(value, BaseException)} | {"HTTPException", "OperationalError", "IntegrityError"}
_CODE_FILES = {path.name for path in Path(__file__).parent.rglob("*.py")
               if not any(part in (".venv", "venv", "__pycache__") for part in path.parts)}


def sanitize_event(event, hint):
    clean = {"platform": "python", "level": "error", "message": "Application error"}
    event_id = event.get("event_id", "")
    if isinstance(event_id, str) and re.fullmatch(r"[a-f0-9]{32}", event_id):
        clean["event_id"] = event_id
    values = []
    for error in event.get("exception", {}).get("values", []):
        name = error.get("type", "Error")
        frames = []
        for frame in error.get("stacktrace", {}).get("frames", []):
            # Source text, variables, absolute paths and exception messages are omitted.
            line = frame.get("lineno")
            filename = str(frame.get("filename", "")).replace("\\", "/").split("/")[-1]
            if filename in _CODE_FILES:
                frames.append({"filename": filename, "lineno": line if isinstance(line, int) else 0})
        values.append({"type": name if isinstance(name, str) and name in _ERROR_TYPES else "Error",
                       "value": "[redacted]", "stacktrace": {"frames": frames}})
    if values:
        clean["exception"] = {"values": values}
    # Route names have a fixed allowlist; IDs, URLs, query strings and headers do not leave.
    transaction = event.get("transaction", "")
    if isinstance(transaction, str) and re.fullmatch(
        r"/api/(?:health|auth/(?:login|register|me|profile|preferences|export|account)|"
        r"records(?:/\{record_id\})?|ai/(?:generate-questions|analyze-answer)|"
        r"profile(?:/refresh)?|memory/(?:compress|profile)|echo/generate/\{record_id\})", transaction
    ):
        clean["transaction"] = transaction
    return clean


def init_monitoring(dsn, **options):
    import sentry_sdk
    return sentry_sdk.init(
        dsn=dsn, send_default_pii=False, max_request_body_size="never",
        include_local_variables=False, traces_sample_rate=0,
        before_send=sanitize_event, before_breadcrumb=lambda breadcrumb, hint: None,
        before_send_transaction=lambda event, hint: None,
        **options,
    )
