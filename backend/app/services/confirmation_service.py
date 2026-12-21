from __future__ import annotations

from datetime import timezone
from decimal import Decimal
from typing import Any, Dict

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import AppError, ConflictError
from app.core.security import confirmation_expiry, generate_confirmation_code, hash_token, utcnow
from app.models.commerce import Cart, OrderConfirmation
from app.models.user import User


def create_confirmation(
    db: Session,
    *,
    user: User,
    cart: Cart,
    restaurant_id: str,
    cart_hash: str,
    snapshot_json: Dict[str, Any],
    total_amount: Decimal,
    requires_high_value_ack: bool,
) -> tuple[str, OrderConfirmation]:
    """Generate a CSPRNG confirmation token and store only its SHA-256 hash in DB."""
    settings = get_settings()
    raw_code = generate_confirmation_code()
    code_hash = hash_token(raw_code)
    expires_at = confirmation_expiry(settings.confirmation_ttl_minutes)

    record = OrderConfirmation(
        confirmation_code=code_hash,
        user_id=user.id,
        restaurant_id=restaurant_id,
        cart_version=cart.version,
        cart_hash=cart_hash,
        snapshot_json=snapshot_json,
        total_amount=total_amount,
        requires_high_value_ack=requires_high_value_ack,
        expires_at=expires_at,
    )
    db.add(record)
    db.flush()
    return raw_code, record


def load_and_validate_confirmation(
    db: Session,
    *,
    user: User,
    confirmation_id: str,
    expected_cart_hash: str,
    expected_restaurant_id: str,
    expected_cart_version: int,
    high_value_acknowledged: bool,
) -> OrderConfirmation:
    """Validate existence, ownership, expiry, single-use, cart binding & high-value ack."""
    raw = (confirmation_id or "").strip()
    if not raw:
        raise AppError(
            "A valid confirmation_id from preview_order is required before placing an order.",
            status_code=400,
            code="CONFIRMATION_REQUIRED",
        )

    code_hash = hash_token(raw)
    stmt = select(OrderConfirmation).where(OrderConfirmation.confirmation_code == code_hash)
    if db.bind is not None and db.bind.dialect.name != "sqlite":
        stmt = stmt.with_for_update()

    record = db.scalar(stmt)
    if record is None or record.user_id != user.id:
        raise AppError(
            "Invalid confirmation_id for this user.",
            status_code=404,
            code="CONFIRMATION_NOT_FOUND",
        )

    if record.consumed_at is not None:
        raise ConflictError(
            "This confirmation_id has already been used.",
            code="CONFIRMATION_ALREADY_USED",
        )

    if record.invalidated_at is not None:
        raise ConflictError(
            "This confirmation_id was invalidated because your cart changed. Run preview_order again.",
            code="CONFIRMATION_INVALIDATED",
        )

    expires_at = record.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at <= utcnow():
        raise ConflictError(
            "This confirmation_id has expired. Run preview_order again.",
            code="CONFIRMATION_EXPIRED",
        )

    if (
        record.cart_hash != expected_cart_hash
        or record.restaurant_id != expected_restaurant_id
        or record.cart_version != expected_cart_version
    ):
        raise ConflictError(
            "Your cart has changed since preview_order. Please preview your order again.",
            code="CART_CHANGED_SINCE_PREVIEW",
        )

    if record.requires_high_value_ack and high_value_acknowledged is not True:
        raise AppError(
            f"Order total ₹{record.total_amount} exceeds ₹2,000.00. "
            "Explicit boolean high-value acknowledgement (high_value_acknowledged=true) is required.",
            status_code=422,
            code="HIGH_VALUE_ACK_REQUIRED",
            details={
                "total_amount": str(record.total_amount),
                "threshold": "2000.00",
                "requires_high_value_ack": True,
            },
        )

    return record
