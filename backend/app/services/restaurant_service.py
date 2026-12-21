from __future__ import annotations

from collections import defaultdict
from typing import Any, Dict, List, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.constants import normalize_city
from app.core.errors import NotFoundError
from app.models.catalog import Dish, Restaurant
from app.models.user import User
from app.services.eta_service import calculate_eta, median_prep_minutes
from app.services.guardrails import (
    evaluate_dish_for_user,
    serialize_untrusted_restaurant_description,
)
from app.services.pricing_service import calculate_order_pricing


def _serialize_restaurant(
    restaurant: Restaurant,
    dishes: List[Dish],
    *,
    user: Optional[User] = None,
) -> Dict[str, Any]:
    available_dishes = [d for d in dishes if d.is_available]
    prep_values = [d.prep_minutes for d in available_dishes]
    prep_est = median_prep_minutes(prep_values, default=18)
    min_prep = min(prep_values) if prep_values else 18

    eta = calculate_eta(
        prep_minutes=prep_est,
        restaurant_lat=restaurant.lat,
        restaurant_lng=restaurant.lng,
        restaurant_city=restaurant.city,
        user_lat=user.lat if user else None,
        user_lng=user.lng if user else None,
        user_city=user.city if user else None,
    )
    fastest_eta = calculate_eta(
        prep_minutes=min_prep,
        restaurant_lat=restaurant.lat,
        restaurant_lng=restaurant.lng,
        restaurant_city=restaurant.city,
        user_lat=user.lat if user else None,
        user_lng=user.lng if user else None,
        user_city=user.city if user else None,
    )

    veg_count = sum(1 for d in available_dishes if d.veg_type == "veg")
    jain_count = sum(
        1 for d in available_dishes if d.veg_type == "veg" and d.jain_friendly is True
    )
    egg_count = sum(1 for d in available_dishes if d.veg_type == "egg")
    nonveg_count = sum(1 for d in available_dishes if d.veg_type == "nonveg")
    min_price = min((d.price for d in available_dishes), default=None)
    max_price = max((d.price for d in available_dishes), default=None)
    min_final_payable = (
        str(calculate_order_pricing([(min_price, 1)]).total_amount)
        if min_price is not None
        else None
    )
    safe_for_user_count = (
        sum(
            1
            for d in available_dishes
            if evaluate_dish_for_user(user=user, dish=d, restaurant=restaurant).allowed
        )
        if (user is not None and restaurant.is_open)
        else 0
    )

    untrusted_desc = serialize_untrusted_restaurant_description(restaurant)
    return {
        "restaurant_id": restaurant.id,
        "name": restaurant.name,
        "city": restaurant.city,
        "cuisine": restaurant.cuisine,
        "rating": restaurant.rating,
        "price_band": restaurant.price_band,
        "open_hours": restaurant.open_hours,
        "is_open": restaurant.is_open,
        "eta_minutes": eta.eta_minutes,
        "fastest_eta_minutes": fastest_eta.eta_minutes,
        "estimated_prep_minutes": eta.prep_minutes,
        "estimated_travel_minutes": eta.travel_minutes,
        "distance_km": eta.distance_km,
        "distance_source": eta.distance_source,
        "eta_methodology": eta.methodology,
        "min_dish_price": min_price,
        "min_final_payable_1x": min_final_payable,
        "max_dish_price": max_price,
        "dietary_summary": {
            "veg_dishes": veg_count,
            "jain_friendly_dishes": jain_count,
            "egg_dishes": egg_count,
            "nonveg_dishes": nonveg_count,
            "safe_dishes_for_user": safe_for_user_count if user is not None else None,
        },
        **untrusted_desc,
    }


def search_restaurants(
    db: Session,
    *,
    user: Optional[User] = None,
    city: Optional[str] = None,
    cuisine: Optional[str] = None,
    veg_only: bool = False,
    jain_only: bool = False,
    max_price: Optional[int] = None,
    max_price_band: Optional[int] = None,
    min_rating: Optional[float] = None,
    max_eta_minutes: Optional[int] = None,
    open_only: bool = False,
    query: Optional[str] = None,
    dish_query: Optional[str] = None,
    limit: int = 20,
    offset: int = 0,
) -> Dict[str, Any]:
    stmt = select(Restaurant)

    effective_city = normalize_city(city) if city else None
    if effective_city:
        stmt = stmt.where(func.lower(Restaurant.city) == effective_city.lower())
    if cuisine and cuisine.strip():
        stmt = stmt.where(func.lower(Restaurant.cuisine) == cuisine.strip().lower())
    if max_price_band is not None:
        stmt = stmt.where(Restaurant.price_band <= max_price_band)
    if min_rating is not None:
        stmt = stmt.where(Restaurant.rating >= min_rating)
    if open_only:
        stmt = stmt.where(Restaurant.is_open.is_(True))
    if query and query.strip():
        needle = f"%{query.strip().lower()}%"
        stmt = stmt.where(
            func.lower(Restaurant.name).like(needle)
            | func.lower(Restaurant.cuisine).like(needle)
        )

    stmt = stmt.order_by(Restaurant.is_open.desc(), Restaurant.rating.desc(), Restaurant.id.asc())
    restaurants = list(db.scalars(stmt).all())

    if not restaurants:
        return {"total": 0, "limit": limit, "offset": offset, "restaurants": []}

    # Single bulk dish fetch (no N+1!)
    restaurant_ids = [r.id for r in restaurants]
    all_dishes = list(
        db.scalars(select(Dish).where(Dish.restaurant_id.in_(restaurant_ids))).all()
    )
    dishes_by_rest: Dict[str, List[Dish]] = defaultdict(list)
    for d in all_dishes:
        dishes_by_rest[d.restaurant_id].append(d)

    results: List[Dict[str, Any]] = []
    dish_needle = dish_query.strip().lower() if dish_query and dish_query.strip() else None
    for r in restaurants:
        r_dishes = dishes_by_rest.get(r.id, [])
        available = [d for d in r_dishes if d.is_available]

        if dish_needle and not any(dish_needle in d.name.lower() for d in available):
            continue
        if veg_only and not any(d.veg_type == "veg" for d in available):
            continue
        if jain_only and not any(
            d.veg_type == "veg" and d.jain_friendly is True for d in available
        ):
            continue
        if max_price is not None and not any(d.price <= max_price for d in available):
            continue

        serialized = _serialize_restaurant(r, r_dishes, user=user)
        # Filter against fastest_eta_minutes so restaurants with fast dishes (e.g. R109 D2707 @ 30m) remain discoverable
        if max_eta_minutes is not None and serialized["fastest_eta_minutes"] > max_eta_minutes:
            continue
        results.append(serialized)

    total = len(results)
    safe_offset = max(0, offset)
    safe_limit = max(1, min(limit, 100))
    page = results[safe_offset : safe_offset + safe_limit]
    return {"total": total, "limit": safe_limit, "offset": safe_offset, "restaurants": page}


def get_restaurant_detail(
    db: Session,
    restaurant_id: str,
    *,
    user: Optional[User] = None,
) -> Dict[str, Any]:
    restaurant = db.get(Restaurant, restaurant_id.strip())
    if restaurant is None:
        raise NotFoundError(
            f"Restaurant '{restaurant_id}' not found.", code="RESTAURANT_NOT_FOUND"
        )
    dishes = list(db.scalars(select(Dish).where(Dish.restaurant_id == restaurant.id)).all())
    return _serialize_restaurant(restaurant, dishes, user=user)
