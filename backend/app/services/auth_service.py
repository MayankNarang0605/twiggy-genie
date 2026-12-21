from __future__ import annotations

import secrets
import uuid
from datetime import timezone
from typing import Tuple

import jwt
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.constants import get_city_centroid, normalize_allergens, normalize_city, normalize_diet
from app.core.errors import AuthenticationError, ConflictError
from app.core.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    hash_token,
    utcnow,
    verify_password,
)
from app.models.address import Address
from app.models.user import AuthToken, User
from app.schemas.auth import EvalTokenRequest, LoginRequest, RegisterRequest, UpdateProfileRequest


def _resolve_coordinates(
    city: str, lat: float | None, lng: float | None
) -> Tuple[float | None, float | None]:
    if lat is not None and lng is not None:
        return lat, lng
    return get_city_centroid(city)


def _issue_token(db: Session, user: User, *, label: str) -> str:
    raw_jwt, _jti, expires_at = create_access_token(user_id=user.id, token_type=label)
    record = AuthToken(
        user_id=user.id,
        token_hash=hash_token(raw_jwt),
        label=label,
        expires_at=expires_at,
    )
    db.add(record)
    db.flush()
    return raw_jwt


def _create_default_address(
    db: Session,
    *,
    user: User,
    address_line: str,
    city: str,
    lat: float | None,
    lng: float | None,
    label: str = "Home",
) -> Address:
    addr = Address(
        user_id=user.id,
        label=label,
        address_line=address_line,
        city=city,
        lat=lat,
        lng=lng,
        is_default=True,
    )
    db.add(addr)
    db.flush()
    return addr


def register_user(db: Session, payload: RegisterRequest) -> Tuple[User, str]:
    email = payload.email.strip().lower()
    existing = db.scalar(select(User).where(User.email == email))
    if existing is not None:
        raise ConflictError("An account with this email already exists.", code="EMAIL_EXISTS")

    city = normalize_city(payload.city)
    lat, lng = _resolve_coordinates(city, payload.lat, payload.lng)
    address_text = payload.address_text.strip() or f"{city} City Center"

    user = User(
        email=email,
        password_hash=hash_password(payload.password),
        full_name=payload.full_name.strip(),
        is_eval=False,
        city=city,
        address_text=address_text,
        lat=lat,
        lng=lng,
        diet=normalize_diet(payload.diet),
        allergens=normalize_allergens(payload.allergens),
        default_budget=payload.default_budget,
    )
    db.add(user)
    db.flush()

    _create_default_address(
        db,
        user=user,
        address_line=address_text,
        city=city,
        lat=lat,
        lng=lng,
        label="Home",
    )
    token = _issue_token(db, user, label="session")
    db.commit()
    db.refresh(user)
    return user, token


def login_user(db: Session, payload: LoginRequest) -> Tuple[User, str]:
    email = payload.email.strip().lower()
    user = db.scalar(select(User).where(User.email == email))
    if user is None or user.is_eval or not verify_password(payload.password, user.password_hash):
        raise AuthenticationError("Invalid email or password.", code="INVALID_CREDENTIALS")

    token = _issue_token(db, user, label="session")
    db.commit()
    db.refresh(user)
    return user, token


def create_eval_user_and_token(db: Session, payload: EvalTokenRequest) -> Tuple[User, str]:
    """Always creates a brand-new isolated user and returns its signed Bearer JWT."""
    city = normalize_city(payload.city)
    lat, lng = _resolve_coordinates(city, payload.lat, payload.lng)
    eval_uid = uuid.uuid4().hex
    address_text = (payload.address_text or "").strip() or f"Eval Delivery Address, {city}"

    user = User(
        email=f"eval-{eval_uid}@twiggy.local",
        password_hash=hash_password(secrets.token_urlsafe(24)),
        full_name=f"Eval User {eval_uid[:6]}",
        is_eval=True,
        city=city,
        address_text=address_text,
        lat=lat,
        lng=lng,
        diet=normalize_diet(payload.diet),
        allergens=normalize_allergens(payload.allergens),
        default_budget=payload.budget,
    )
    db.add(user)
    db.flush()

    _create_default_address(
        db,
        user=user,
        address_line=address_text,
        city=city,
        lat=lat,
        lng=lng,
        label="Eval",
    )
    token = _issue_token(db, user, label="eval")
    db.commit()
    db.refresh(user)
    return user, token


def authenticate_bearer_token(db: Session, raw_token: str) -> User:
    token = (raw_token or "").strip()
    if not token:
        raise AuthenticationError("Missing bearer token.")

    try:
        claims = decode_access_token(token)
    except jwt.ExpiredSignatureError as exc:
        raise AuthenticationError("Token has expired.", code="TOKEN_EXPIRED") from exc
    except jwt.InvalidTokenError as exc:
        raise AuthenticationError("Invalid bearer token.", code="INVALID_TOKEN") from exc

    token_digest = hash_token(token)
    record = db.scalar(select(AuthToken).where(AuthToken.token_hash == token_digest))
    if record is None or record.revoked_at is not None:
        raise AuthenticationError("Invalid or revoked token.", code="INVALID_TOKEN")

    expires_at = record.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at <= utcnow():
        raise AuthenticationError("Token has expired.", code="TOKEN_EXPIRED")

    if str(claims.get("sub")) != record.user_id:
        raise AuthenticationError("Token subject mismatch.", code="INVALID_TOKEN")

    user = db.get(User, record.user_id)
    if user is None:
        raise AuthenticationError("User not found for token.", code="INVALID_TOKEN")
    return user


def revoke_bearer_token(db: Session, raw_token: str) -> None:
    token_digest = hash_token(raw_token.strip())
    record = db.scalar(select(AuthToken).where(AuthToken.token_hash == token_digest))
    if record is not None and record.revoked_at is None:
        record.revoked_at = utcnow()
        db.commit()


def update_user_profile(db: Session, user: User, payload: UpdateProfileRequest) -> User:
    if payload.full_name is not None:
        user.full_name = payload.full_name.strip()
    if payload.city is not None:
        user.city = normalize_city(payload.city)
        if payload.lat is None and payload.lng is None:
            user.lat, user.lng = get_city_centroid(user.city)
    if payload.address_text is not None:
        user.address_text = payload.address_text.strip()
    if payload.lat is not None:
        user.lat = payload.lat
    if payload.lng is not None:
        user.lng = payload.lng
    if payload.diet is not None:
        user.diet = normalize_diet(payload.diet)
    if payload.allergens is not None:
        user.allergens = normalize_allergens(payload.allergens)
    if payload.default_budget is not None:
        user.default_budget = payload.default_budget

    db.add(user)
    db.commit()
    db.refresh(user)
    return user
