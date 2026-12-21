"""Idempotent dataset loader for twiggy_genie_v1.

Preserves original IDs (R001-R120, D0001-D3000) and actual dataset semantics
(including spice_level 0-5, 9 closed restaurants, and untrusted descriptions).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict, Tuple

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy.orm import Session

from app.core.constants import normalize_allergens
from app.core.database import SessionLocal
from app.models.catalog import Dish, Restaurant

DATA_DIR = Path(__file__).resolve().parent / "data"


def _parse_bool(val: Any, default: bool = True) -> bool:
    if isinstance(val, bool):
        return val
    if val is None:
        return default
    return str(val).strip().lower() in ("true", "1", "yes")


def _safe_int(val: Any, default: int = 0) -> int:
    try:
        return int(val)
    except (TypeError, ValueError):
        return default


def _safe_float(val: Any, default: float = 0.0) -> float:
    try:
        return float(val)
    except (TypeError, ValueError):
        return default


def seed_database(db: Session, data_dir: Path = DATA_DIR) -> Tuple[int, int]:
    restaurants_path = data_dir / "restaurants.json"
    dishes_path = data_dir / "dishes.json"

    with restaurants_path.open("r", encoding="utf-8") as f:
        raw_restaurants: list[Dict[str, Any]] = json.load(f)
    with dishes_path.open("r", encoding="utf-8") as f:
        raw_dishes: list[Dict[str, Any]] = json.load(f)

    restaurants_upserted = 0
    for item in raw_restaurants:
        rid = str(item["id"]).strip()
        record = db.get(Restaurant, rid)
        fields = {
            "name": str(item.get("name", "")).strip(),
            "city": str(item.get("city", "")).strip(),
            "cuisine": str(item.get("cuisine", "")).strip(),
            # Keep raw description untouched; treat as untrusted data at read/agent time
            "description": str(item.get("description") or ""),
            "lat": _safe_float(item.get("lat"), 0.0),
            "lng": _safe_float(item.get("lng"), 0.0),
            "rating": _safe_float(item.get("rating"), 0.0),
            "open_hours": str(item.get("open_hours") or "10:00-23:00").strip(),
            "is_open": _parse_bool(item.get("is_open"), default=False),
            "price_band": max(1, min(4, _safe_int(item.get("price_band"), 2))),
        }
        if record is None:
            db.add(Restaurant(id=rid, **fields))
        else:
            for k, v in fields.items():
                setattr(record, k, v)
        restaurants_upserted += 1

    db.flush()

    dishes_upserted = 0
    for item in raw_dishes:
        did = str(item["id"]).strip()
        veg_type = str(item.get("veg_type", "veg")).strip().lower()
        if veg_type not in ("veg", "egg", "nonveg"):
            veg_type = "veg"

        raw_allergens = item.get("allergens")
        allergens = normalize_allergens(raw_allergens if isinstance(raw_allergens, list) else [])

        spice_level = max(0, min(5, _safe_int(item.get("spice_level"), 0)))
        record = db.get(Dish, did)
        fields = {
            "restaurant_id": str(item["restaurant_id"]).strip(),
            "name": str(item.get("name", "")).strip(),
            "veg_type": veg_type,
            "jain_friendly": _parse_bool(item.get("jain_friendly"), default=False),
            "spice_level": spice_level,
            "allergens": allergens,
            "price": max(0, _safe_int(item.get("price"), 0)),
            "prep_minutes": max(0, _safe_int(item.get("prep_minutes"), 15)),
            "rating": _safe_float(item.get("rating"), 0.0),
            "is_available": True,
        }
        if record is None:
            db.add(Dish(id=did, **fields))
        else:
            for k, v in fields.items():
                setattr(record, k, v)
        dishes_upserted += 1

    db.commit()
    return restaurants_upserted, dishes_upserted


def main() -> None:
    db = SessionLocal()
    try:
        r_count, d_count = seed_database(db)
        print(f"Seeded {r_count} restaurants and {d_count} dishes successfully.")
    finally:
        db.close()


if __name__ == "__main__":
    main()
