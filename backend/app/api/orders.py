from __future__ import annotations

from typing import Any, Dict, List

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.database import get_db
from app.models.user import User
from app.schemas.commerce import (
    AdvanceOrderRequest,
    CancelOrderRequest,
    PlaceOrderRequest,
    PreviewOrderRequest,
)
from app.services.order_service import (
    cancel_order,
    list_orders,
    place_order,
    preview_order,
    track_order,
)
from app.services.order_simulator import advance_order_status

router = APIRouter(prefix="/api/orders", tags=["orders"])


@router.post("/preview")
def preview_user_order(
    payload: PreviewOrderRequest | None = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    return preview_order(
        db,
        current_user,
        max_eta_minutes=payload.max_eta_minutes if payload else None,
        relax_eta=payload.relax_eta if payload else False,
    )


@router.post("", status_code=status.HTTP_201_CREATED)
def create_order(
    payload: PlaceOrderRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    return place_order(
        db,
        current_user,
        confirmation_id=payload.confirmation_id,
        high_value_acknowledged=payload.high_value_acknowledged,
        max_eta_minutes=payload.max_eta_minutes,
    )


@router.get("")
def get_user_orders(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> List[Dict[str, Any]]:
    return list_orders(db, current_user)


@router.get("/{order_id}")
def get_single_order(
    order_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    return track_order(db, current_user, order_id)


@router.post("/{order_id}/cancel")
def cancel_user_order(
    order_id: str,
    payload: CancelOrderRequest | None = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    reason = payload.reason if payload is not None else "Cancelled by user."
    return cancel_order(db, current_user, order_id, reason=reason)


@router.post("/{order_id}/advance")
def simulate_next_order_status(
    order_id: str,
    payload: AdvanceOrderRequest | None = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Deterministic lifecycle simulator hook (PLACED->ACCEPTED->PREPARING->OUT_FOR_DELIVERY->DELIVERED)."""
    return advance_order_status(
        db,
        order_identifier=order_id,
        owner=current_user,
        target_status=payload.target_status if payload else None,
        note=payload.note if payload else None,
    )
