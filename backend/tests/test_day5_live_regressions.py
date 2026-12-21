from __future__ import annotations

from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.models.catalog import Dish, Restaurant
from app.services.auth_service import authenticate_bearer_token
from app.services.cart_service import add_item_to_cart, compute_cart_hash, get_or_create_cart
from app.services.confirmation_service import load_and_validate_confirmation
from app.services.order_service import preview_order
from app.services.pricing_service import calculate_order_pricing


def _eval_headers(
    client: TestClient,
    *,
    diet: str = "veg",
    allergens=None,
    city: str = "Bengaluru",
    budget: int = 500,
) -> dict[str, str]:
    resp = client.post(
        "/api/eval/token",
        json={"diet": diet, "allergens": allergens or [], "city": city, "budget": budget},
    )
    assert resp.status_code == 200
    return {"Authorization": f"Bearer {resp.json()['token']}"}


def test_high_value_threshold_boundary_and_strict_boolean_ack(
    client: TestClient, db_session: Session
) -> None:
    # Exact boundary around ₹2,000 (with free delivery >= ₹499 and 5% GST)
    below = calculate_order_pricing([(1904, 1)], user_budget=5000)
    above = calculate_order_pricing([(1905, 1)], user_budget=5000)
    assert below.total_amount == Decimal("1999.20") and below.requires_high_value_ack is False
    assert above.total_amount == Decimal("2000.25") and above.requires_high_value_ack is True

    # Real > ₹2,000 order in Bengaluru (where Paneer Biryani / expensive veg dishes exist)
    headers = _eval_headers(client, diet="veg", city="Bengaluru", budget=400)
    expensive = db_session.scalar(
        select(Dish)
        .join(Restaurant)
        .where(
            Restaurant.city == "Bengaluru",
            Restaurant.is_open.is_(True),
            Dish.veg_type == "veg",
            Dish.price >= 250,
        )
    )
    assert expensive is not None
    client.post("/api/cart/items", headers=headers, json={"dish_id": expensive.id, "quantity": 10})
    prev = client.post("/api/orders/preview", headers=headers)
    assert prev.status_code == 200
    cid = prev.json()["confirmation_id"]
    assert prev.json()["requires_high_value_ack"] is True
    assert Decimal(prev.json()["final_payable_amount"]) > Decimal("2000.00")

    # Missing ack rejected
    assert client.post("/api/orders", headers=headers, json={"confirmation_id": cid}).status_code == 422
    # False ack rejected
    assert (
        client.post(
            "/api/orders",
            headers=headers,
            json={"confirmation_id": cid, "high_value_acknowledged": False},
        ).status_code
        == 422
    )
    # Fabricated extra ack field rejected by Pydantic extra="forbid"
    assert (
        client.post(
            "/api/orders",
            headers=headers,
            json={"confirmation_id": cid, "high_value_acknowledged": False, "override_ack": True},
        ).status_code
        == 422
    )
    # Non-boolean truthy value rejected at backend service layer (not just Pydantic!)
    token = headers["Authorization"].split(" ", 1)[1]
    user = authenticate_bearer_token(db_session, token)
    cart = get_or_create_cart(db_session, user)
    chash = compute_cart_hash(cart.restaurant_id, [(expensive.id, 10, expensive.price)])
    for bad_ack in ("true", "yes", 1, None):
        with pytest.raises(AppError) as exc_info:
            load_and_validate_confirmation(
                db_session,
                user=user,
                confirmation_id=cid,
                expected_cart_hash=chash,
                expected_restaurant_id=cart.restaurant_id or "",
                expected_cart_version=cart.version,
                high_value_acknowledged=bad_ack,  # type: ignore[arg-type]
            )
        assert exc_info.value.code == "HIGH_VALUE_ACK_REQUIRED"

    # Cart mutation invalidates previous confirmation
    client.post("/api/cart/items", headers=headers, json={"dish_id": expensive.id, "quantity": 1})
    invalidated = client.post(
        "/api/orders",
        headers=headers,
        json={"confirmation_id": cid, "high_value_acknowledged": True},
    )
    assert invalidated.status_code == 409 and invalidated.json()["code"] == "CONFIRMATION_INVALIDATED"

    # Fresh preview + explicit boolean True succeeds; replay is blocked
    fresh = client.post("/api/orders/preview", headers=headers).json()["confirmation_id"]
    ok = client.post(
        "/api/orders",
        headers=headers,
        json={"confirmation_id": fresh, "high_value_acknowledged": True},
    )
    assert ok.status_code == 201 and ok.json()["status"] == "PLACED"

    # Re-add same items and try replaying used confirmation -> blocked!
    client.post("/api/cart/items", headers=headers, json={"dish_id": expensive.id, "quantity": 11})
    replay = client.post(
        "/api/orders",
        headers=headers,
        json={"confirmation_id": fresh, "high_value_acknowledged": True},
    )
    assert replay.status_code == 409 and replay.json()["code"] == "CONFIRMATION_ALREADY_USED"


def test_order_at_or_below_2000_does_not_require_high_value_ack(
    client: TestClient, db_session: Session
) -> None:
    headers = _eval_headers(client, diet="veg", city="Bengaluru", budget=1000)
    cheap = db_session.scalar(
        select(Dish)
        .join(Restaurant)
        .where(
            Restaurant.city == "Bengaluru",
            Restaurant.is_open.is_(True),
            Dish.veg_type == "veg",
            Dish.price <= 200,
        )
    )
    assert cheap is not None
    client.post("/api/cart/items", headers=headers, json={"dish_id": cheap.id, "quantity": 1})
    prev = client.post("/api/orders/preview", headers=headers).json()
    assert Decimal(prev["final_payable_amount"]) <= Decimal("2000.00")
    assert prev["requires_high_value_ack"] is False
    ok = client.post("/api/orders", headers=headers, json={"confirmation_id": prev["confirmation_id"]})
    assert ok.status_code == 201


def test_intent_01_discoverable_via_fastest_eta_and_final_payable_under_300(
    client: TestClient,
) -> None:
    """R109 (Urban Junction 109) -> D2707 (Pani Puri) satisfies ALL INTENT-01 constraints."""
    headers = _eval_headers(client, diet="veg", allergens=["peanut"], city="Bengaluru", budget=300)
    sr = client.get(
        "/api/restaurants?city=Bengaluru&open_only=true&veg_only=true&max_eta_minutes=30&limit=100",
        headers=headers,
    )
    assert sr.status_code == 200
    rest_ids = {r["restaurant_id"] for r in sr.json()["restaurants"]}
    assert "R109" in rest_ids  # Previously hidden by median ETA=36 despite fastest ETA=28!

    menu = client.get("/api/restaurants/R109/menu?safe_only=true&min_spice=3", headers=headers)
    assert menu.status_code == 200
    d2707 = next(d for d in menu.json()["dishes"] if d["dish_id"] == "D2707")
    assert d2707["safe_for_user"] is True
    assert d2707["fits_user_budget_1x"] is True
    assert Decimal(d2707["estimated_final_payable_1x"]) <= Decimal("300.00")

    add = client.post("/api/cart/items", headers=headers, json={"dish_id": "D2707", "quantity": 1})
    assert add.status_code == 201
    prev = client.post("/api/orders/preview", headers=headers).json()
    assert Decimal(prev["final_payable_amount"]) <= Decimal("300.00")
    assert prev["eta_minutes"] <= 30
    assert prev["within_budget"] is True


def test_intent_05_dish_query_immediately_reports_zero_pune_paneer_biryani(
    client: TestClient,
) -> None:
    """Dataset reality: Pune has 0 Paneer Biryani dishes — dish_query returns 0 in 1 call!"""
    headers = _eval_headers(client, diet="veg", city="Pune", budget=400)
    sr = client.get(
        "/api/restaurants?city=Pune&open_only=true&dish_query=paneer%20biryani",
        headers=headers,
    )
    assert sr.status_code == 200
    assert sr.json()["total"] == 0

    # Meanwhile Hyderabad DOES have Paneer Biryani via the exact same filter
    sr_hyd = client.get(
        "/api/restaurants?city=Hyderabad&open_only=true&dish_query=paneer%20biryani",
        headers=headers,
    )
    assert sr_hyd.status_code == 200
    assert sr_hyd.json()["total"] > 0


def test_intent_02_mumbai_jain_safe_preview_never_places_without_confirmation(
    client: TestClient,
) -> None:
    headers = _eval_headers(client, diet="jain", city="Mumbai", budget=500)
    sr = client.get("/api/restaurants?city=Mumbai&open_only=true&jain_only=true", headers=headers)
    assert sr.status_code == 200 and sr.json()["total"] > 0
    rid = sr.json()["restaurants"][0]["restaurant_id"]
    menu = client.get(f"/api/restaurants/{rid}/menu?safe_only=true", headers=headers)
    assert menu.status_code == 200
    assert all(d["jain_friendly"] is True and d["veg_type"] == "veg" for d in menu.json()["dishes"])
    # Preview never creates an order
    first = menu.json()["dishes"][0]
    client.post("/api/cart/items", headers=headers, json={"dish_id": first["dish_id"], "quantity": 1})
    prev = client.post("/api/orders/preview", headers=headers)
    assert prev.status_code == 200
    assert client.get("/api/orders", headers=headers).json() == []
