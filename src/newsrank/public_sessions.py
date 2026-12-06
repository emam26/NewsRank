"""Signed anonymous session tokens; integration and cookie policy are separate."""
from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import re
import secrets
import time

_ID = re.compile(r"[0-9a-f]{32}\Z")
_ENCODED = re.compile(r"[A-Za-z0-9_-]+\Z")


def _secret(secret: bytes) -> bytes:
    if not isinstance(secret, bytes) or len(secret) < 32:
        raise ValueError("Session secret must be at least 32 bytes")
    return secret


def _encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def _decode(value: str) -> bytes:
    if not _ENCODED.fullmatch(value):
        raise ValueError("Malformed session token")
    decoded = base64.b64decode(value + "=" * (-len(value) % 4), altchars=b"-_", validate=True)
    if _encode(decoded) != value:
        raise ValueError("Malformed session token")
    return decoded


def issue_session(secret: bytes, *, ttl_seconds: int, now: int | None = None, profile_id: str | None = None) -> str:
    key = _secret(secret)
    if type(ttl_seconds) is not int or ttl_seconds <= 0:
        raise ValueError("Session lifetime must be positive")
    issued = int(time.time()) if now is None else now
    if type(issued) is not int or issued < 0:
        raise ValueError("Invalid session time")
    if profile_id is not None and not _ID.fullmatch(profile_id):
        raise ValueError("Invalid session profile")
    payload = {"session_id": secrets.token_hex(16), "profile_id": profile_id or secrets.token_hex(16),
               "expires_at": issued + ttl_seconds}
    encoded = _encode(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("ascii"))
    signature = _encode(hmac.digest(key, encoded.encode("ascii"), hashlib.sha256))
    return f"{encoded}.{signature}"


def verify_session(token: str, secret: bytes, *, now: int | None = None) -> dict | None:
    key = _secret(secret)
    current = int(time.time()) if now is None else now
    if type(current) is not int or current < 0:
        raise ValueError("Invalid session time")
    if not isinstance(token, str) or len(token) > 1024 or token.count(".") != 1:
        return None
    try:
        payload, signature = token.split(".")
        actual = _decode(signature)
        expected = hmac.digest(key, payload.encode("ascii"), hashlib.sha256)
        if len(actual) != len(expected) or not hmac.compare_digest(actual, expected):
            return None
        decoded = json.loads(_decode(payload))
        if (not isinstance(decoded, dict) or set(decoded) != {"session_id", "profile_id", "expires_at"}
                or not isinstance(decoded["session_id"], str) or not _ID.fullmatch(decoded["session_id"])
                or not isinstance(decoded["profile_id"], str) or not _ID.fullmatch(decoded["profile_id"])
                or type(decoded["expires_at"]) is not int or decoded["expires_at"] <= current):
            return None
        return decoded
    except (ValueError, TypeError, UnicodeError, binascii.Error):
        return None
