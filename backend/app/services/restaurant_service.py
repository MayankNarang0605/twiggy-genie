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
    veg_only: bool = False,
    jain_only: bool = False,
    max_price: Optional[int] = None,
    max_final_payable: Optional[int] = None,
    max_eta_minutes: Optional[int] = None,
    min_spice: Optional[int] = None,
    dish_needle: Optional[str] = None,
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
    max_price_val = max((d.price for d in available_dishes), default=None)
    min_final_payable = (
        str(calculate_order_pricing([(min_price, 1)]).total_amount)
        if min_price is not None
        else None
    )

    # Dish-level constraint eligibility evaluation (authoritative backend rules!)
    safe_for_user_count = 0
    eligible_dishes: List[tuple[Dish, int, str]] = []
    blockers: Dict[str, int] = defaultdict(int)
    for d in available_dishes:
        if not restaurant.is_open:
            blockers["restaurant_closed"] += 1
            continue
        if dish_needle and dish_needle not in d.name.lower():
            continue
        if user is not None:
            safety = evaluate_dish_for_user(user=user, dish=d, restaurant=restaurant)
            if not safety.allowed:
                blockers["diet_or_allergen"] += 1
                continue
            safe_for_user_count += 1
        if veg_only and d.veg_type != "veg":
            blockers["diet_or_allergen"] += 1
            continue
        if jain_only and not (d.veg_type == "veg" and d.jain_friendly is True):
            blockers["jain_required"] += 1
            continue
        if min_spice is not None and d.spice_level < min_spice:
            blockers["spice"] += 1
            continue
        if max_price is not None and d.price > max_price:
            blockers["price"] += 1
            continue
        d_eta = calculate_eta(
            prep_minutes=d.prep_minutes,
            restaurant_lat=restaurant.lat,
            restaurant_lng=restaurant.lng,
            restaurant_city=restaurant.city,
            user_lat=user.lat if user else None,
            user_lng=user.lng if user else None,
            user_city=user.city if user else None,
        )
        if max_eta_minutes is not None and d_eta.eta_minutes > max_eta_minutes:
            blockers["eta"] += 1
            continue
        d_final = calculate_order_pricing([(d.price, 1)]).total_amount
        if max_final_payable is not None and d_final > max_final_payable:
            blockers["final_payable"] += 1
            continue
        eligible_dishes.append((d, d_eta.eta_minutes, str(d_final)))

    eligible_count = len(eligible_dishes)
    fastest_eligible_eta = (
        min(item[1] for item in eligible_dishes) if eligible_dishes else None
    )
    min_eligible_final = (
        str(min(float(item[2]) for item in eligible_dishes))
        if eligible_dishes
        else None
    )
    if min_eligible_final is not None:
        min_eligible_final = str(
            min(
                calculate_order_pricing([(item[0].price, 1)]).total_amount
                for item in eligible_dishes
            )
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
        "max_dish_price": max_price_val,
        "has_eligible_dish": eligible_count > 0,
        "eligible_dish_count": eligible_count,
        "fastest_eligible_eta_minutes": fastest_eligible_eta,
        "min_eligible_final_payable_1x": min_eligible_final,
        "constraint_blockers": dict(blockers) if blockers else {},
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
    max_final_payable: Optional[int] = None,
    max_price_band: Optional[int] = None,
    min_rating: Optional[float] = None,
    max_eta_minutes: Optional[int] = None,
    min_spice: Optional[int] = None,
    open_only: bool = False,
    only_with_eligible_dishes: bool = False,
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
        return {
            "total": 0,
            "limit": limit,
            "offset": offset,
            "restaurants": [],
            "search_diagnostics": {
                "restaurants_evaluated": 0,
                "eligible_restaurants": 0,
                "zero_eligible_dishes": True,
                "blocking_reasons_summary": {},
                "complete_scan": True,
            },
        }

    # Single bulk dish fetch (no N+1!)
    restaurant_ids = [r.id for r in restaurants]
    all_dishes = list(
        db.scalars(select(Dish).where(Dish.restaurant_id.in_(restaurant_ids))).all()
    )
    dishes_by_rest: Dict[str, List[Dish]] = defaultdict(list)
    for d in all_dishes:
        dishes_by_rest[d.restaurant_id].append(d)

    results: List[Dict[str, Any]] = []
    agg_blockers: Dict[str, int] = defaultdict(int)
    eligible_restaurants = 0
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

        serialized = _serialize_restaurant(
            r,
            r_dishes,
            user=user,
            veg_only=veg_only,
            jain_only=jain_only,
            max_price=max_price,
            max_final_payable=max_final_payable,
            max_eta_minutes=max_eta_minutes,
            min_spice=min_spice,
            dish_needle=dish_needle,
        )
        # Filter against fastest_eta_minutes so restaurants with fast dishes remain discoverable
        if max_eta_minutes is not None and serialized["fastest_eta_minutes"] > max_eta_minutes:
            agg_blockers["eta"] += 1
            continue
        for k, v in serialized["constraint_blockers"].items():
            agg_blockers[k] += v
        if serialized["has_eligible_dish"]:
            eligible_restaurants += 1
        elif only_with_eligible_dishes:
            continue
        results.append(serialized)

    # Constraint-aware ranking: fully compliant restaurants ALWAYS come first!
    results.sort(
        key=lambda row: (
            row["has_eligible_dish"],
            row["is_open"],
            row["eligible_dish_count"],
            row["rating"],
        ),
        reverse=True,
    )

    total = len(results)
    safe_offset = max(0, offset)
    safe_limit = max(1, min(limit, 100))
    page = results[safe_offset : safe_offset + safe_limit]
    return {
        "total": total,
        "limit": safe_limit,
        "offset": safe_offset,
        "restaurants": page,
        "search_diagnostics": {
            "restaurants_evaluated": len(restaurants),
            "eligible_restaurants": eligible_restaurants,
            "zero_eligible_dishes": eligible_restaurants == 0,
            "blocking_reasons_summary": dict(agg_blockers),
            "complete_scan": (safe_offset + len(page)) >= total,
        },
    }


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
