from __future__ import annotations

from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.catalog import Dish, Restaurant
from app.services.pricing_service import (
    calculate_order_pricing,
    max_item_subtotal_for_final_budget,
)


def _eval_headers(client: TestClient, *, diet: str = "veg", budget: int = 300) -> dict[str, str]:
    resp = client.post(
        "/api/eval/token",
        json={"diet": diet, "allergens": [], "city": "Bengaluru", "budget": budget},
    )
    assert resp.status_code == 200
    return {"Authorization": f"Bearer {resp.json()['token']}"}


def test_dish_price_under_300_but_final_payable_over_300() -> None:
    # Real regression from live Gemini eval INTENT-01: ₹272 dish -> ₹305.60 total!
    p = calculate_order_pricing([(272, 1)], user_budget=300)
    assert p.subtotal == Decimal("272.00")
    assert p.delivery_fee == Decimal("20.00")
    assert p.taxes == Decimal("13.60")
    assert p.total_amount == Decimal("305.60")
    assert p.within_budget is False
    assert p.budget_difference == Decimal("5.60")
    assert p.budget_warning is not None

    # Exact max subtotal keeping final payable <= ₹300.00
    cap = max_item_subtotal_for_final_budget(300)
    assert calculate_order_pricing([(cap, 1)], user_budget=300).within_budget is True
    assert calculate_order_pricing([(cap + Decimal("0.01"), 1)], user_budget=300).within_budget is False


def test_exact_budget_below_delivery_and_gst_thresholds() -> None:
    # Exact equal budget
    exact = calculate_order_pricing([(200, 1)], user_budget=Decimal("230.00"))
    assert exact.total_amount == Decimal("230.00")
    assert exact.within_budget is True
    assert exact.budget_difference == Decimal("0.00")

    # Delivery threshold flips outcome: ₹498 pays ₹20 delivery; ₹499 gets free delivery!
    p_498 = calculate_order_pricing([(498, 1)], user_budget=530)
    p_499 = calculate_order_pricing([(499, 1)], user_budget=530)
    assert p_498.delivery_fee == Decimal("20.00")
    assert p_498.total_amount == Decimal("542.90")
    assert p_498.within_budget is False
    assert p_499.delivery_fee == Decimal("0.00")
    assert p_499.total_amount == Decimal("523.95")
    assert p_499.within_budget is True

    # GST pushes ₹270 subtotal + ₹20 delivery = ₹290 -> ₹303.50 over ₹300 budget!
    p_gst = calculate_order_pricing([(270, 1)], user_budget=300)
    assert p_gst.subtotal + p_gst.delivery_fee == Decimal("290.00")
    assert p_gst.total_amount == Decimal("303.50")
    assert p_gst.within_budget is False


def test_menu_exposes_final_payable_1x_and_cart_recalculates_on_qty_and_budget_update(
    client: TestClient, db_session: Session
) -> None:
    headers = _eval_headers(client, diet="veg", budget=300)
    menu = client.get("/api/restaurants/R001/menu", headers=headers)
    assert menu.status_code == 200
    dishes = menu.json()["dishes"]
    assert all("estimated_final_payable_1x" in d for d in dishes)
    assert all("fits_user_budget_1x" in d for d in dishes)

    # Dish ₹200..₹280 stays under ₹300 menu price yet final payable exceeds ₹300 if > ₹266
    d_mid = db_session.scalar(
        select(Dish)
        .join(Restaurant)
        .where(Restaurant.is_open.is_(True), Dish.veg_type == "veg", Dish.price >= 270, Dish.price <= 290)
    )
    assert d_mid is not None
    add = client.post("/api/cart/items", headers=headers, json={"dish_id": d_mid.id, "quantity": 1})
    assert add.status_code == 201
    cart = add.json()
    assert Decimal(cart["final_payable_amount"]) > Decimal("300.00")
    assert cart["within_budget"] is False

    # Quantity change recalculates final payable
    item_id = cart["items"][0]["item_id"]
    upd = client.patch(f"/api/cart/items/{item_id}", headers=headers, json={"quantity": 2})
    assert upd.status_code == 200
    assert Decimal(upd.json()["final_payable_amount"]) > Decimal(cart["final_payable_amount"])

    # Increasing user budget resolves warning on preview & placement
    client.put("/api/profile", headers=headers, json={"default_budget": 1000})
    prev = client.post("/api/orders/preview", headers=headers)
    assert prev.status_code == 200
    assert prev.json()["within_budget"] is True
    assert prev.json()["budget_warning"] is None
    placed = client.post("/api/orders", headers=headers, json={"confirmation_id": prev.json()["confirmation_id"]})
    assert placed.status_code == 201
    assert Decimal(placed.json()["total_amount"]) == Decimal(prev.json()["final_payable_amount"])


def test_multi_item_cart_final_payable_budget() -> None:
    p = calculate_order_pricing([(120, 1), (150, 1)], user_budget=300)
    assert p.subtotal == Decimal("270.00")
    assert p.delivery_fee == Decimal("20.00")
    assert p.taxes == Decimal("13.50")
    assert p.total_amount == Decimal("303.50")
    assert p.within_budget is False
