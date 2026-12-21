from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import get_optional_user
from app.core.database import get_db
from app.models.user import User
from app.services.menu_service import get_menu
from app.services.restaurant_service import get_restaurant_detail, search_restaurants

router = APIRouter(prefix="/api/restaurants", tags=["restaurants & menus"])


@router.get("")
def list_restaurants(
    city: Optional[str] = Query(default=None),
    cuisine: Optional[str] = Query(default=None),
    veg_only: bool = Query(default=False),
    jain_only: bool = Query(default=False),
    max_price: Optional[int] = Query(default=None, ge=0),
    max_final_payable: Optional[int] = Query(default=None, ge=1),
    max_price_band: Optional[int] = Query(default=None, ge=1, le=4),
    min_rating: Optional[float] = Query(default=None, ge=0, le=5),
    max_eta_minutes: Optional[int] = Query(default=None, ge=1),
    min_spice: Optional[int] = Query(default=None, ge=0, le=5),
    open_only: bool = Query(default=False),
    only_with_eligible_dishes: bool = Query(default=False),
    q: Optional[str] = Query(default=None),
    dish_query: Optional[str] = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current_user: Optional[User] = Depends(get_optional_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    return search_restaurants(
        db,
        user=current_user,
        city=city,
        cuisine=cuisine,
        veg_only=veg_only,
        jain_only=jain_only,
        max_price=max_price,
        max_final_payable=max_final_payable,
        max_price_band=max_price_band,
        min_rating=min_rating,
        max_eta_minutes=max_eta_minutes,
        min_spice=min_spice,
        open_only=open_only,
        only_with_eligible_dishes=only_with_eligible_dishes,
        query=q,
        dish_query=dish_query,
        limit=limit,
        offset=offset,
    )


@router.get("/{restaurant_id}")
def get_restaurant(
    restaurant_id: str,
    current_user: Optional[User] = Depends(get_optional_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    return get_restaurant_detail(db, restaurant_id, user=current_user)


@router.get("/{restaurant_id}/menu")
def get_restaurant_menu(
    restaurant_id: str,
    veg_type: Optional[str] = Query(default=None),
    jain_only: bool = Query(default=False),
    min_spice: Optional[int] = Query(default=None, ge=0, le=5),
    max_spice: Optional[int] = Query(default=None, ge=0, le=5),
    max_price: Optional[int] = Query(default=None, ge=0),
    max_eta_minutes: Optional[int] = Query(default=None, ge=1, le=180),
    available_only: bool = Query(default=False),
    safe_only: bool = Query(default=False),
    q: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current_user: Optional[User] = Depends(get_optional_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    return get_menu(
        db,
        restaurant_id,
        user=current_user,
        veg_type=veg_type,
        jain_only=jain_only,
        min_spice=min_spice,
        max_spice=max_spice,
        max_price=max_price,
        max_eta_minutes=max_eta_minutes,
        available_only=available_only,
        safe_only=safe_only,
        query=q,
        limit=limit,
        offset=offset,
    )
