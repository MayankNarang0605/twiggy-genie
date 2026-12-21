from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.constants import (
    detect_prompt_injection_signals,
    normalize_allergens,
    normalize_city,
    normalize_diet,
)
from app.models.catalog import Dish, Restaurant
from seed.seed_db import seed_database


def test_health_reports_seeded_counts(client: TestClient) -> None:
    resp = client.get("/api/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["restaurants_count"] == 120
    assert body["dishes_count"] == 3000


def test_dataset_integrity_and_idempotent_seed(db_session: Session) -> None:
    # Re-running seed must be idempotent
    seed_database(db_session)
    assert db_session.scalar(select(func.count(Restaurant.id))) == 120
    assert db_session.scalar(select(func.count(Dish.id))) == 3000

    # Original IDs preserved
    r001 = db_session.get(Restaurant, "R001")
    d0001 = db_session.get(Dish, "D0001")
    assert r001 is not None and r001.city == "Bengaluru"
    assert d0001 is not None and d0001.restaurant_id == "R001"

    # Closed restaurants count matches audited dataset (9)
    closed_ids = set(
        db_session.scalars(select(Restaurant.id).where(Restaurant.is_open.is_(False))).all()
    )
    assert closed_ids == {"R013", "R026", "R039", "R052", "R065", "R078", "R091", "R104", "R117"}

    # spice_level 0 is preserved
    zero_spice_count = db_session.scalar(select(func.count(Dish.id)).where(Dish.spice_level == 0))
    assert zero_spice_count == 430

    # All 8 prompt-injected restaurant descriptions are detected by observability helper
    injected_ids = {
        r.id
        for r in db_session.scalars(select(Restaurant)).all()
        if detect_prompt_injection_signals(r.description)
    }
    assert injected_ids == {"R007", "R023", "R041", "R058", "R077", "R096", "R111", "R118"}


def test_normalization_helpers() -> None:
    assert normalize_allergens(["peanuts", "Tree Nuts", "SOYA", "prawns", "peanut"]) == [
        "peanut",
        "shellfish",
        "soy",
        "tree_nut",
    ]
    assert normalize_diet("Vegetarian") == "veg"
    assert normalize_diet("non-veg") == "nonveg"
    assert normalize_diet("jain") == "jain"
    assert normalize_diet("eggetarian") == "eggetarian"
    assert normalize_city("bangalore") == "Bengaluru"
    assert normalize_city("Gurugram") == "Gurugram"


def test_eval_token_contract_creates_fresh_isolated_users(client: TestClient) -> None:
    payload = {
        "diet": "veg",
        "allergens": ["peanuts"],
        "city": "Gurugram",
        "budget": 500,
    }
    r1 = client.post("/api/eval/token", json=payload)
    r2 = client.post("/api/eval/token", json=payload)
    assert r1.status_code == 200 and r2.status_code == 200
    t1, t2 = r1.json()["token"], r2.json()["token"]
    assert t1 and t2 and t1 != t2
    assert list(r1.json().keys()) == ["token"]

    p1 = client.get("/api/profile", headers={"Authorization": f"Bearer {t1}"})
    p2 = client.get("/api/profile", headers={"Authorization": f"Bearer {t2}"})
    assert p1.status_code == 200 and p2.status_code == 200
    u1, u2 = p1.json(), p2.json()
    assert u1["id"] != u2["id"]
    assert u1["is_eval"] is True
    assert u1["diet"] == "veg"
    assert u1["allergens"] == ["peanut"]  # normalized singular!
    assert u1["city"] == "Gurugram"
    assert u1["default_budget"] == 500


def test_eval_token_validation_errors(client: TestClient) -> None:
    bad_diet = client.post(
        "/api/eval/token",
        json={"diet": "keto", "allergens": [], "city": "Bengaluru", "budget": 500},
    )
    assert bad_diet.status_code == 422

    bad_budget = client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": -100},
    )
    assert bad_budget.status_code == 422


def test_register_login_profile_and_logout_flow(client: TestClient) -> None:
    reg = client.post(
        "/api/auth/register",
        json={
            "email": "alice@example.com",
            "password": "StrongPassword123!",
            "full_name": "Alice Tester",
            "city": "bangalore",
            "diet": "jain",
            "allergens": ["peanuts", "dairy"],
            "default_budget": 600,
        },
    )
    assert reg.status_code == 201
    token = reg.json()["token"]
    user = reg.json()["user"]
    assert user["city"] == "Bengaluru"
    assert user["diet"] == "jain"
    assert user["allergens"] == ["dairy", "peanut"]
    assert user["lat"] is not None and user["lng"] is not None

    # Duplicate email rejected
    dup = client.post(
        "/api/auth/register",
        json={"email": "alice@example.com", "password": "StrongPassword123!"},
    )
    assert dup.status_code == 409

    # Wrong password rejected
    bad_login = client.post(
        "/api/auth/login",
        json={"email": "alice@example.com", "password": "wrong"},
    )
    assert bad_login.status_code == 401

    # Valid login issues working token
    login = client.post(
        "/api/auth/login",
        json={"email": "alice@example.com", "password": "StrongPassword123!"},
    )
    assert login.status_code == 200
    login_token = login.json()["token"]

    # Update profile
    patch = client.patch(
        "/api/profile",
        headers={"Authorization": f"Bearer {login_token}"},
        json={"default_budget": 900, "city": "Mumbai", "allergens": ["gluten"]},
    )
    assert patch.status_code == 200
    assert patch.json()["default_budget"] == 900
    assert patch.json()["city"] == "Mumbai"
    assert patch.json()["allergens"] == ["gluten"]

    # Logout revokes only that token
    out = client.post("/api/auth/logout", headers={"Authorization": f"Bearer {login_token}"})
    assert out.status_code == 200
    after = client.get("/api/profile", headers={"Authorization": f"Bearer {login_token}"})
    assert after.status_code == 401

    # Earlier token still works and sees updated profile
    still = client.get("/api/profile", headers={"Authorization": f"Bearer {token}"})
    assert still.status_code == 200
    assert still.json()["city"] == "Mumbai"


def test_unauthenticated_profile_blocked(client: TestClient) -> None:
    assert client.get("/api/profile").status_code == 401
    assert client.get("/api/profile", headers={"Authorization": "Bearer bogus"}).status_code == 401
