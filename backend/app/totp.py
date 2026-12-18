"""Pure-stdlib RFC 6238 TOTP helper (no external dependencies required)."""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import struct
import time
from urllib.parse import quote


def generate_totp_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")


def _decode_secret(secret: str) -> bytes:
    cleaned = secret.strip().replace(" ", "").upper()
    pad = (-len(cleaned)) % 8
    return base64.b32decode(cleaned + ("=" * pad), casefold=True)


def hotp(secret: str, counter: int, digits: int = 6) -> str:
    key = _decode_secret(secret)
    msg = struct.pack(">Q", counter)
    digest = hmac.new(key, msg, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code = (struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF) % (10 ** digits)
    return str(code).zfill(digits)


def totp_code(secret: str, timestamp: float | None = None, step: int = 30, digits: int = 6) -> str:
    ts = int(time.time() if timestamp is None else timestamp)
    return hotp(secret, ts // step, digits=digits)


def verify_totp(secret: str, code: str, window: int = 1, timestamp: float | None = None, step: int = 30) -> bool:
    if not secret or not code:
        return False
    cleaned = code.strip().replace(" ", "")
    if not cleaned.isdigit() or len(cleaned) != 6:
        return False
    ts = int(time.time() if timestamp is None else timestamp)
    counter = ts // step
    for delta in range(-window, window + 1):
        if hmac.compare_digest(hotp(secret, counter + delta), cleaned):
            return True
    return False


def provisioning_uri(secret: str, account_email: str, issuer: str = "AttendPulse") -> str:
    label = quote(f"{issuer}:{account_email}")
    return f"otpauth://totp/{label}?secret={secret}&issuer={quote(issuer)}&algorithm=SHA1&digits=6&period=30"
