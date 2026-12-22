from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, List

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session, sessionmaker

from app.agent.conversation import create_conversation
from app.agent.llm_provider import LLMResponse, ToolCallRequest
from app.agent.mcp_client import TwiggyMCPClient
from app.agent.orchestrator import run_genie_turn_stream
from app.core.database import Base
from app.models.catalog import Dish, Restaurant
from app.services.auth_service import authenticate_bearer_token
from app.services.eta_service import calculate_eta, parse_eta_constraint_update
from seed.seed_db import seed_database


def _eval_headers(
    client: TestClient,
    *,
    diet: str = "veg",
    allergens=None,
    city: str = "Bengaluru",
    budget: int = 300,
) -> dict[str, str]:
    r = client.post(
        "/api/eval/token",
        json={"diet": diet, "allergens": allergens or [], "city": city, "budget": budget},
    )
    assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _find_r109_slow_and_fast_dishes(db: Session) -> tuple[Dish, Dish]:
    rest = db.get(Restaurant, "R109")
    assert rest is not None
    dishes = list(
        db.scalars(
            select(Dish).where(
                Dish.restaurant_id == "R109",
                Dish.veg_type == "veg",
                Dish.is_available.is_(True),
            )
        ).all()
    )
    fast = db.get(Dish, "D2707")
    assert fast is not None
    slow = None
    for d in dishes:
        eta = calculate_eta(
            prep_minutes=d.prep_minutes,
            restaurant_lat=rest.lat,
            restaurant_lng=rest.lng,
            restaurant_city=rest.city,
        )
        if eta.eta_minutes > 30 and "peanut" not in (d.allergens or []):
            slow = d
            break
    assert slow is not None
    return fast, slow


def test_eta_parser_extracts_and_relaxes_constraints() -> None:
    assert parse_eta_constraint_update(
        "order something spicy under 300 that arrives in 30 minutes, no peanuts"
    ) == (True, 30)
    assert parse_eta_constraint_update("deliver within 25 mins please") == (True, 25)
    assert parse_eta_constraint_update("show me vegetarian food") == (False, None)
    assert parse_eta_constraint_update("okay with 50 minutes instead") == (True, 50)
    assert parse_eta_constraint_update("no time limit anymore") == (True, None)


def test_search_returns_r109_but_dish_exceeding_30m_is_blocked_at_menu_cart_and_preview(
    client: TestClient, db_session: Session
) -> None:
    """Scenarios 1, 2, 3, 9: R109 discoverable via fastest ETA; slow dish rejected, D2707 passes."""
    fast_dish, slow_dish = _find_r109_slow_and_fast_dishes(db_session)
    headers = _eval_headers(client, diet="veg", allergens=["peanut"], city="Bengaluru", budget=300)

    # 1. Restaurant search returns R109 because its fastest dish ETA <= 30
    sr = client.get(
        "/api/restaurants?city=Bengaluru&open_only=true&veg_only=true&max_eta_minutes=30&limit=100",
        headers=headers,
    )
    assert sr.status_code == 200
    assert "R109" in {r["restaurant_id"] for r in sr.json()["restaurants"]}

    # Per-dish menu filter excludes slow_dish and includes D2707
    menu_30 = client.get(
        "/api/restaurants/R109/menu?safe_only=true&max_eta_minutes=30", headers=headers
    )
    assert menu_30.status_code == 200
    ids_30 = {d["dish_id"] for d in menu_30.json()["dishes"]}
    assert fast_dish.id in ids_30
    assert slow_dish.id not in ids_30

    # Adding slow_dish with max_eta_minutes=30 is rejected
    bad_add = client.post(
        "/api/cart/items",
        headers=headers,
        json={"dish_id": slow_dish.id, "quantity": 1, "max_eta_minutes": 30},
    )
    assert bad_add.status_code == 422
    assert bad_add.json()["code"] == "ETA_EXCEEDS_LIMIT"

    # 2. If slow_dish was already in cart without an ETA limit, preview_order(max_eta_minutes=30) rejects it
    unrestricted_add = client.post(
        "/api/cart/items", headers=headers, json={"dish_id": slow_dish.id, "quantity": 1}
    )
    assert unrestricted_add.status_code == 201
    bad_prev = client.post(
        "/api/orders/preview", headers=headers, json={"max_eta_minutes": 30}
    )
    assert bad_prev.status_code == 422
    assert bad_prev.json()["code"] == "ETA_EXCEEDS_LIMIT"

    # 3 & 9. Clear cart, add D2707 (spicy veg, peanut-free, <= ₹300 final, <= 30m) -> preview succeeds
    client.delete("/api/cart", headers=headers)
    ok_add = client.post(
        "/api/cart/items",
        headers=headers,
        json={"dish_id": fast_dish.id, "quantity": 1, "max_eta_minutes": 30},
    )
    assert ok_add.status_code == 201
    ok_prev = client.post("/api/orders/preview", headers=headers, json={"max_eta_minutes": 30})
    assert ok_prev.status_code == 200
    body = ok_prev.json()
    assert body["eta_minutes"] <= 30
    assert body["max_eta_minutes"] == 30
    assert Decimal(body["final_payable_amount"]) <= Decimal("300.00")
    assert fast_dish.spice_level >= 3
    assert "peanut" not in (fast_dish.allergens or [])
    assert fast_dish.veg_type == "veg"


def test_place_order_rejects_eta_violation_stale_confirmation_and_allows_explicit_relaxation(
    client: TestClient, db_session: Session
) -> None:
    """Scenarios 4, 6, 7, 8."""
    fast_dish, slow_dish = _find_r109_slow_and_fast_dishes(db_session)
    headers = _eval_headers(client, diet="veg", allergens=["peanut"], city="Bengaluru", budget=500)

    # 7. Missing ETA constraint does not restrict normal orders (even slow_dish > 30m)
    assert (
        client.post("/api/cart/items", headers=headers, json={"dish_id": slow_dish.id, "quantity": 1}).status_code
        == 201
    )
    normal_prev = client.post("/api/orders/preview", headers=headers)
    assert normal_prev.status_code == 200
    normal_cid = normal_prev.json()["confirmation_id"]
    assert normal_prev.json()["max_eta_minutes"] is None
    assert normal_prev.json()["eta_minutes"] > 30

    # 4. Placement rejects order if an ETA constraint is violated
    blocked_place = client.post(
        "/api/orders",
        headers=headers,
        json={"confirmation_id": normal_cid, "max_eta_minutes": 30},
    )
    assert blocked_place.status_code == 422
    assert blocked_place.json()["code"] == "ETA_EXCEEDS_LIMIT"

    # 6. Cart mutation with fast_dish@30m invalidates old confirmation; adding slow_dish is blocked
    client.delete("/api/cart", headers=headers)
    client.post(
        "/api/cart/items",
        headers=headers,
        json={"dish_id": fast_dish.id, "quantity": 1, "max_eta_minutes": 30},
    )
    fast_prev = client.post("/api/orders/preview", headers=headers).json()
    stale_cid = fast_prev["confirmation_id"]

    # Trying to sneak slow_dish into cart with active 30m limit fails
    sneak = client.post("/api/cart/items", headers=headers, json={"dish_id": slow_dish.id, "quantity": 1})
    assert sneak.status_code == 422 and sneak.json()["code"] == "ETA_EXCEEDS_LIMIT"

    # Trying to sneak slow_dish by passing looser max_eta_minutes=60 WITHOUT relax_eta=True fails!
    silent_relax = client.post(
        "/api/cart/items",
        headers=headers,
        json={"dish_id": slow_dish.id, "quantity": 1, "max_eta_minutes": 60},
    )
    assert silent_relax.status_code == 422 and silent_relax.json()["code"] == "ETA_EXCEEDS_LIMIT"

    # 8. Explicit relaxation (relax_eta=True) allows adding slow_dish and invalidates stale_cid
    relaxed_add = client.post(
        "/api/cart/items",
        headers=headers,
        json={"dish_id": slow_dish.id, "quantity": 1, "max_eta_minutes": 60, "relax_eta": True},
    )
    assert relaxed_add.status_code == 201
    stale_use = client.post("/api/orders", headers=headers, json={"confirmation_id": stale_cid})
    assert stale_use.status_code == 409 and stale_use.json()["code"] == "CONFIRMATION_INVALIDATED"

    new_prev = client.post("/api/orders/preview", headers=headers)
    assert new_prev.status_code == 200 and new_prev.json()["max_eta_minutes"] == 60
    placed = client.post("/api/orders", headers=headers, json={"confirmation_id": new_prev.json()["confirmation_id"]})
    assert placed.status_code == 201 and placed.json()["status"] == "PLACED"


class _ScriptedLLM:
    def __init__(self, responses: List[LLMResponse]) -> None:
        self._responses = list(responses)

    async def generate(self, *, messages: List[Dict[str, Any]], tools: List[Dict[str, Any]]) -> LLMResponse:
        if not self._responses:
            return LLMResponse(content="Done.")
        return self._responses.pop(0)


def _parse_sse(raw: List[str]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for chunk in raw:
        for line in chunk.splitlines():
            if line.startswith("data: "):
                out.append(json.loads(line[6:]))
    return out


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture(scope="module")
def eta_mcp_server(tmp_path_factory: pytest.TempPathFactory):
    db_file: Path = tmp_path_factory.mktemp("twiggy_day6_1") / "eta.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    engine = create_engine(db_url, connect_args={"check_same_thread": False})

    @event.listens_for(engine, "connect")
    def _fk(dbapi_conn, _rec):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    Base.metadata.create_all(bind=engine)
    SessionMaker = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    with SessionMaker() as db:
        seed_database(db)

    port = _free_port()
    env = dict(os.environ)
    env["DATABASE_URL"] = db_url
    env["BCRYPT_ROUNDS"] = "4"
    env["APP_ENV"] = "test"

    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "app.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--log-level",
            "warning",
        ],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    base_url = f"http://127.0.0.1:{port}"
    deadline = time.time() + 45
    ready = False
    while time.time() < deadline:
        try:
            if httpx.get(f"{base_url}/health", timeout=1.0).status_code == 200:
                ready = True
                break
        except Exception:
            time.sleep(0.2)
    if not ready:
        proc.terminate()
        raise RuntimeError("ETA MCP test server failed to start.")

    try:
        yield {"base_url": base_url, "mcp_url": f"{base_url}/mcp", "SessionMaker": SessionMaker}
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()
        engine.dispose()


@pytest.mark.asyncio
async def test_mcp_direct_and_orchestrator_cannot_bypass_eta(eta_mcp_server) -> None:
    """Scenario 5 & orchestrator propagation: slow dish rejected even when LLM omits max_eta_minutes."""
    base_url = eta_mcp_server["base_url"]
    mcp_url = eta_mcp_server["mcp_url"]
    SessionMaker = eta_mcp_server["SessionMaker"]

    tok = httpx.post(
        f"{base_url}/api/eval/token",
        json={"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 300},
        timeout=10.0,
    ).json()["token"]

    with SessionMaker() as db:
        fast_dish, slow_dish = _find_r109_slow_and_fast_dishes(db)
        fast_id, slow_id = fast_dish.id, slow_dish.id

    # Direct MCP enforcement
    mcp_client = TwiggyMCPClient(bearer_token=tok, mcp_url=mcp_url)
    async with mcp_client.open_session() as session:
        bad = await TwiggyMCPClient.execute_tool(
            session,
            name="add_to_cart",
            arguments={"dish_id": slow_id, "quantity": 1, "max_eta_minutes": 30},
        )
        assert bad["ok"] is False and bad["code"] == "ETA_EXCEEDS_LIMIT"

    # Orchestrator enforcement when LLM tries to add slow_dish WITHOUT passing max_eta_minutes
    with SessionMaker() as db:
        user = authenticate_bearer_token(db, tok)
        conv = create_conversation(db, user, title="ETA Propagation")
        llm = _ScriptedLLM(
            [
                LLMResponse(
                    tool_calls=[
                        ToolCallRequest(
                            id="e1",
                            name="add_to_cart",
                            arguments={"dish_id": slow_id, "quantity": 1},  # LLM omitted max_eta_minutes!
                        )
                    ]
                ),
                LLMResponse(
                    tool_calls=[
                        ToolCallRequest(
                            id="e2",
                            name="add_to_cart",
                            arguments={"dish_id": fast_id, "quantity": 1},
                        ),
                        ToolCallRequest(id="e3", name="preview_order", arguments={}),
                    ]
                ),
            ]
        )
        events = _parse_sse(
            [
                c
                async for c in run_genie_turn_stream(
                    db=db,
                    user=user,
                    conversation=conv,
                    user_message="order something spicy under 300 that arrives in 30 minutes, no peanuts, I am vegetarian",
                    bearer_token=tok,
                    llm_provider=llm,
                    mcp_client=TwiggyMCPClient(bearer_token=tok, mcp_url=mcp_url),
                )
            ]
        )

    results = [e for e in events if e["type"] == "tool_result"]
    assert results[0]["tool"] == "add_to_cart" and results[0]["ok"] is False
    assert results[0]["code"] == "ETA_EXCEEDS_LIMIT"
    preview_evt = next(e for e in events if e["type"] == "order_preview")["preview"]
    assert preview_evt["eta_minutes"] <= 30
    assert Decimal(preview_evt["final_payable_amount"]) <= Decimal("300.00")
