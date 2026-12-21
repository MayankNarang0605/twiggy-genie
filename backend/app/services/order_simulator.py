from __future__ import annotations

from typing import Any, Dict, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.constants import ORDER_LIFECYCLE
from app.core.errors import ConflictError, NotFoundError
from app.models.catalog import Restaurant
from app.models.commerce import Order, OrderStatusEvent
from app.models.user import User
from app.services.order_service import _serialize_order


def get_next_status(current_status: str) -> Optional[str]:
    if current_status not in ORDER_LIFECYCLE:
        return None
    idx = ORDER_LIFECYCLE.index(current_status)
    if idx + 1 >= len(ORDER_LIFECYCLE):
        return None
    return ORDER_LIFECYCLE[idx + 1]


def advance_order_status(
    db: Session,
    *,
    order_identifier: str,
    owner: Optional[User] = None,
    target_status: Optional[str] = None,
    note: Optional[str] = None,
) -> Dict[str, Any]:
    """Deterministically advance an order strictly one stage forward along ORDER_LIFECYCLE."""
    key = (order_identifier or "").strip()
    stmt = (
        select(Order)
        .options(selectinload(Order.items), selectinload(Order.events))
        .where((Order.order_number == key) | (Order.id == key))
    )
    if owner is not None:
        stmt = stmt.where(Order.user_id == owner.id)

    order = db.scalar(stmt)
    if order is None:
        raise NotFoundError(f"Order '{order_identifier}' not found.", code="ORDER_NOT_FOUND")

    if order.status == "CANCELLED":
        raise ConflictError("Cannot advance a cancelled order.", code="INVALID_STATUS_TRANSITION")
    if order.status == "DELIVERED":
        raise ConflictError("Order is already delivered.", code="INVALID_STATUS_TRANSITION")

    next_status = get_next_status(order.status)
    if next_status is None:
        raise ConflictError(
            f"No valid transition from status '{order.status}'.",
            code="INVALID_STATUS_TRANSITION",
        )

    if target_status is not None and target_status.strip().upper() != next_status:
        raise ConflictError(
            f"Invalid transition '{order.status}' -> '{target_status}'. "
            f"Next valid stage is '{next_status}'.",
            code="INVALID_STATUS_TRANSITION",
            details={"current_status": order.status, "next_valid_status": next_status},
        )

    prev = order.status
    order.status = next_status
    db.add(
        OrderStatusEvent(
            order_id=order.id,
            previous_status=prev,
            status=next_status,
            note=(note or f"Simulated transition: {prev} -> {next_status}").strip()[:255],
        )
    )
    db.commit()

    refreshed = db.scalar(
        select(Order)
        .options(selectinload(Order.items), selectinload(Order.events))
        .where(Order.id == order.id)
    )
    assert refreshed is not None
    restaurant = db.get(Restaurant, refreshed.restaurant_id)
    return _serialize_order(refreshed, restaurant)
