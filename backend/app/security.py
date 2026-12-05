"""Password hashing, TOTP, opaque tokens and content checksums."""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
import struct
import time

from .config import settings

SCRYPT_N = 2**14
SCRYPT_R = 8
SCRYPT_P = 1


# --------------------------------------------------------------- passwords
def hash_password(password: str) -> str:
    if len(password) < 8:
        raise ValueError("Password must be at least 8 characters")
    salt = os.urandom(16)
    digest = hashlib.scrypt(
        password.encode("utf-8"), salt=salt, n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P, dklen=32
    )
    return "scrypt${}${}${}${}${}".format(
        SCRYPT_N, SCRYPT_R, SCRYPT_P,
        base64.b64encode(salt).decode(),
        base64.b64encode(digest).decode(),
    )


def verify_password(password: str, stored: str | None) -> bool:
    if not stored:
        return False
    try:
        algo, n, r, p, salt_b64, hash_b64 = stored.split("$")
        if algo != "scrypt":
            return False
        salt = base64.b64decode(salt_b64)
        expected = base64.b64decode(hash_b64)
        digest = hashlib.scrypt(
            password.encode("utf-8"), salt=salt,
            n=int(n), r=int(r), p=int(p), dklen=len(expected),
        )
        return hmac.compare_digest(digest, expected)
    except Exception:
        return False


# ------------------------------------------------------------------ tokens
def new_token(nbytes: int = 32) -> str:
    return secrets.token_urlsafe(nbytes)


def token_hash(token: str) -> str:
    return hashlib.sha256((token + settings.secret_key).encode("utf-8")).hexdigest()


def checksum(payload: str) -> str:
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def chain_hash(prev_hash: str | None, payload: str) -> str:
    material = f"{prev_hash or 'genesis'}|{payload}"
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


# --------------------------------------------------------------------- TOTP
def _b32_decode(secret: str) -> bytes:
    pad = "=" * (-len(secret) % 8)
    return base64.b32decode(secret.upper() + pad)


def totp_now(secret: str, step: int = 30, digits: int = 6, at: float | None = None) -> str:
    counter = int((at or time.time()) // step)
    key = _b32_decode(secret)
    msg = struct.pack(">Q", counter)
    digest = hmac.new(key, msg, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code = struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF
    return str(code % (10**digits)).zfill(digits)


def totp_verify(secret: str | None, code: str, window: int = 1) -> bool:
    if not secret or not code:
        return False
    code = code.strip().replace(" ", "")
    now = time.time()
    for drift in range(-window, window + 1):
        if hmac.compare_digest(totp_now(secret, at=now + drift * 30), code):
            return True
    return False


def new_totp_secret() -> str:
    return base64.b32encode(os.urandom(20)).decode().rstrip("=")


def totp_uri(secret: str, email: str, issuer: str = "WZDM LiveRecord") -> str:
    return (
        f"otpauth://totp/{issuer}:{email}?secret={secret}"
        f"&issuer={issuer.replace(' ', '%20')}&digits=6&period=30"
    )
