from __future__ import annotations

from typing import Any, Dict, List, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError
from app.models.catalog import Dish, Restaurant
from app.models.user import User
from app.services.eta_service import calculate_eta, median_prep_minutes
from app.services.guardrails import (
    evaluate_dish_for_user,
    serialize_untrusted_restaurant_description,
)
from app.services.pricing_service import calculate_order_pricing


def get_menu(
    db: Session,
    restaurant_id: str,
    *,
    user: Optional[User] = None,
    veg_type: Optional[str] = None,
    jain_only: bool = False,
    min_spice: Optional[int] = None,
    max_spice: Optional[int] = None,
    max_price: Optional[int] = None,
    max_eta_minutes: Optional[int] = None,
    available_only: bool = False,
    safe_only: bool = False,
    query: Optional[str] = None,
    limit: int = 50,
    offset: int = 0,
) -> Dict[str, Any]:
    restaurant = db.get(Restaurant, restaurant_id.strip())
    if restaurant is None:
        raise NotFoundError(
            f"Restaurant '{restaurant_id}' not found.", code="RESTAURANT_NOT_FOUND"
        )

    stmt = select(Dish).where(Dish.restaurant_id == restaurant.id)
    if veg_type and veg_type.strip():
        stmt = stmt.where(func.lower(Dish.veg_type) == veg_type.strip().lower())
    if jain_only:
        stmt = stmt.where(Dish.veg_type == "veg", Dish.jain_friendly.is_(True))
    if min_spice is not None:
        stmt = stmt.where(Dish.spice_level >= min_spice)
    if max_spice is not None:
        stmt = stmt.where(Dish.spice_level <= max_spice)
    if max_price is not None:
        stmt = stmt.where(Dish.price <= max_price)
    if available_only:
        stmt = stmt.where(Dish.is_available.is_(True))
    if query and query.strip():
        stmt = stmt.where(func.lower(Dish.name).like(f"%{query.strip().lower()}%"))

    stmt = stmt.order_by(Dish.rating.desc(), Dish.price.asc(), Dish.id.asc())
    all_matching = list(db.scalars(stmt).all())

    dish_rows: List[Dict[str, Any]] = []
    for dish in all_matching:
        safety = (
            evaluate_dish_for_user(user=user, dish=dish, restaurant=restaurant)
            if user is not None
            else None
        )
        if safe_only and safety is not None and not safety.allowed:
            continue

        dish_eta = calculate_eta(
            prep_minutes=dish.prep_minutes,
            restaurant_lat=restaurant.lat,
            restaurant_lng=restaurant.lng,
            restaurant_city=restaurant.city,
            user_lat=user.lat if user else None,
            user_lng=user.lng if user else None,
            user_city=user.city if user else None,
        )
        fits_max_eta = (
            dish_eta.eta_minutes <= max_eta_minutes
            if max_eta_minutes is not None
            else True
        )
        if max_eta_minutes is not None and not fits_max_eta:
            continue

        single_pricing = calculate_order_pricing(
            [(dish.price, 1)],
            user_budget=user.default_budget if user is not None else None,
        )
        row: Dict[str, Any] = {
            "dish_id": dish.id,
            "restaurant_id": dish.restaurant_id,
            "name": dish.name,
            "price": dish.price,
            "estimated_final_payable_1x": str(single_pricing.total_amount),
            "veg_type": dish.veg_type,
            "jain_friendly": dish.jain_friendly,
            "spice_level": dish.spice_level,
            "allergens": list(dish.allergens) if isinstance(dish.allergens, list) else None,
            "prep_minutes": dish.prep_minutes,
            "eta_minutes": dish_eta.eta_minutes,
            "fits_max_eta": fits_max_eta,
            "rating": dish.rating,
            "is_available": dish.is_available,
        }
        if safety is not None:
            row["fits_user_budget_1x"] = single_pricing.within_budget
            row["safe_for_user"] = safety.allowed
            row["blocked_codes"] = safety.blocked_codes
            row["blocked_reasons"] = safety.reasons
            if safety.metadata_note:
                row["metadata_note"] = safety.metadata_note
        dish_rows.append(row)

    total = len(dish_rows)
    safe_offset = max(0, offset)
    safe_limit = max(1, min(limit, 100))
    page = dish_rows[safe_offset : safe_offset + safe_limit]

    eta = calculate_eta(
        prep_minutes=median_prep_minutes([d.prep_minutes for d in all_matching], default=18),
        restaurant_lat=restaurant.lat,
        restaurant_lng=restaurant.lng,
        restaurant_city=restaurant.city,
        user_lat=user.lat if user else None,
        user_lng=user.lng if user else None,
        user_city=user.city if user else None,
    )

    return {
        "restaurant": {
            "restaurant_id": restaurant.id,
            "name": restaurant.name,
            "city": restaurant.city,
            "cuisine": restaurant.cuisine,
            "rating": restaurant.rating,
            "is_open": restaurant.is_open,
            "open_hours": restaurant.open_hours,
            "price_band": restaurant.price_band,
            "eta_minutes": eta.eta_minutes,
            **serialize_untrusted_restaurant_description(restaurant),
        },
        "total": total,
        "limit": safe_limit,
        "offset": safe_offset,
        "dishes": page,
    }
