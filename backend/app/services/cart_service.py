from __future__ import annotations

import hashlib
import json
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import AppError, ConflictError, NotFoundError
from app.core.security import utcnow
from app.models.catalog import Dish, Restaurant
from app.models.commerce import Cart, CartItem, OrderConfirmation
from app.models.user import User
from app.services.eta_service import calculate_eta, enforce_max_eta
from app.services.guardrails import enforce_dish_for_user
from app.services.pricing_service import calculate_order_pricing, to_money


def compute_cart_hash(
    restaurant_id: Optional[str],
    items: List[tuple[str, int, int]],
) -> str:
    """Canonical SHA-256 hash binding a confirmation strictly to exact cart contents."""
    payload = {
        "restaurant_id": restaurant_id or "",
        "items": sorted(
            [{"dish_id": did, "qty": int(qty), "unit_price": int(price)} for did, qty, price in items],
            key=lambda x: x["dish_id"],
        ),
    }
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def get_or_create_cart(db: Session, user: User) -> Cart:
    cart = db.scalar(select(Cart).where(Cart.user_id == user.id))
    if cart is None:
        cart = Cart(user_id=user.id, restaurant_id=None, version=1)
        db.add(cart)
        db.flush()
    return cart


def invalidate_pending_confirmations(db: Session, user_id: str) -> None:
    """Invalidate every unused, unexpired confirmation whenever cart state changes."""
    now = utcnow()
    pending = list(
        db.scalars(
            select(OrderConfirmation).where(
                OrderConfirmation.user_id == user_id,
                OrderConfirmation.consumed_at.is_(None),
                OrderConfirmation.invalidated_at.is_(None),
            )
        ).all()
    )
    for conf in pending:
        conf.invalidated_at = now


def _validate_positive_quantity(quantity: int) -> int:
    if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity <= 0:
        raise AppError("Quantity must be a positive integer.", code="INVALID_QUANTITY")
    if quantity > 50:
        raise AppError("Quantity per dish cannot exceed 50.", code="INVALID_QUANTITY")
    return quantity


def serialize_cart(db: Session, user: User, cart: Optional[Cart] = None) -> Dict[str, Any]:
    active_cart = cart if cart is not None else get_or_create_cart(db, user)
    items = list(
        db.scalars(
            select(CartItem).where(CartItem.cart_id == active_cart.id).order_by(CartItem.id.asc())
        ).all()
    )

    if not items:
        pricing = calculate_order_pricing([], user_budget=user.default_budget)
        return {
            "cart_id": active_cart.id,
            "version": active_cart.version,
            "restaurant": None,
            "items": [],
            "item_count": 0,
            "max_eta_minutes": active_cart.max_eta_minutes,
            "eta_minutes": None,
            "eta_methodology": None,
            "cart_hash": compute_cart_hash(None, []),
            "warnings": [],
            **pricing.as_dict(),
        }

    dish_ids = [ci.dish_id for ci in items]
    dishes_map = {
        d.id: d for d in db.scalars(select(Dish).where(Dish.id.in_(dish_ids))).all()
    }
    restaurant = (
        db.get(Restaurant, active_cart.restaurant_id) if active_cart.restaurant_id else None
    )

    serialized_items: List[Dict[str, Any]] = []
    pricing_lines: List[tuple[int, int]] = []
    hash_lines: List[tuple[str, int, int]] = []
    prep_times: List[int] = []
    total_qty = 0
    warnings: List[str] = []

    for ci in items:
        dish = dishes_map.get(ci.dish_id)
        # Always trust live DB price, never stale client values
        unit_price = dish.price if dish is not None else ci.unit_price_snapshot
        line_total = to_money(unit_price) * ci.quantity
        pricing_lines.append((unit_price, ci.quantity))
        hash_lines.append((ci.dish_id, ci.quantity, unit_price))
        total_qty += ci.quantity
        if dish is not None:
            prep_times.append(dish.prep_minutes)
            if isinstance(dish.allergens, list) and len(dish.allergens) == 0 and user.allergens:
                warnings.append(
                    f"'{dish.name}' lists no allergens in dataset metadata (not independently verified)."
                )
        serialized_items.append(
            {
                "item_id": ci.id,
                "dish_id": ci.dish_id,
                "name": dish.name if dish else ci.dish_id,
                "quantity": ci.quantity,
                "unit_price": str(to_money(unit_price)),
                "line_total": str(line_total),
                "veg_type": dish.veg_type if dish else None,
                "jain_friendly": dish.jain_friendly if dish else None,
                "spice_level": dish.spice_level if dish else None,
                "allergens": dish.allergens if dish else None,
                "prep_minutes": dish.prep_minutes if dish else None,
            }
        )

    pricing = calculate_order_pricing(pricing_lines, user_budget=user.default_budget)
    if pricing.budget_warning:
        warnings.append(pricing.budget_warning)
    if pricing.requires_high_value_ack:
        warnings.append(
            f"High-value order (> ₹{pricing.high_value_threshold}): explicit additional approval is required."
        )

    eta_minutes: Optional[int] = None
    eta_methodology: Optional[str] = None
    rest_summary: Optional[Dict[str, Any]] = None
    if restaurant is not None:
        if not restaurant.is_open:
            warnings.append(f"Restaurant '{restaurant.name}' is currently closed and cannot accept orders.")
        eta = calculate_eta(
            prep_minutes=max(prep_times) if prep_times else 18,
            restaurant_lat=restaurant.lat,
            restaurant_lng=restaurant.lng,
            restaurant_city=restaurant.city,
            user_lat=user.lat,
            user_lng=user.lng,
            user_city=user.city,
        )
        eta_minutes = eta.eta_minutes
        eta_methodology = eta.methodology
        if active_cart.max_eta_minutes is not None and eta_minutes > active_cart.max_eta_minutes:
            warnings.append(
                f"Estimated ETA (~{eta_minutes}m) exceeds your requested limit of {active_cart.max_eta_minutes}m."
            )
        rest_summary = {
            "restaurant_id": restaurant.id,
            "name": restaurant.name,
            "city": restaurant.city,
            "cuisine": restaurant.cuisine,
            "is_open": restaurant.is_open,
            "rating": restaurant.rating,
        }

    return {
        "cart_id": active_cart.id,
        "version": active_cart.version,
        "restaurant": rest_summary,
        "items": serialized_items,
        "item_count": total_qty,
        "max_eta_minutes": active_cart.max_eta_minutes,
        "eta_minutes": eta_minutes,
        "eta_methodology": eta_methodology,
        "cart_hash": compute_cart_hash(active_cart.restaurant_id, hash_lines),
        "warnings": warnings,
        **pricing.as_dict(),
    }


def resolve_effective_max_eta(
    existing_max_eta: Optional[int],
    requested_max_eta: Optional[int],
    *,
    relax_eta: bool = False,
) -> Optional[int]:
    """Never silently relax an active ETA limit unless relax_eta=True is explicit."""
    if relax_eta:
        return requested_max_eta
    if existing_max_eta is not None and requested_max_eta is not None:
        return min(existing_max_eta, requested_max_eta)
    return requested_max_eta if requested_max_eta is not None else existing_max_eta


def set_cart_max_eta(
    db: Session,
    user: User,
    *,
    max_eta_minutes: Optional[int],
) -> Dict[str, Any]:
    """Persist or explicitly clear/relax the user's cart ETA limit; invalidates old previews."""
    if max_eta_minutes is not None and max_eta_minutes <= 0:
        raise AppError("max_eta_minutes must be a positive integer.", code="INVALID_ETA_LIMIT")
    cart = get_or_create_cart(db, user)
    if cart.max_eta_minutes != max_eta_minutes:
        cart.max_eta_minutes = max_eta_minutes
        cart.version += 1
        invalidate_pending_confirmations(db, user.id)
        db.commit()
        db.refresh(cart)
    return serialize_cart(db, user, cart)


def add_item_to_cart(
    db: Session,
    user: User,
    *,
    dish_id: str,
    quantity: int = 1,
    max_eta_minutes: Optional[int] = None,
    relax_eta: bool = False,
) -> Dict[str, Any]:
    qty = _validate_positive_quantity(quantity)
    dish = db.get(Dish, dish_id.strip())
    if dish is None:
        raise NotFoundError(f"Dish '{dish_id}' not found.", code="DISH_NOT_FOUND")
    restaurant = db.get(Restaurant, dish.restaurant_id)
    if restaurant is None:
        raise NotFoundError("Restaurant for dish not found.", code="RESTAURANT_NOT_FOUND")

    # Enforce deterministic guardrails BEFORE mutating cart
    enforce_dish_for_user(user=user, dish=dish, restaurant=restaurant)

    cart = get_or_create_cart(db, user)
    effective_max_eta = resolve_effective_max_eta(
        cart.max_eta_minutes, max_eta_minutes, relax_eta=relax_eta
    )
    dish_eta = calculate_eta(
        prep_minutes=dish.prep_minutes,
        restaurant_lat=restaurant.lat,
        restaurant_lng=restaurant.lng,
        restaurant_city=restaurant.city,
        user_lat=user.lat,
        user_lng=user.lng,
        user_city=user.city,
    )
    enforce_max_eta(
        actual_eta_minutes=dish_eta.eta_minutes,
        max_eta_minutes=effective_max_eta,
        subject=f"Dish '{dish.name}'",
    )

    if cart.restaurant_id is not None and cart.restaurant_id != restaurant.id:
        existing_count = len(
            list(db.scalars(select(CartItem.id).where(CartItem.cart_id == cart.id)).all())
        )
        if existing_count > 0:
            raise ConflictError(
                f"Your cart already contains items from restaurant '{cart.restaurant_id}'. "
                "Clear your cart before adding dishes from another restaurant.",
                code="CART_RESTAURANT_CONFLICT",
                details={
                    "cart_restaurant_id": cart.restaurant_id,
                    "requested_restaurant_id": restaurant.id,
                },
            )

    existing_item = db.scalar(
        select(CartItem).where(CartItem.cart_id == cart.id, CartItem.dish_id == dish.id)
    )
    if existing_item is not None:
        new_qty = existing_item.quantity + qty
        if new_qty > 50:
            raise AppError("Quantity per dish cannot exceed 50.", code="INVALID_QUANTITY")
        existing_item.quantity = new_qty
        existing_item.unit_price_snapshot = dish.price
    else:
        cart.restaurant_id = restaurant.id
        db.add(
            CartItem(
                cart_id=cart.id,
                dish_id=dish.id,
                quantity=qty,
                unit_price_snapshot=dish.price,
            )
        )

    cart.max_eta_minutes = effective_max_eta
    cart.version += 1
    invalidate_pending_confirmations(db, user.id)
    db.commit()
    db.refresh(cart)
    return serialize_cart(db, user, cart)


def update_cart_item_quantity(
    db: Session,
    user: User,
    *,
    item_id: str,
    quantity: int,
) -> Dict[str, Any]:
    qty = _validate_positive_quantity(quantity)
    cart = get_or_create_cart(db, user)
    item = db.scalar(
        select(CartItem).where(CartItem.id == item_id.strip(), CartItem.cart_id == cart.id)
    )
    if item is None:
        raise NotFoundError("Cart item not found.", code="CART_ITEM_NOT_FOUND")

    dish = db.get(Dish, item.dish_id)
    if dish is None:
        raise NotFoundError("Dish no longer exists.", code="DISH_NOT_FOUND")
    restaurant = db.get(Restaurant, dish.restaurant_id)
    if restaurant is None:
        raise NotFoundError("Restaurant no longer exists.", code="RESTAURANT_NOT_FOUND")

    # Re-run guardrails on quantity modification
    enforce_dish_for_user(user=user, dish=dish, restaurant=restaurant)

    item.quantity = qty
    item.unit_price_snapshot = dish.price
    cart.version += 1
    invalidate_pending_confirmations(db, user.id)
    db.commit()
    db.refresh(cart)
    return serialize_cart(db, user, cart)


def remove_cart_item(db: Session, user: User, *, item_id: str) -> Dict[str, Any]:
    cart = get_or_create_cart(db, user)
    item = db.scalar(
        select(CartItem).where(CartItem.id == item_id.strip(), CartItem.cart_id == cart.id)
    )
    if item is None:
        raise NotFoundError("Cart item not found.", code="CART_ITEM_NOT_FOUND")

    db.delete(item)
    db.flush()

    remaining = db.scalar(select(CartItem.id).where(CartItem.cart_id == cart.id))
    if remaining is None:
        cart.restaurant_id = None

    cart.version += 1
    invalidate_pending_confirmations(db, user.id)
    db.commit()
    db.refresh(cart)
    return serialize_cart(db, user, cart)


def clear_cart(db: Session, user: User) -> Dict[str, Any]:
    cart = get_or_create_cart(db, user)
    items = list(db.scalars(select(CartItem).where(CartItem.cart_id == cart.id)).all())
    for item in items:
        db.delete(item)
    cart.restaurant_id = None
    cart.max_eta_minutes = None
    cart.version += 1
    invalidate_pending_confirmations(db, user.id)
    db.commit()
    db.refresh(cart)
    return serialize_cart(db, user, cart)
