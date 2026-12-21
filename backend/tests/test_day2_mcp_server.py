from __future__ import annotations

import json
from typing import Any, Dict

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.mcp.server import REQUIRED_MCP_TOOLS
from app.models.catalog import Dish, Restaurant

MCP_HEADERS = {
    "Accept": "application/json, text/event-stream",
    "Content-Type": "application/json",
}


def _mcp_rpc(client: TestClient, token: str | None, method: str, params: Dict[str, Any] | None = None, req_id: int = 1):
    headers = dict(MCP_HEADERS)
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    payload: Dict[str, Any] = {"jsonrpc": "2.0", "id": req_id, "method": method}
    if params is not None:
        payload["params"] = params
    return client.post("/mcp", headers=headers, json=payload)


def _extract_tool_payload(rpc_resp) -> Dict[str, Any]:
    assert rpc_resp.status_code == 200, rpc_resp.text
    body = rpc_resp.json()
    assert "result" in body, body
    result = body["result"]
    assert not result.get("isError", False), result
    if "structuredContent" in result and isinstance(result["structuredContent"], dict):
        sc = result["structuredContent"]
        # mcp 1.30 wraps Dict[str, Any] return values under {"result": {...}}
        if "result" in sc and isinstance(sc["result"], dict) and "ok" in sc["result"]:
            return sc["result"]
        return sc
    text = result["content"][0]["text"]
    return json.loads(text)


def test_mcp_auth_required_and_rejects_bad_tokens(client: TestClient) -> None:
    # Missing token
    assert _mcp_rpc(client, None, "tools/list").status_code == 401
    # Garbage token
    assert _mcp_rpc(client, "invalid.jwt.token", "tools/list").status_code == 401

    # Revoked token
    tok = client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500},
    ).json()["token"]
    assert _mcp_rpc(client, tok, "tools/list").status_code == 200
    client.post("/api/auth/logout", headers={"Authorization": f"Bearer {tok}"})
    assert _mcp_rpc(client, tok, "tools/list").status_code == 401


def test_mcp_initialize_and_exact_eight_tools(client: TestClient) -> None:
    tok = client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": ["peanuts"], "city": "Bengaluru", "budget": 500},
    ).json()["token"]

    init_resp = _mcp_rpc(
        client,
        tok,
        "initialize",
        {
            "protocolVersion": "2025-03-26",
            "capabilities": {},
            "clientInfo": {"name": "pytest-mcp-client", "version": "1.0.0"},
        },
    )
    assert init_resp.status_code == 200
    init_body = init_resp.json()
    assert init_body["result"]["serverInfo"]["name"] == "Twiggy Genie"

    tools_resp = _mcp_rpc(client, tok, "tools/list", req_id=2)
    assert tools_resp.status_code == 200
    tool_names = [t["name"] for t in tools_resp.json()["result"]["tools"]]
    assert set(tool_names) == set(REQUIRED_MCP_TOOLS)
    assert len(tool_names) == 8

    # Ensure every tool has a valid JSON object inputSchema
    for t in tools_resp.json()["result"]["tools"]:
        assert t["inputSchema"]["type"] == "object"
        assert "user_id" not in t["inputSchema"].get("properties", {})


def test_mcp_end_to_end_order_guardrails_and_isolation(
    client: TestClient, db_session: Session
) -> None:
    # Normal login user token works on /mcp
    reg = client.post(
        "/api/auth/register",
        json={
            "email": "mcp_e2e@example.com",
            "password": "StrongPassword123!",
            "city": "Bengaluru",
            "diet": "veg",
            "allergens": ["peanut"],
            "default_budget": 1000,
        },
    )
    tok_a = reg.json()["token"]

    # Second isolated eval user token
    tok_b = client.post(
        "/api/eval/token",
        json={"diet": "jain", "allergens": [], "city": "Mumbai", "budget": 600},
    ).json()["token"]

    # 1. search_restaurants
    sr = _extract_tool_payload(
        _mcp_rpc(client, tok_a, "tools/call", {"name": "search_restaurants", "arguments": {"city": "Bengaluru", "open_only": True}})
    )
    assert sr["ok"] is True and sr["total"] == 18

    # 2. get_menu on R001
    menu = _extract_tool_payload(
        _mcp_rpc(client, tok_a, "tools/call", {"name": "get_menu", "arguments": {"restaurant_id": "R001"}})
    )
    assert menu["ok"] is True and menu["total"] == 25

    # Find safe veg dish at R001 + peanut dish + nonveg dish
    safe_dish = next(d for d in menu["dishes"] if d["safe_for_user"])
    peanut_dish = db_session.scalar(select(Dish).join(Restaurant).where(Restaurant.is_open.is_(True), Dish.veg_type == "veg"))
    for d in db_session.scalars(select(Dish).join(Restaurant).where(Restaurant.is_open.is_(True))).all():
        if "peanut" in (d.allergens or []):
            peanut_dish = d
            break

    # Guardrail: allergen conflict blocked over MCP
    bad_add = _extract_tool_payload(
        _mcp_rpc(client, tok_a, "tools/call", {"name": "add_to_cart", "arguments": {"dish_id": peanut_dish.id, "quantity": 1}})
    )
    assert bad_add["ok"] is False and bad_add["code"] == "ALLERGEN_CONFLICT"

    # 3. add_to_cart safe dish
    added = _extract_tool_payload(
        _mcp_rpc(client, tok_a, "tools/call", {"name": "add_to_cart", "arguments": {"dish_id": safe_dish["dish_id"], "quantity": 1}})
    )
    assert added["ok"] is True and added["item_count"] == 1

    # 4. view_cart — User B sees EMPTY cart (isolated!)
    cart_a = _extract_tool_payload(_mcp_rpc(client, tok_a, "tools/call", {"name": "view_cart", "arguments": {}}))
    cart_b = _extract_tool_payload(_mcp_rpc(client, tok_b, "tools/call", {"name": "view_cart", "arguments": {}}))
    assert cart_a["item_count"] == 1
    assert cart_b["item_count"] == 0

    # 5. preview_order
    prev = _extract_tool_payload(_mcp_rpc(client, tok_a, "tools/call", {"name": "preview_order", "arguments": {}}))
    assert prev["ok"] is True and prev["confirmation_id"].startswith("cnf_")
    cid = prev["confirmation_id"]

    # 6. place_order blocked without valid confirmation
    bad_place = _extract_tool_payload(
        _mcp_rpc(client, tok_a, "tools/call", {"name": "place_order", "arguments": {"confirmation_id": "fake"}})
    )
    assert bad_place["ok"] is False

    # 6. place_order succeeds with real confirmation_id
    placed = _extract_tool_payload(
        _mcp_rpc(client, tok_a, "tools/call", {"name": "place_order", "arguments": {"confirmation_id": cid}})
    )
    assert placed["ok"] is True and placed["status"] == "PLACED"
    order_no = placed["order_number"]

    # 7. track_order works for User A, blocked for User B
    track_a = _extract_tool_payload(
        _mcp_rpc(client, tok_a, "tools/call", {"name": "track_order", "arguments": {"order_number": order_no}})
    )
    track_b = _extract_tool_payload(
        _mcp_rpc(client, tok_b, "tools/call", {"name": "track_order", "arguments": {"order_number": order_no}})
    )
    assert track_a["ok"] is True and track_a["status"] == "PLACED"
    assert track_b["ok"] is False and track_b["code"] == "ORDER_NOT_FOUND"

    # 8. cancel_order works for User A
    cancelled = _extract_tool_payload(
        _mcp_rpc(client, tok_a, "tools/call", {"name": "cancel_order", "arguments": {"order_number": order_no, "reason": "MCP test cancel"}})
    )
    assert cancelled["ok"] is True and cancelled["status"] == "CANCELLED"
