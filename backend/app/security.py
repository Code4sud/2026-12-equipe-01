"""Bearer tokens signed with HMAC-SHA256 (no external dependency).

Good enough for the hackathon demo accounts. Replace with a standard JWT
implementation as soon as an identity provider is involved.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time

from .config import TOKEN_SECRET, TOKEN_TTL_SECONDS


def _encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _decode(encoded: str) -> bytes:
    return base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4))


def _sign(encoded_payload: str) -> str:
    digest = hmac.new(TOKEN_SECRET.encode(), encoded_payload.encode(), hashlib.sha256).digest()
    return _encode(digest)


def create_token(user_id: str) -> tuple[str, int]:
    """Issue an `payload.signature` token and its lifetime in seconds."""
    expires_at = int(time.time()) + TOKEN_TTL_SECONDS
    encoded_payload = _encode(
        json.dumps({"sub": user_id, "exp": expires_at}, separators=(",", ":")).encode()
    )
    return f"{encoded_payload}.{_sign(encoded_payload)}", TOKEN_TTL_SECONDS


def decode_token(token: str) -> dict | None:
    """Check signature and expiry. Return `None` for an invalid token."""
    try:
        encoded_payload, signature = token.split(".", 1)
    except ValueError:
        return None
    if not hmac.compare_digest(signature, _sign(encoded_payload)):
        return None
    try:
        data = json.loads(_decode(encoded_payload))
    except (ValueError, TypeError):
        return None
    if int(data.get("exp", 0)) < int(time.time()):
        return None
    return data
