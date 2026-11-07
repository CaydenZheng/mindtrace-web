"""Review regressions."""
import asyncio
import pytest
from fastapi import HTTPException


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
