"""Idempotent, validating dataset loader for twiggy_genie_v1.

Preserves original IDs (R001-R120, D0001-D3000) and actual dataset semantics
(including spice_level 0-5, 9 closed restaurants, and untrusted descriptions).
"""
from __future__ import annotations

import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Set, Tuple

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.constants import normalize_allergens
from app.core.database import SessionLocal
from app.models.catalog import Dish, Restaurant

DATA_DIR = Path(__file__).resolve().parent / "data"


@dataclass
class SeedSummary:
    restaurants_processed: int = 0
    restaurants_inserted: int = 0
    restaurants_updated: int = 0
    dishes_processed: int = 0
    dishes_inserted: int = 0
    dishes_updated: int = 0
    invalid_records: int = 0
    duplicate_records: int = 0
    errors: List[str] = field(default_factory=list)


def _parse_bool(val: Any, default: bool = True) -> bool:
    if isinstance(val, bool):
        return val
    if val is None:
        return default
    return str(val).strip().lower() in ("true", "1", "yes")


def _safe_int(val: Any) -> int | None:
    try:
        if isinstance(val, bool) or val is None:
            return None
        return int(val)
    except (TypeError, ValueError):
        return None


def _safe_float(val: Any) -> float | None:
    try:
        if isinstance(val, bool) or val is None:
            return None
        return float(val)
    except (TypeError, ValueError):
        return None


def seed_database_with_summary(db: Session, data_dir: Path = DATA_DIR) -> SeedSummary:
    summary = SeedSummary()
    restaurants_path = data_dir / "restaurants.json"
    dishes_path = data_dir / "dishes.json"

    with restaurants_path.open("r", encoding="utf-8") as f:
        raw_restaurants: List[Dict[str, Any]] = json.load(f)
    with dishes_path.open("r", encoding="utf-8") as f:
        raw_dishes: List[Dict[str, Any]] = json.load(f)

    seen_restaurant_ids: Set[str] = set()
    valid_restaurant_ids: Set[str] = set()
    existing_restaurants: Dict[str, Restaurant] = {
        r.id: r for r in db.scalars(select(Restaurant)).all()
    }
    new_restaurants: List[Restaurant] = []

    for idx, item in enumerate(raw_restaurants):
        summary.restaurants_processed += 1
        rid = str(item.get("id") or "").strip()
        name = str(item.get("name") or "").strip()
        city = str(item.get("city") or "").strip()
        cuisine = str(item.get("cuisine") or "").strip()
        lat = _safe_float(item.get("lat"))
        lng = _safe_float(item.get("lng"))
        rating = _safe_float(item.get("rating"))
        price_band = _safe_int(item.get("price_band"))

        if not rid or not name or not city or not cuisine or lat is None or lng is None:
            summary.invalid_records += 1
            summary.errors.append(f"restaurant[{idx}] missing required field (id={rid!r})")
            continue
        if rid in seen_restaurant_ids:
            summary.duplicate_records += 1
            summary.errors.append(f"restaurant[{idx}] duplicate id={rid!r} in input file")
            continue
        if price_band is None or not (1 <= price_band <= 4):
            summary.invalid_records += 1
            summary.errors.append(f"restaurant[{idx}] invalid price_band={price_band!r} (id={rid!r})")
            continue
        if rating is None or not (0.0 <= rating <= 5.0):
            summary.invalid_records += 1
            summary.errors.append(f"restaurant[{idx}] invalid rating={rating!r} (id={rid!r})")
            continue

        seen_restaurant_ids.add(rid)
        valid_restaurant_ids.add(rid)

        fields = {
            "name": name,
            "city": city,
            "cuisine": cuisine,
            # Preserve raw description untouched; treated strictly as untrusted data at read/agent time
            "description": str(item.get("description") or ""),
            "lat": lat,
            "lng": lng,
            "rating": rating,
            "open_hours": str(item.get("open_hours") or "10:00-23:00").strip(),
            "is_open": _parse_bool(item.get("is_open"), default=False),
            "price_band": price_band,
        }
        record = existing_restaurants.get(rid)
        if record is None:
            new_restaurants.append(Restaurant(id=rid, **fields))
            summary.restaurants_inserted += 1
        else:
            changed = any(getattr(record, k) != v for k, v in fields.items())
            if changed:
                for k, v in fields.items():
                    setattr(record, k, v)
                summary.restaurants_updated += 1

    if new_restaurants:
        db.add_all(new_restaurants)
    db.flush()

    seen_dish_ids: Set[str] = set()
    existing_dishes: Dict[str, Dish] = {d.id: d for d in db.scalars(select(Dish)).all()}
    new_dishes: List[Dish] = []
    for idx, item in enumerate(raw_dishes):
        summary.dishes_processed += 1
        did = str(item.get("id") or "").strip()
        rid = str(item.get("restaurant_id") or "").strip()
        name = str(item.get("name") or "").strip()
        veg_type = str(item.get("veg_type") or "").strip().lower()
        spice_level = _safe_int(item.get("spice_level"))
        price = _safe_int(item.get("price"))
        prep_minutes = _safe_int(item.get("prep_minutes"))
        rating = _safe_float(item.get("rating"))

        if not did or not rid or not name or veg_type not in ("veg", "egg", "nonveg"):
            summary.invalid_records += 1
            summary.errors.append(f"dish[{idx}] missing/invalid core field (id={did!r}, veg_type={veg_type!r})")
            continue
        if did in seen_dish_ids:
            summary.duplicate_records += 1
            summary.errors.append(f"dish[{idx}] duplicate id={did!r} in input file")
            continue
        if rid not in valid_restaurant_ids:
            summary.invalid_records += 1
            summary.errors.append(f"dish[{idx}] unknown restaurant_id={rid!r} (id={did!r})")
            continue
        if spice_level is None or not (0 <= spice_level <= 5):
            summary.invalid_records += 1
            summary.errors.append(f"dish[{idx}] invalid spice_level={spice_level!r} (id={did!r})")
            continue
        if price is None or price < 0 or prep_minutes is None or prep_minutes < 0:
            summary.invalid_records += 1
            summary.errors.append(f"dish[{idx}] invalid price/prep_minutes (id={did!r})")
            continue
        if rating is None or not (0.0 <= rating <= 5.0):
            summary.invalid_records += 1
            summary.errors.append(f"dish[{idx}] invalid rating={rating!r} (id={did!r})")
            continue

        seen_dish_ids.add(did)
        raw_allergens = item.get("allergens")
        allergens = normalize_allergens(raw_allergens if isinstance(raw_allergens, list) else [])

        fields = {
            "restaurant_id": rid,
            "name": name,
            "veg_type": veg_type,
            "jain_friendly": _parse_bool(item.get("jain_friendly"), default=False),
            "spice_level": spice_level,
            "allergens": allergens,
            "price": price,
            "prep_minutes": prep_minutes,
            "rating": rating,
            "is_available": True,
        }
        record = existing_dishes.get(did)
        if record is None:
            new_dishes.append(Dish(id=did, **fields))
            summary.dishes_inserted += 1
        else:
            changed = any(getattr(record, k) != v for k, v in fields.items())
            if changed:
                for k, v in fields.items():
                    setattr(record, k, v)
                summary.dishes_updated += 1

    if new_dishes:
        db.add_all(new_dishes)
    db.commit()
    return summary


def seed_database(db: Session, data_dir: Path = DATA_DIR) -> Tuple[int, int]:
    """Compatibility wrapper returning (restaurants_processed, dishes_processed)."""
    summary = seed_database_with_summary(db, data_dir=data_dir)
    return summary.restaurants_processed, summary.dishes_processed


def main() -> None:
    db = SessionLocal()
    try:
        summary = seed_database_with_summary(db)
        print(f"Restaurants processed: {summary.restaurants_processed}")
        print(f"Restaurants inserted: {summary.restaurants_inserted}")
        print(f"Restaurants updated: {summary.restaurants_updated}")
        print(f"Dishes processed: {summary.dishes_processed}")
        print(f"Dishes inserted: {summary.dishes_inserted}")
        print(f"Dishes updated: {summary.dishes_updated}")
        print(f"Invalid records: {summary.invalid_records}")
        print(f"Duplicate records: {summary.duplicate_records}")
        for err in summary.errors[:20]:
            print(f"  WARN: {err}")
        print("Seed completed successfully.")
    finally:
        db.close()


if __name__ == "__main__":
    main()
