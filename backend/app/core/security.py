from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Tuple

import bcrypt
import jwt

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


def create_access_token(
    *,
    user_id: str,
    token_type: str = "session",
    expires_minutes: int | None = None,
) -> Tuple[str, str, datetime]:
    """Create a signed JWT Bearer token.

    Returns (jwt_token, jti, expires_at). The token hash is persisted in auth_tokens
    so logout revocation and strict per-user isolation work across REST and MCP.
    """
    settings = get_settings()
    now = utcnow()
    ttl = expires_minutes if expires_minutes is not None else settings.access_token_expire_minutes
    expires_at = now + timedelta(minutes=ttl)
    jti = uuid.uuid4().hex
    payload: Dict[str, Any] = {
        "sub": user_id,
        "jti": jti,
        "typ": token_type,
        "iat": int(now.timestamp()),
        "exp": int(expires_at.timestamp()),
    }
    encoded = jwt.encode(payload, settings.secret_key, algorithm=settings.jwt_algorithm)
    return encoded, jti, expires_at


def decode_access_token(raw_token: str) -> Dict[str, Any]:
    """Verify JWT signature, algorithm, and expiry."""
    settings = get_settings()
    return jwt.decode(
        raw_token,
        settings.secret_key,
        algorithms=[settings.jwt_algorithm],
        options={"require": ["sub", "jti", "exp"]},
    )


def hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def verify_token_hash(raw_token: str, stored_hash: str) -> bool:
    return hmac.compare_digest(hash_token(raw_token), stored_hash)


def generate_confirmation_code() -> str:
    """Server-side, unpredictable, opaque confirmation token (Day 2)."""
    return f"cnf_{secrets.token_urlsafe(24)}"


def confirmation_expiry(minutes: int) -> datetime:
    return utcnow() + timedelta(minutes=minutes)
