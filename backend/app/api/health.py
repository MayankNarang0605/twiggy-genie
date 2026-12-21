from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.models.catalog import Dish, Restaurant
from app.schemas.common import HealthResponse

router = APIRouter(prefix="/api", tags=["health"])


@router.get("/health", response_model=HealthResponse)
def health_check(db: Session = Depends(get_db)) -> HealthResponse:
    restaurants_count = db.scalar(select(func.count(Restaurant.id))) or 0
    dishes_count = db.scalar(select(func.count(Dish.id))) or 0
    return HealthResponse(
        status="ok",
        service="twiggy-genie-api",
        restaurants_count=int(restaurants_count),
        dishes_count=int(dishes_count),
    )
