from __future__ import annotations

import secrets
from decimal import Decimal
from typing import Any, Dict, List

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.core.constants import CANCELLABLE_STATUSES
from app.core.errors import AppError, ConflictError, NotFoundError
from app.core.security import utcnow
from app.models.address import Address
from app.models.catalog import Dish, Restaurant
from app.models.commerce import Cart, CartItem, Order, OrderItem, OrderStatusEvent
from app.models.user import User
from app.services.cart_service import (
    compute_cart_hash,
    get_or_create_cart,
    invalidate_pending_confirmations,
    resolve_effective_max_eta,
)
from app.services.confirmation_service import create_confirmation, load_and_validate_confirmation
from app.services.eta_service import calculate_eta, enforce_max_eta
from app.services.guardrails import enforce_dish_for_user
from app.services.pricing_service import calculate_order_pricing, to_money


def _generate_order_number() -> str:
    return f"TWG-{secrets.token_hex(4).upper()}"


def _serialize_order(order: Order, restaurant: Restaurant | None = None) -> Dict[str, Any]:
    return {
        "order_id": order.id,
        "order_number": order.order_number,
        "status": order.status,
        "restaurant": (
            {
                "restaurant_id": restaurant.id,
                "name": restaurant.name,
                "city": restaurant.city,
                "cuisine": restaurant.cuisine,
            }
            if restaurant is not None
            else {"restaurant_id": order.restaurant_id}
        ),
        "delivery_address": order.delivery_address,
        "subtotal": str(to_money(order.subtotal)),
        "delivery_fee": str(to_money(order.delivery_fee)),
        "platform_fee": str(to_money(order.platform_fee)),
        "taxes": str(to_money(order.gst)),
        "total_amount": str(to_money(order.total_amount)),
        "eta_minutes": order.eta_minutes,
        "items": [
            {
                "dish_id": item.dish_id,
                "name": item.dish_name_snapshot,
                "quantity": item.quantity,
                "unit_price": str(to_money(item.unit_price)),
                "line_total": str(to_money(item.line_total)),
            }
            for item in order.items
        ],
        "status_history": [
            {
                "previous_status": ev.previous_status,
                "status": ev.status,
                "note": ev.note,
                "changed_at": ev.created_at.isoformat() if ev.created_at else None,
            }
            for ev in order.events
        ],
        "placed_at": order.placed_at.isoformat() if order.placed_at else None,
        "updated_at": order.updated_at.isoformat() if order.updated_at else None,
    }


def _load_and_validate_cart_for_checkout(
    db: Session,
    user: User,
    *,
    max_eta_minutes: int | None = None,
    relax_eta: bool = False,
) -> tuple[Cart, Restaurant, List[CartItem], Dict[str, Dish], str, int, int | None, Any]:
    """Load cart and revalidate EVERY guardrail (including ETA) before preview or placement."""
    cart = get_or_create_cart(db, user)
    items = list(
        db.scalars(
            select(CartItem).where(CartItem.cart_id == cart.id).order_by(CartItem.id.asc())
        ).all()
    )
    if not items or not cart.restaurant_id:
        raise AppError("Your cart is empty. Add items before previewing or ordering.", code="CART_EMPTY")

    restaurant = db.get(Restaurant, cart.restaurant_id)
    if restaurant is None:
        raise NotFoundError("Cart restaurant no longer exists.", code="RESTAURANT_NOT_FOUND")

    dish_ids = [ci.dish_id for ci in items]
    dishes_map = {
        d.id: d for d in db.scalars(select(Dish).where(Dish.id.in_(dish_ids))).all()
    }

    pricing_lines: List[tuple[int, int]] = []
    hash_lines: List[tuple[str, int, int]] = []
    prep_times: List[int] = []

    for ci in items:
        dish = dishes_map.get(ci.dish_id)
        if dish is None:
            raise NotFoundError(f"Dish '{ci.dish_id}' is no longer available.", code="DISH_NOT_FOUND")
        # Full server-side guardrail check (open restaurant, dish available, FK, diet, allergen)
        enforce_dish_for_user(user=user, dish=dish, restaurant=restaurant)
        pricing_lines.append((dish.price, ci.quantity))
        hash_lines.append((dish.id, ci.quantity, dish.price))
        prep_times.append(dish.prep_minutes)

    pricing = calculate_order_pricing(pricing_lines, user_budget=user.default_budget)
    eta = calculate_eta(
        prep_minutes=max(prep_times) if prep_times else 18,
        restaurant_lat=restaurant.lat,
        restaurant_lng=restaurant.lng,
        restaurant_city=restaurant.city,
        user_lat=user.lat,
        user_lng=user.lng,
        user_city=user.city,
    )
    effective_max_eta = resolve_effective_max_eta(
        cart.max_eta_minutes, max_eta_minutes, relax_eta=relax_eta
    )
    enforce_max_eta(
        actual_eta_minutes=eta.eta_minutes,
        max_eta_minutes=effective_max_eta,
        subject="Order",
    )
    cart_hash = compute_cart_hash(restaurant.id, hash_lines)
    return cart, restaurant, items, dishes_map, cart_hash, eta.eta_minutes, effective_max_eta, pricing


def preview_order(
    db: Session,
    user: User,
    *,
    max_eta_minutes: int | None = None,
    relax_eta: bool = False,
) -> Dict[str, Any]:
    """Revalidate cart (incl. ETA), compute exact Decimal totals + ETA, generate confirmation_id."""
    cart, restaurant, items, dishes_map, cart_hash, eta_minutes, effective_max_eta, pricing = (
        _load_and_validate_cart_for_checkout(
            db, user, max_eta_minutes=max_eta_minutes, relax_eta=relax_eta
        )
    )

    if cart.max_eta_minutes != effective_max_eta:
        cart.max_eta_minutes = effective_max_eta

    preview_items = [
        {
            "dish_id": ci.dish_id,
            "name": dishes_map[ci.dish_id].name,
            "quantity": ci.quantity,
            "unit_price": str(to_money(dishes_map[ci.dish_id].price)),
            "line_total": str(to_money(dishes_map[ci.dish_id].price) * ci.quantity),
        }
        for ci in items
    ]

    snapshot = {
        "restaurant_id": restaurant.id,
        "restaurant_name": restaurant.name,
        "items": preview_items,
        "eta_minutes": eta_minutes,
        "max_eta_minutes": effective_max_eta,
        "delivery_address": user.address_text or f"{user.city} City Center",
        **pricing.as_dict(),
    }

    # Invalidate older pending confirmations for this user so only the latest preview stays active
    invalidate_pending_confirmations(db, user.id)
    raw_code, conf = create_confirmation(
        db,
        user=user,
        cart=cart,
        restaurant_id=restaurant.id,
        cart_hash=cart_hash,
        snapshot_json=snapshot,
        total_amount=pricing.total_amount,
        requires_high_value_ack=pricing.requires_high_value_ack,
    )
    db.commit()

    return {
        "confirmation_id": raw_code,
        "expires_at": conf.expires_at.isoformat(),
        "restaurant": {
            "restaurant_id": restaurant.id,
            "name": restaurant.name,
            "city": restaurant.city,
            "cuisine": restaurant.cuisine,
            "is_open": restaurant.is_open,
        },
        "delivery_address": snapshot["delivery_address"],
        "items": preview_items,
        "eta_minutes": eta_minutes,
        "max_eta_minutes": effective_max_eta,
        "cart_hash": cart_hash,
        **pricing.as_dict(),
    }


def place_order(
    db: Session,
    user: User,
    *,
    confirmation_id: str,
    high_value_acknowledged: bool = False,
    max_eta_minutes: int | None = None,
) -> Dict[str, Any]:
    """Transactionally validate confirmation + guardrails (incl. ETA) and place an order."""
    cart, restaurant, items, dishes_map, cart_hash, eta_minutes, effective_max_eta, pricing = (
        _load_and_validate_cart_for_checkout(db, user, max_eta_minutes=max_eta_minutes)
    )

    confirmation = load_and_validate_confirmation(
        db,
        user=user,
        confirmation_id=confirmation_id,
        expected_cart_hash=cart_hash,
        expected_restaurant_id=restaurant.id,
        expected_cart_version=cart.version,
        high_value_acknowledged=high_value_acknowledged,
    )

    # Re-enforce any ETA bound recorded inside the server-side confirmation snapshot too
    conf_max_eta = (confirmation.snapshot_json or {}).get("max_eta_minutes")
    if isinstance(conf_max_eta, int):
        strict_eta = resolve_effective_max_eta(effective_max_eta, conf_max_eta)
        enforce_max_eta(
            actual_eta_minutes=eta_minutes,
            max_eta_minutes=strict_eta,
            subject="Order",
        )

    now = utcnow()
    if confirmation.requires_high_value_ack:
        confirmation.high_value_acknowledged_at = now
    confirmation.consumed_at = now

    # Resolve delivery address strictly from authenticated user's DB record (never restaurant copy!)
    default_addr = db.scalar(
        select(Address).where(Address.user_id == user.id, Address.is_default.is_(True))
    )
    delivery_address = (
        default_addr.address_line
        if default_addr is not None and default_addr.address_line
        else (user.address_text or f"{user.city} City Center")
    )

    order = Order(
        order_number=_generate_order_number(),
        user_id=user.id,
        restaurant_id=restaurant.id,
        confirmation_id=confirmation.id,
        status="PLACED",
        delivery_address_id=default_addr.id if default_addr is not None else None,
        delivery_address=delivery_address,
        subtotal=pricing.subtotal,
        delivery_fee=pricing.delivery_fee,
        platform_fee=pricing.platform_fee,
        gst=pricing.taxes,
        total_amount=pricing.total_amount,
        eta_minutes=eta_minutes,
    )
    db.add(order)
    db.flush()

    for ci in items:
        dish = dishes_map[ci.dish_id]
        db.add(
            OrderItem(
                order_id=order.id,
                dish_id=dish.id,
                dish_name_snapshot=dish.name,
                quantity=ci.quantity,
                unit_price=dish.price,
                line_total=dish.price * ci.quantity,
            )
        )

    db.add(
        OrderStatusEvent(
            order_id=order.id,
            previous_status=None,
            status="PLACED",
            note="Order confirmed and placed.",
        )
    )

    # Clear cart and invalidate any other pending confirmations
    for ci in items:
        db.delete(ci)
    cart.restaurant_id = None
    cart.max_eta_minutes = None
    cart.version += 1
    invalidate_pending_confirmations(db, user.id)

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError(
            "Duplicate order placement rejected.",
            code="DUPLICATE_ORDER",
        ) from exc

    loaded = db.scalar(
        select(Order)
        .options(selectinload(Order.items), selectinload(Order.events))
        .where(Order.id == order.id)
    )
    assert loaded is not None
    return _serialize_order(loaded, restaurant)


def _find_user_order(db: Session, user: User, identifier: str) -> Order:
    key = (identifier or "").strip()
    order = db.scalar(
        select(Order)
        .options(selectinload(Order.items), selectinload(Order.events))
        .where(
            Order.user_id == user.id,
            (Order.order_number == key) | (Order.id == key),
        )
    )
    if order is None:
        raise NotFoundError(f"Order '{identifier}' not found.", code="ORDER_NOT_FOUND")
    return order


def list_orders(db: Session, user: User) -> List[Dict[str, Any]]:
    orders = list(
        db.scalars(
            select(Order)
            .options(selectinload(Order.items), selectinload(Order.events))
            .where(Order.user_id == user.id)
            .order_by(Order.placed_at.desc())
        ).all()
    )
    if not orders:
        return []
    r_ids = {o.restaurant_id for o in orders}
    r_map = {r.id: r for r in db.scalars(select(Restaurant).where(Restaurant.id.in_(r_ids))).all()}
    return [_serialize_order(o, r_map.get(o.restaurant_id)) for o in orders]


def track_order(db: Session, user: User, order_identifier: str) -> Dict[str, Any]:
    order = _find_user_order(db, user, order_identifier)
    restaurant = db.get(Restaurant, order.restaurant_id)
    return _serialize_order(order, restaurant)


def cancel_order(
    db: Session,
    user: User,
    order_identifier: str,
    *,
    reason: str = "Cancelled by user.",
) -> Dict[str, Any]:
    order = _find_user_order(db, user, order_identifier)
    if order.status == "CANCELLED":
        raise ConflictError("Order is already cancelled.", code="ORDER_ALREADY_CANCELLED")
    if order.status not in CANCELLABLE_STATUSES:
        raise ConflictError(
            f"Order cannot be cancelled while in status '{order.status}'. "
            f"Cancellation is allowed only in: {', '.join(CANCELLABLE_STATUSES)}.",
            code="ORDER_NOT_CANCELLABLE",
            details={"current_status": order.status, "cancellable_statuses": list(CANCELLABLE_STATUSES)},
        )

    prev = order.status
    order.status = "CANCELLED"
    db.add(
        OrderStatusEvent(
            order_id=order.id,
            previous_status=prev,
            status="CANCELLED",
            note=(reason or "Cancelled by user.").strip()[:255],
        )
    )
    db.commit()

    refreshed = _find_user_order(db, user, order.id)
    restaurant = db.get(Restaurant, refreshed.restaurant_id)
    return _serialize_order(refreshed, restaurant)
