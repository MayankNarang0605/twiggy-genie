from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone

import bcrypt

from app.core.config import get_settings


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def hash_password(password: str) -> str:
    settings = get_settings()
    rounds = max(4, min(settings.bcrypt_rounds, 14))
    salt = bcrypt.gensalt(rounds=rounds)
    return bcrypt.hashpw(password.encode("utf-8"), salt).decode("utf-8")


def verify_password(plain_password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(plain_password.encode("utf-8"), password_hash.encode("utf-8"))
    except (ValueError, TypeError):
        return False


def generate_bearer_token() -> str:
    # 32 bytes -> 43 url-safe chars (256 bits of entropy)
    return f"twg_{secrets.token_urlsafe(32)}"


def hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def verify_token_hash(raw_token: str, stored_hash: str) -> bool:
    return hmac.compare_digest(hash_token(raw_token), stored_hash)


def generate_confirmation_code() -> str:
    # Server-side, unpredictable, opaque confirmation token
    return f"cnf_{secrets.token_urlsafe(24)}"


def token_expiry(hours: int) -> datetime:
    return utcnow() + timedelta(hours=hours)


def confirmation_expiry(minutes: int) -> datetime:
    return utcnow() + timedelta(minutes=minutes)
