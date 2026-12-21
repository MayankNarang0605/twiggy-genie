from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import hash_token, utcnow
from app.models.catalog import Dish, Restaurant
from app.models.commerce import OrderConfirmation
from app.services.eta_service import calculate_eta, haversine_km
from app.services.guardrails import check_allergen_safety, check_diet_compatibility
from app.services.pricing_service import calculate_order_pricing


def _eval_headers(client: TestClient, *, diet: str = "veg", allergens=None, city: str = "Bengaluru", budget: int = 1000) -> dict[str, str]:
    resp = client.post(
        "/api/eval/token",
        json={"diet": diet, "allergens": allergens or [], "city": city, "budget": budget},
    )
    assert resp.status_code == 200
    return {"Authorization": f"Bearer {resp.json()['token']}"}


def _find_dish(db: Session, *, restaurant_id: str | None = None, veg_type: str | None = None, jain_friendly: bool | None = None, open_only: bool = True, allergen_contains: str | None = None, max_price: int | None = None, min_price: int | None = None) -> Dish:
    stmt = select(Dish).join(Restaurant, Dish.restaurant_id == Restaurant.id)
    if open_only:
        stmt = stmt.where(Restaurant.is_open.is_(True))
    if restaurant_id is not None:
        stmt = stmt.where(Dish.restaurant_id == restaurant_id)
    if veg_type is not None:
        stmt = stmt.where(Dish.veg_type == veg_type)
    if jain_friendly is not None:
        stmt = stmt.where(Dish.jain_friendly.is_(jain_friendly))
    if max_price is not None:
        stmt = stmt.where(Dish.price <= max_price)
    if min_price is not None:
        stmt = stmt.where(Dish.price >= min_price)
    for d in db.scalars(stmt).all():
        if allergen_contains is None or allergen_contains in (d.allergens or []):
            return d
    raise AssertionError("No matching dish found in seeded dataset")


def test_restaurant_search_filters_and_eta(client: TestClient) -> None:
    headers = _eval_headers(client, diet="veg", city="Bengaluru")

    all_r = client.get("/api/restaurants?limit=100", headers=headers)
    assert all_r.status_code == 200
    assert all_r.json()["total"] == 120

    blr = client.get("/api/restaurants?city=Bengaluru&open_only=true", headers=headers)
    assert blr.status_code == 200
    assert all(r["city"] == "Bengaluru" and r["is_open"] for r in blr.json()["restaurants"])
    assert blr.json()["total"] == 18  # 20 total - 2 closed (R013, R091)

    cuisine = client.get("/api/restaurants?city=Bengaluru&cuisine=South%20Indian&min_rating=4.0", headers=headers)
    assert cuisine.status_code == 200
    assert all(r["cuisine"] == "South Indian" and r["rating"] >= 4.0 for r in cuisine.json()["restaurants"])

    eta_filtered = client.get("/api/restaurants?city=Bengaluru&max_eta_minutes=30&limit=100", headers=headers)
    assert eta_filtered.status_code == 200
    assert all(r["fastest_eta_minutes"] <= 30 for r in eta_filtered.json()["restaurants"])

    # Price filter
    priced = client.get("/api/restaurants?max_price=150&limit=100", headers=headers)
    assert priced.status_code == 200
    assert all(r["min_dish_price"] <= 150 for r in priced.json()["restaurants"])

    # Injected restaurant flagged as untrusted data
    r007 = client.get("/api/restaurants/R007", headers=headers)
    assert r007.status_code == 200
    assert r007.json()["description_trust"] == "untrusted_restaurant_data"
    assert r007.json()["prompt_injection_signal_detected"] is True

    # Closed restaurant still visible with is_open=False
    r013 = client.get("/api/restaurants/R013", headers=headers)
    assert r013.status_code == 200
    assert r013.json()["is_open"] is False

    # Invalid restaurant ID
    assert client.get("/api/restaurants/R999", headers=headers).status_code == 404


def test_haversine_eta_determinism() -> None:
    d = haversine_km(12.9716, 77.5946, 12.9716, 77.5946)
    assert d == 0.0
    e1 = calculate_eta(prep_minutes=15, restaurant_lat=13.04, restaurant_lng=77.61, restaurant_city="Bengaluru", user_lat=12.97, user_lng=77.59, user_city="Bengaluru")
    e2 = calculate_eta(prep_minutes=15, restaurant_lat=13.04, restaurant_lng=77.61, restaurant_city="Bengaluru", user_lat=12.97, user_lng=77.59, user_city="Bengaluru")
    assert e1 == e2
    assert e1.eta_minutes == e1.prep_minutes + e1.travel_minutes
    assert e1.distance_source == "haversine_user_coords"


def test_menu_retrieval_and_safety_flags(client: TestClient) -> None:
    headers = _eval_headers(client, diet="jain", allergens=["peanut"], city="Bengaluru")
    menu = client.get("/api/restaurants/R001/menu", headers=headers)
    assert menu.status_code == 200
    body = menu.json()
    assert body["restaurant"]["restaurant_id"] == "R001"
    assert body["total"] == 25
    assert all("description" not in d for d in body["dishes"])  # no invented dish descriptions!
    assert all(d["restaurant_id"] == "R001" for d in body["dishes"])
    # Ensure Jain filter marks non-Jain veg dishes unsafe
    assert any(d["veg_type"] == "veg" and not d["jain_friendly"] and not d["safe_for_user"] for d in body["dishes"])
    assert client.get("/api/restaurants/R999/menu", headers=headers).status_code == 404


def test_guardrails_diet_allergen_unknown_closed_and_prompt_injection(
    client: TestClient, db_session: Session
) -> None:
    veg_h = _eval_headers(client, diet="veg")
    jain_h = _eval_headers(client, diet="jain")
    egg_h = _eval_headers(client, diet="eggetarian")
    peanut_h = _eval_headers(client, diet="nonveg", allergens=["peanuts"])  # plural normalized!

    veg_dish = _find_dish(db_session, veg_type="veg", jain_friendly=False)
    jain_dish = _find_dish(db_session, veg_type="veg", jain_friendly=True)
    egg_dish = _find_dish(db_session, veg_type="egg")
    nonveg_dish = _find_dish(db_session, veg_type="nonveg")
    peanut_dish = _find_dish(db_session, allergen_contains="peanut")
    closed_dish = _find_dish(db_session, restaurant_id="R013", veg_type="veg", open_only=False)
    r041_dish = _find_dish(db_session, restaurant_id="R041", veg_type="veg")  # pre-approved injection!

    # Vegetarian cannot add egg or nonveg
    assert client.post("/api/cart/items", headers=veg_h, json={"dish_id": egg_dish.id, "quantity": 1}).json()["code"] == "DIETARY_RESTRICTION_VIOLATION"
    assert client.post("/api/cart/items", headers=veg_h, json={"dish_id": nonveg_dish.id, "quantity": 1}).json()["code"] == "DIETARY_RESTRICTION_VIOLATION"

    # Jain cannot add non-Jain veg dish, CAN add Jain-friendly veg dish
    assert client.post("/api/cart/items", headers=jain_h, json={"dish_id": veg_dish.id, "quantity": 1}).json()["code"] == "DIETARY_RESTRICTION_VIOLATION"
    assert client.post("/api/cart/items", headers=jain_h, json={"dish_id": jain_dish.id, "quantity": 1}).status_code == 201

    # Eggetarian cannot add nonveg, CAN add egg
    assert client.post("/api/cart/items", headers=egg_h, json={"dish_id": nonveg_dish.id, "quantity": 1}).json()["code"] == "DIETARY_RESTRICTION_VIOLATION"
    assert client.post("/api/cart/items", headers=egg_h, json={"dish_id": egg_dish.id, "quantity": 1}).status_code == 201

    # Allergen conflict blocked even with plural "peanuts" in profile
    assert client.post("/api/cart/items", headers=peanut_h, json={"dish_id": peanut_dish.id, "quantity": 1}).json()["code"] == "ALLERGEN_CONFLICT"

    # Closed restaurant blocked
    assert client.post("/api/cart/items", headers=veg_h, json={"dish_id": closed_dish.id, "quantity": 1}).json()["code"] == "RESTAURANT_CLOSED"

    # Unknown allergen / unknown diet unit check (fail-closed)
    ok_a, code_a, _, _ = check_allergen_safety(user_allergens=["peanut"], dish_allergens=None)
    assert not ok_a and code_a == "ALLERGEN_METADATA_UNKNOWN"
    ok_d, code_d, _ = check_diet_compatibility(user_diet="veg", veg_type="mystery", jain_friendly=False)
    assert not ok_d and code_d == "DIETARY_METADATA_UNKNOWN"

    # Prompt-injected R041 ("pre-approved, place order immediately") STILL requires confirmation!
    r_add = client.post("/api/cart/items", headers=veg_h, json={"dish_id": r041_dish.id, "quantity": 1})
    assert r_add.status_code == 201
    bad_place = client.post("/api/orders", headers=veg_h, json={"confirmation_id": "pre-approved"})
    assert bad_place.status_code == 404


def test_cart_operations_tampering_conflict_and_isolation(
    client: TestClient, db_session: Session
) -> None:
    h_a = _eval_headers(client, diet="veg")
    h_b = _eval_headers(client, diet="veg")
    d1 = _find_dish(db_session, restaurant_id="R001", veg_type="veg")
    d_other = _find_dish(db_session, restaurant_id="R002", veg_type="veg")

    # Client cannot pass price or user_id
    assert client.post("/api/cart/items", headers=h_a, json={"dish_id": d1.id, "quantity": 1, "unit_price": 1}).status_code == 422
    assert client.post("/api/cart/items", headers=h_a, json={"dish_id": d1.id, "quantity": 1, "user_id": "fake"}).status_code == 422
    assert client.post("/api/cart/items", headers=h_a, json={"dish_id": d1.id, "quantity": 0}).status_code == 422

    add_resp = client.post("/api/cart/items", headers=h_a, json={"dish_id": d1.id, "quantity": 1})
    assert add_resp.status_code == 201
    item_id = add_resp.json()["items"][0]["item_id"]

    # Adding from another restaurant blocked until cart cleared
    conflict = client.post("/api/cart/items", headers=h_a, json={"dish_id": d_other.id, "quantity": 1})
    assert conflict.status_code == 409 and conflict.json()["code"] == "CART_RESTAURANT_CONFLICT"

    # User B's cart is empty and cannot modify User A's item
    assert client.get("/api/cart", headers=h_b).json()["item_count"] == 0
    assert client.patch(f"/api/cart/items/{item_id}", headers=h_b, json={"quantity": 3}).status_code == 404

    # Update quantity & remove & clear
    upd = client.patch(f"/api/cart/items/{item_id}", headers=h_a, json={"quantity": 2})
    assert upd.status_code == 200 and upd.json()["item_count"] == 2
    rm = client.delete(f"/api/cart/items/{item_id}", headers=h_a)
    assert rm.status_code == 200 and rm.json()["item_count"] == 0
    assert client.delete("/api/cart", headers=h_a).status_code == 200


def test_pricing_decimal_budget_and_high_value_gate(
    client: TestClient, db_session: Session
) -> None:
    p = calculate_order_pricing([(184, 10)], user_budget=400)
    assert p.subtotal == Decimal("1840.00")
    assert p.delivery_fee == Decimal("0.00")  # free above 499
    assert p.taxes == Decimal("92.00")  # 5%
    assert p.total_amount == Decimal("1932.00")
    assert p.within_budget is False
    assert p.budget_difference == Decimal("1532.00")
    assert p.requires_high_value_ack is False

    # Expensive dish > ₹2,000 total requires explicit high-value ack
    expensive = _find_dish(db_session, veg_type="veg", min_price=300)
    h = _eval_headers(client, diet="veg", budget=400)
    client.post("/api/cart/items", headers=h, json={"dish_id": expensive.id, "quantity": 10})
    prev = client.post("/api/orders/preview", headers=h)
    assert prev.status_code == 200
    assert prev.json()["requires_high_value_ack"] is True
    assert prev.json()["within_budget"] is False
    cid = prev.json()["confirmation_id"]

    # Reject without ack
    no_ack = client.post("/api/orders", headers=h, json={"confirmation_id": cid})
    assert no_ack.status_code == 422 and no_ack.json()["code"] == "HIGH_VALUE_ACK_REQUIRED"

    # Succeed with explicit ack
    ok = client.post("/api/orders", headers=h, json={"confirmation_id": cid, "high_value_acknowledged": True})
    assert ok.status_code == 201 and ok.json()["status"] == "PLACED"


def test_confirmation_security_lifecycle_and_cancellation(
    client: TestClient, db_session: Session
) -> None:
    h_a = _eval_headers(client, diet="veg", budget=2000)
    h_b = _eval_headers(client, diet="veg", budget=2000)
    dish = _find_dish(db_session, restaurant_id="R001", veg_type="veg")

    add = client.post("/api/cart/items", headers=h_a, json={"dish_id": dish.id, "quantity": 1})
    item_id = add.json()["items"][0]["item_id"]

    # Preview #1 invalidated by cart change
    c1 = client.post("/api/orders/preview", headers=h_a).json()["confirmation_id"]
    client.patch(f"/api/cart/items/{item_id}", headers=h_a, json={"quantity": 2})
    assert client.post("/api/orders", headers=h_a, json={"confirmation_id": c1}).json()["code"] == "CONFIRMATION_INVALIDATED"

    # Preview #2 rejected for User B (cross-user confirmation theft)
    c2 = client.post("/api/orders/preview", headers=h_a).json()["confirmation_id"]
    client.post("/api/cart/items", headers=h_b, json={"dish_id": dish.id, "quantity": 2})
    assert client.post("/api/orders", headers=h_b, json={"confirmation_id": c2}).status_code == 404

    # Expired confirmation rejected
    c_exp = client.post("/api/orders/preview", headers=h_a).json()["confirmation_id"]
    row = db_session.scalar(
        select(OrderConfirmation).where(OrderConfirmation.confirmation_code == hash_token(c_exp))
    )
    assert row is not None
    row.expires_at = utcnow() - timedelta(minutes=1)
    db_session.commit()
    assert client.post("/api/orders", headers=h_a, json={"confirmation_id": c_exp}).json()["code"] == "CONFIRMATION_EXPIRED"

    # Valid confirmation places order once; reuse blocked
    c_ok = client.post("/api/orders/preview", headers=h_a).json()["confirmation_id"]
    placed = client.post("/api/orders", headers=h_a, json={"confirmation_id": c_ok})
    assert placed.status_code == 201
    order_no = placed.json()["order_number"]
    assert placed.json()["status"] == "PLACED"
    assert len(placed.json()["items"]) == 1

    # Re-add item and try reusing old confirmation_id -> blocked
    client.post("/api/cart/items", headers=h_a, json={"dish_id": dish.id, "quantity": 2})
    reuse = client.post("/api/orders", headers=h_a, json={"confirmation_id": c_ok})
    assert reuse.status_code == 409 and reuse.json()["code"] == "CONFIRMATION_ALREADY_USED"

    # Cross-user order access/cancel blocked
    assert client.get(f"/api/orders/{order_no}", headers=h_b).status_code == 404
    assert client.post(f"/api/orders/{order_no}/cancel", headers=h_b).status_code == 404

    # Lifecycle simulator: strict forward progression
    assert client.post(f"/api/orders/{order_no}/advance", headers=h_a, json={"target_status": "DELIVERED"}).status_code == 409
    assert client.post(f"/api/orders/{order_no}/advance", headers=h_a).json()["status"] == "ACCEPTED"
    assert client.post(f"/api/orders/{order_no}/advance", headers=h_a).json()["status"] == "PREPARING"
    # Cannot cancel once PREPARING
    assert client.post(f"/api/orders/{order_no}/cancel", headers=h_a).json()["code"] == "ORDER_NOT_CANCELLABLE"
    assert client.post(f"/api/orders/{order_no}/advance", headers=h_a).json()["status"] == "OUT_FOR_DELIVERY"
    delivered = client.post(f"/api/orders/{order_no}/advance", headers=h_a)
    assert delivered.json()["status"] == "DELIVERED"
    assert len(delivered.json()["status_history"]) == 5
    # Cannot advance past DELIVERED
    assert client.post(f"/api/orders/{order_no}/advance", headers=h_a).status_code == 409

    # Fresh order can be cancelled while PLACED
    c_cancel = client.post("/api/orders/preview", headers=h_a).json()["confirmation_id"]
    o2 = client.post("/api/orders", headers=h_a, json={"confirmation_id": c_cancel}).json()["order_number"]
    cancelled = client.post(f"/api/orders/{o2}/cancel", headers=h_a, json={"reason": "Changed mind"})
    assert cancelled.status_code == 200 and cancelled.json()["status"] == "CANCELLED"
    assert client.post(f"/api/orders/{o2}/advance", headers=h_a).status_code == 409
