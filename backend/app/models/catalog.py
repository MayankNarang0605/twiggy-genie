from __future__ import annotations

from typing import List

from sqlalchemy import Boolean, CheckConstraint, Float, ForeignKey, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class Restaurant(Base):
    __tablename__ = "restaurants"
    __table_args__ = (
        CheckConstraint("price_band >= 1 AND price_band <= 4", name="ck_restaurant_price_band"),
        CheckConstraint("rating >= 0 AND rating <= 5", name="ck_restaurant_rating"),
    )

    # Preserve exact dataset IDs: R001 to R120
    id: Mapped[str] = mapped_column(String(16), primary_key=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False, index=True)
    city: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    cuisine: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    lat: Mapped[float] = mapped_column(Float, nullable=False)
    lng: Mapped[float] = mapped_column(Float, nullable=False)
    rating: Mapped[float] = mapped_column(Float, nullable=False, index=True)
    open_hours: Mapped[str] = mapped_column(String(32), nullable=False, default="10:00-23:00")
    is_open: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)
    price_band: Mapped[int] = mapped_column(Integer, nullable=False, index=True)

    dishes: Mapped[List["Dish"]] = relationship(
        back_populates="restaurant", cascade="all, delete-orphan"
    )


class Dish(Base):
    __tablename__ = "dishes"
    __table_args__ = (
        # Verified in actual dataset: spice_level ranges from 0 to 5 (430 dishes have 0)
        CheckConstraint("spice_level >= 0 AND spice_level <= 5", name="ck_dish_spice_level"),
        CheckConstraint("price >= 0", name="ck_dish_price_nonneg"),
        CheckConstraint("prep_minutes >= 0", name="ck_dish_prep_nonneg"),
        CheckConstraint("rating >= 0 AND rating <= 5", name="ck_dish_rating"),
        CheckConstraint("veg_type IN ('veg', 'egg', 'nonveg')", name="ck_dish_veg_type"),
    )

    # Preserve exact dataset IDs: D0001 to D3000
    id: Mapped[str] = mapped_column(String(16), primary_key=True)
    restaurant_id: Mapped[str] = mapped_column(
        String(16), ForeignKey("restaurants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    veg_type: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    jain_friendly: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
    spice_level: Mapped[int] = mapped_column(Integer, nullable=False, default=0, index=True)
    allergens: Mapped[List[str]] = mapped_column(JSON, nullable=False, default=list)
    price: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    prep_minutes: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    rating: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    is_available: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)

    restaurant: Mapped["Restaurant"] = relationship(back_populates="dishes")
