from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.database import get_db
from app.models.user import User
from app.schemas.commerce import AddCartItemRequest, UpdateCartItemRequest
from app.services.cart_service import (
    add_item_to_cart,
    clear_cart,
    remove_cart_item,
    serialize_cart,
    update_cart_item_quantity,
)

router = APIRouter(prefix="/api/cart", tags=["cart"])


@router.get("")
def get_cart(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    return serialize_cart(db, current_user)


@router.post("/items", status_code=status.HTTP_201_CREATED)
def add_cart_item(
    payload: AddCartItemRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    return add_item_to_cart(
        db,
        current_user,
        dish_id=payload.dish_id,
        quantity=payload.quantity,
        max_eta_minutes=payload.max_eta_minutes,
        relax_eta=payload.relax_eta,
    )


@router.patch("/items/{item_id}")
def patch_cart_item(
    item_id: str,
    payload: UpdateCartItemRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    return update_cart_item_quantity(
        db,
        current_user,
        item_id=item_id,
        quantity=payload.quantity,
    )


@router.delete("/items/{item_id}")
def delete_cart_item(
    item_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    return remove_cart_item(db, current_user, item_id=item_id)


@router.delete("")
def delete_cart(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    return clear_cart(db, current_user)
