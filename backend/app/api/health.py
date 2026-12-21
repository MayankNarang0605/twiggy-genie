from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.models.catalog import Dish, Restaurant
from app.schemas.common import HealthResponse

router = APIRouter(tags=["health"])


def _build_health(db: Session) -> HealthResponse:
    restaurants_count = db.scalar(select(func.count(Restaurant.id))) or 0
    dishes_count = db.scalar(select(func.count(Dish.id))) or 0
    return HealthResponse(
        status="ok",
        service="twiggy-genie-api",
        restaurants_count=int(restaurants_count),
        dishes_count=int(dishes_count),
    )


@router.get("/health", response_model=HealthResponse)
def health_root(db: Session = Depends(get_db)) -> HealthResponse:
    return _build_health(db)


@router.get("/api/health", response_model=HealthResponse)
def health_api(db: Session = Depends(get_db)) -> HealthResponse:
    return _build_health(db)
