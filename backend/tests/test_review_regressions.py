"""Review regressions."""
import asyncio
import json
import pytest
from fastapi import HTTPException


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
