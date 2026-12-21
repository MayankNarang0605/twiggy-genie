"""Secret-safe live PostgreSQL (Neon) verification script for Twiggy Genie.

Checks connectivity, version, expected tables/FKs/unique constraints,
Alembic revision, catalog integrity, and transaction-wrapped User/Address/JWT flows.
NEVER prints passwords or full connection URLs.
"""
from __future__ import annotations

import secrets
import sys
import uuid
from pathlib import Path
from urllib.parse import urlparse

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import func, inspect, select, text

from app.core.config import get_settings
from app.core.database import SessionLocal, engine
from app.core.security import create_access_token, hash_password, hash_token
from app.models.address import Address
from app.models.catalog import Dish, Restaurant
from app.models.user import AuthToken, User
from app.services.auth_service import authenticate_bearer_token

EXPECTED_TABLES = {
    "alembic_version",
    "users",
    "addresses",
    "auth_tokens",
    "restaurants",
    "dishes",
    "carts",
    "cart_items",
    "order_confirmations",
    "orders",
    "order_items",
    "order_status_events",
    "conversations",
    "messages",
}


def _safe_target(url: str) -> str:
    parsed = urlparse(url)
    host = parsed.hostname or "(local)"
    db_name = (parsed.path or "").lstrip("/") or "(default)"
    return f"{parsed.scheme}://{host}/{db_name}"


def main() -> int:
    settings = get_settings()
    print(f"Target DB: {_safe_target(settings.database_url)}")
    if settings.is_sqlite:
        print("ERROR: DATABASE_URL points to SQLite, not PostgreSQL. Configure Neon in backend/.env.")
        return 1

    with engine.connect() as conn:
        pg_version = conn.execute(text("SELECT version()")).scalar_one()
        current_db = conn.execute(text("SELECT current_database()")).scalar_one()
        current_user = conn.execute(text("SELECT current_user")).scalar_one()
        print(f"PostgreSQL version: {pg_version}")
        print(f"Database name: {current_db}")
        print(f"Database user: {current_user}")
        if "postgresql" not in pg_version.lower():
            print("ERROR: Connected server is not PostgreSQL.")
            return 1

        inspector = inspect(conn)
        tables = set(inspector.get_table_names())
        missing = sorted(EXPECTED_TABLES - tables)
        print(f"Tables found: {len(tables)} (missing expected: {missing})")
        if missing:
            print("ERROR: Missing expected tables. Run `alembic upgrade head`.")
            return 1

        dish_fks = inspector.get_foreign_keys("dishes")
        user_uniques = [idx["name"] for idx in inspector.get_indexes("users") if idx.get("unique")]
        print(f"dishes foreign keys: {[fk['referred_table'] for fk in dish_fks]}")
        print(f"users unique indexes: {user_uniques}")

        alembic_rev = conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one_or_none()
        print(f"Alembic current revision: {alembic_rev}")

    # Catalog & transactional auth smoke test (always rolled back!)
    db = SessionLocal()
    try:
        r_count = db.scalar(select(func.count(Restaurant.id))) or 0
        d_count = db.scalar(select(func.count(Dish.id))) or 0
        orphan_count = (
            db.scalar(
                select(func.count(Dish.id)).where(
                    ~Dish.restaurant_id.in_(select(Restaurant.id))
                )
            )
            or 0
        )
        r001 = db.get(Restaurant, "R001")
        d0001 = db.get(Dish, "D0001")
        print(f"Restaurants: {r_count} | Dishes: {d_count} | Orphan dishes: {orphan_count}")
        print(f"R001 present: {r001 is not None} | D0001 present: {d0001 is not None}")

        if r_count != 120 or d_count != 3000 or orphan_count != 0 or not r001 or not d0001:
            print("ERROR: Catalog verification failed.")
            return 1

        # Transaction-wrapped write test (rolled back so DB stays clean)
        tag = uuid.uuid4().hex[:10]
        user = User(
            email=f"pg-verify-{tag}@twiggy.local",
            password_hash=hash_password(secrets.token_urlsafe(16)),
            full_name="PG Verify Temp",
            is_eval=True,
            city="Bengaluru",
            address_text="Temp Verify Address",
            diet="veg",
            allergens=["peanut"],
            default_budget=500,
        )
        db.add(user)
        db.flush()

        addr = Address(
            user_id=user.id,
            label="Verify",
            address_line="Temp Verify Address",
            city="Bengaluru",
            is_default=True,
        )
        db.add(addr)

        jwt_token, _jti, expires_at = create_access_token(user_id=user.id, token_type="eval")
        db.add(
            AuthToken(
                user_id=user.id,
                token_hash=hash_token(jwt_token),
                label="eval",
                expires_at=expires_at,
            )
        )
        db.flush()

        resolved = authenticate_bearer_token(db, jwt_token)
        assert resolved.id == user.id
        print("User + Address + Eval JWT transaction test: PASS (rolled back cleanly)")
        db.rollback()
    finally:
        db.close()
        engine.dispose()

    print("PostgreSQL verification completed successfully.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
