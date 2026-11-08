"""Independently construct the old HS256 wire format; do not use the new encoder."""
import base64
import hashlib
import hmac
import json
import time

import pytest

from config import JWT_SECRET
from middleware.auth import decode_token


def token(payload, algorithm="HS256", key=JWT_SECRET):
    def encode(value):
        return base64.urlsafe_b64encode(json.dumps(value, separators=(",", ":")).encode()).rstrip(b"=")
    message = encode({"alg": algorithm, "typ": "JWT"}) + b"." + encode(payload)
    signature = hmac.new(key.encode(), message, hashlib.sha256).digest()
    return (message + b"." + base64.urlsafe_b64encode(signature).rstrip(b"=")).decode()


def test_old_hs256_token_remains_valid():
    claims = {"sub": "existing-user", "username": "existing", "exp": int(time.time()) + 600}
    assert decode_token(token(claims)) == claims


@pytest.mark.parametrize("invalid", ["expired", "wrong-key", "none", "wrong-algorithm", "bad-subject"])
def test_invalid_tokens_stay_rejected(invalid):
    claims = {"sub": "user", "exp": int(time.time()) + 600}
    if invalid == "expired":
        claims["exp"] = 1
    if invalid == "bad-subject":
        claims["sub"] = ["user"]
    algorithm = {"none": "none", "wrong-algorithm": "RS256"}.get(invalid, "HS256")
    key = "incorrect-key" if invalid == "wrong-key" else JWT_SECRET
    assert decode_token(token(claims, algorithm, key)) is None
