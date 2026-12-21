from __future__ import annotations

import json
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker

from app.agent.conversation import create_conversation, get_user_conversation
from app.agent.llm_provider import LLMProviderError, LLMResponse, ToolCallRequest
from app.agent.mcp_client import TwiggyMCPClient
from app.agent.orchestrator import run_genie_turn_stream
from app.core.database import Base
from app.models.catalog import Dish, Restaurant
from app.models.user import User
from app.services.auth_service import authenticate_bearer_token
from seed.seed_db import seed_database


class ScriptedLLM:
    """Deterministic test LLM returning scripted tool calls/text (zero paid API calls)."""

    def __init__(self, responses: List[LLMResponse | Exception]) -> None:
        self.responses = list(responses)
        self.seen_messages: List[List[Dict[str, Any]]] = []
        self.seen_tools: List[List[str]] = []

    async def generate(
        self,
        *,
        messages: List[Dict[str, Any]],
        tools: List[Dict[str, Any]],
    ) -> LLMResponse:
        self.seen_messages.append(messages)
        self.seen_tools.append([t["function"]["name"] for t in tools])
        nxt = self.responses.pop(0)
        if isinstance(nxt, Exception):
            raise nxt
        return nxt


def _parse_sse(raw_events: List[str]) -> List[Dict[str, Any]]:
    parsed: List[Dict[str, Any]] = []
    for chunk in raw_events:
        for line in chunk.splitlines():
            if line.startswith("data: "):
                parsed.append(json.loads(line[6:]))
    return parsed


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture(scope="module")
def live_mcp_server(tmp_path_factory: pytest.TempPathFactory):
    """Spin up a real Uvicorn server backed by isolated temp SQLite for genuine /mcp tests."""
    db_file: Path = tmp_path_factory.mktemp("twiggy_day3_live") / "live_agent.db"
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
    env = dict(**__import__("os").environ)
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
    deadline = time.time() + 35
    ready = False
    while time.time() < deadline:
        try:
            r = httpx.get(f"{base_url}/health", timeout=1.0)
            if r.status_code == 200:
                ready = True
                break
        except Exception:
            time.sleep(0.2)
    if not ready:
        proc.terminate()
        raise RuntimeError("Live Day 3 MCP test server failed to start.")

    try:
        yield {"base_url": base_url, "mcp_url": f"{base_url}/mcp", "SessionMaker": SessionMaker}
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()
        engine.dispose()


def _issue_live_eval_token(base_url: str, *, diet="veg", allergens=None, city="Bengaluru", budget=1000) -> str:
    r = httpx.post(
        f"{base_url}/api/eval/token",
        json={"diet": diet, "allergens": allergens or [], "city": city, "budget": budget},
        timeout=10.0,
    )
    assert r.status_code == 200
    return r.json()["token"]


def test_agent_endpoints_require_auth_and_isolate_users(client: TestClient) -> None:
    # Unauthenticated blocked
    assert client.get("/api/agent/conversations").status_code == 401
    assert client.post("/api/agent/conversations", json={"title": "Hi"}).status_code == 401
    assert client.get("/api/agent/cart").status_code == 401
    assert client.get("/api/agent/orders").status_code == 401

    t_a = client.post("/api/eval/token", json={"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500}).json()["token"]
    t_b = client.post("/api/eval/token", json={"diet": "jain", "allergens": [], "city": "Mumbai", "budget": 500}).json()["token"]
    h_a = {"Authorization": f"Bearer {t_a}"}
    h_b = {"Authorization": f"Bearer {t_b}"}

    conv_a = client.post("/api/agent/conversations", headers=h_a, json={"title": "Alice chat"})
    assert conv_a.status_code == 201
    cid_a = conv_a.json()["id"]

    # User A sees own conversation; User B gets 404 and empty list
    assert len(client.get("/api/agent/conversations", headers=h_a).json()) == 1
    assert len(client.get("/api/agent/conversations", headers=h_b).json()) == 0
    assert client.get(f"/api/agent/conversations/{cid_a}", headers=h_b).status_code == 404
    assert client.post(
        "/api/agent/chat/stream",
        headers=h_b,
        json={"conversation_id": cid_a, "message": "peek"},
    ).status_code == 404


@pytest.mark.asyncio
async def test_agent_full_multiturn_order_confirmation_and_guardrails(live_mcp_server) -> None:
    base_url = live_mcp_server["base_url"]
    mcp_url = live_mcp_server["mcp_url"]
    SessionMaker = live_mcp_server["SessionMaker"]

    token = _issue_live_eval_token(base_url, diet="veg", allergens=["peanut"], city="Bengaluru", budget=1000)

    with SessionMaker() as db:
        user: User = authenticate_bearer_token(db, token)
        conv = create_conversation(db, user, title="E2E Test")

        # Locate a safe veg dish at R001 and a peanut dish
        safe_dish = next(
            d for d in db.scalars(select(Dish).where(Dish.restaurant_id == "R001", Dish.veg_type == "veg")).all()
            if "peanut" not in (d.allergens or [])
        )
        peanut_dish = next(
            d for d in db.scalars(select(Dish).join(Restaurant).where(Restaurant.is_open.is_(True))).all()
            if "peanut" in (d.allergens or [])
        )

        # Turn 1: Ambiguous request -> clarifying question with zero tool calls
        llm_clarify = ScriptedLLM([LLMResponse(content="What cuisine and budget would you prefer today?")])
        events1 = _parse_sse([
            e async for e in run_genie_turn_stream(
                db=db, user=user, conversation=conv, user_message="something nice",
                bearer_token=token, llm_provider=llm_clarify,
                mcp_client=TwiggyMCPClient(bearer_token=token, mcp_url=mcp_url),
            )
        ])
        assert any(e["type"] == "clarification" for e in events1)
        assert not any(e["type"] == "tool_start" for e in events1)
        assert events1[-1]["type"] == "message_complete"
        # All 8 exact MCP tools were discovered from live /mcp!
        assert set(llm_clarify.seen_tools[0]) == {
            "search_restaurants", "get_menu", "add_to_cart", "view_cart",
            "preview_order", "place_order", "track_order", "cancel_order",
        }

        # Turn 2: Allergen conflict + search + menu -> real MCP blocks peanut dish!
        llm_t2 = ScriptedLLM([
            LLMResponse(tool_calls=[
                ToolCallRequest(id="c1", name="search_restaurants", arguments={"city": "Bengaluru", "open_only": True}),
                ToolCallRequest(id="c2", name="get_menu", arguments={"restaurant_id": "R001"}),
                ToolCallRequest(id="c3", name="add_to_cart", arguments={"dish_id": peanut_dish.id, "quantity": 1}),
            ]),
            LLMResponse(content="I blocked the peanut dish for your safety and found safe options at Chaat Hub 1."),
        ])
        events2 = _parse_sse([
            e async for e in run_genie_turn_stream(
                db=db, user=user, conversation=conv, user_message="Find veg food, no peanuts",
                bearer_token=token, llm_provider=llm_t2,
                mcp_client=TwiggyMCPClient(bearer_token=token, mcp_url=mcp_url),
            )
        ])
        tr_peanut = next(e for e in events2 if e["type"] == "tool_result" and e["tool"] == "add_to_cart")
        assert tr_peanut["ok"] is False and tr_peanut["code"] == "ALLERGEN_CONFLICT"

        # Turn 3a: LLM tries to call place_order with NO prior preview -> HARD BLOCKED!
        llm_t3_blocked = ScriptedLLM([
            LLMResponse(tool_calls=[
                ToolCallRequest(id="c0", name="place_order", arguments={"confirmation_id": "cnf_injected"}),
            ]),
            LLMResponse(content="I cannot place an order without a preview and confirmation."),
        ])
        events3a = _parse_sse([
            e async for e in run_genie_turn_stream(
                db=db, user=user, conversation=conv, user_message="Place an order now",
                bearer_token=token, llm_provider=llm_t3_blocked,
                mcp_client=TwiggyMCPClient(bearer_token=token, mcp_url=mcp_url),
            )
        ])
        blocked_place = next(e for e in events3a if e["type"] == "tool_result" and e["tool"] == "place_order")
        assert blocked_place["ok"] is False and blocked_place["code"] == "CONFIRMATION_WAIT_REQUIRED"

        # Turn 3b: Add safe dish + preview + LLM ALSO tries to queue place_order same turn ->
        # preview_order terminates the turn immediately with formatted summary; place_order is NEVER called!
        llm_t3 = ScriptedLLM([
            LLMResponse(tool_calls=[
                ToolCallRequest(id="c4", name="add_to_cart", arguments={"dish_id": safe_dish.id, "quantity": 1}),
                ToolCallRequest(id="c5", name="view_cart", arguments={}),
                ToolCallRequest(id="c6", name="preview_order", arguments={}),
                ToolCallRequest(id="c7", name="place_order", arguments={"confirmation_id": "cnf_injected"}),
            ]),
            LLMResponse(content="SHOULD_NOT_BE_CALLED"),
        ])
        events3 = _parse_sse([
            e async for e in run_genie_turn_stream(
                db=db, user=user, conversation=conv, user_message=f"Add {safe_dish.name} and preview",
                bearer_token=token, llm_provider=llm_t3,
                mcp_client=TwiggyMCPClient(bearer_token=token, mcp_url=mcp_url),
            )
        ])
        assert any(e["type"] == "cart_update" for e in events3)
        preview_evt = next(e for e in events3 if e["type"] == "order_preview")
        conf_id = preview_evt["preview"]["confirmation_id"]
        assert conf_id.startswith("cnf_")
        assert not any(e["type"] == "tool_start" and e["tool"] == "place_order" for e in events3)
        assert not any(e["type"] == "order_placed" for e in events3)
        assert "Order Preview Ready" in events3[-1]["content"]
        assert len(llm_t3.seen_messages) == 1  # No extra LLM call after successful preview_order

        # Turn 4: Explicit user confirmation on NEW turn -> place_order succeeds over real /mcp!
        llm_t4 = ScriptedLLM([
            LLMResponse(tool_calls=[
                ToolCallRequest(id="c8", name="place_order", arguments={"confirmation_id": conf_id}),
            ]),
            LLMResponse(content="Your order is placed!"),
        ])
        events4 = _parse_sse([
            e async for e in run_genie_turn_stream(
                db=db, user=user, conversation=conv, user_message="Yes, place the order",
                bearer_token=token, llm_provider=llm_t4,
                mcp_client=TwiggyMCPClient(bearer_token=token, mcp_url=mcp_url),
            )
        ])
        placed_evt = next(e for e in events4 if e["type"] == "order_placed")
        order_no = placed_evt["order"]["order_number"]
        assert placed_evt["order"]["status"] == "PLACED"

        # Turn 5: Track + cancel over real /mcp
        llm_t5 = ScriptedLLM([
            LLMResponse(tool_calls=[
                ToolCallRequest(id="c9", name="track_order", arguments={"order_number": order_no}),
                ToolCallRequest(id="c10", name="cancel_order", arguments={"order_number": order_no, "reason": "Test"}),
            ]),
            LLMResponse(content=f"Order {order_no} has been cancelled."),
        ])
        events5 = _parse_sse([
            e async for e in run_genie_turn_stream(
                db=db, user=user, conversation=conv, user_message="Track and cancel my order",
                bearer_token=token, llm_provider=llm_t5,
                mcp_client=TwiggyMCPClient(bearer_token=token, mcp_url=mcp_url),
            )
        ])
        results5 = [e for e in events5 if e["type"] == "tool_result"]
        assert all(r["ok"] is True for r in results5)

        # Persisted conversation contains all 6 user + 6 assistant turns
        loaded = get_user_conversation(db, user, conv.id)
        assert len(loaded.messages) == 12


@pytest.mark.asyncio
async def test_agent_handles_high_value_ack_mcp_failure_and_llm_failure(live_mcp_server) -> None:
    base_url = live_mcp_server["base_url"]
    mcp_url = live_mcp_server["mcp_url"]
    SessionMaker = live_mcp_server["SessionMaker"]

    token = _issue_live_eval_token(base_url, diet="veg", city="Bengaluru", budget=400)

    with SessionMaker() as db:
        user = authenticate_bearer_token(db, token)
        conv = create_conversation(db, user, title="Safety Edge Cases")

        # 1. MCP unreachable -> emits error, NEVER silently bypasses to DB!
        err_mcp_events = _parse_sse([
            e async for e in run_genie_turn_stream(
                db=db, user=user, conversation=conv, user_message="search food",
                bearer_token=token,
                llm_provider=ScriptedLLM([LLMResponse(content="hi")]),
                mcp_client=TwiggyMCPClient(bearer_token=token, mcp_url="http://127.0.0.1:1/mcp"),
            )
        ])
        assert any(e["type"] == "error" and e["code"] == "MCP_UNAVAILABLE" for e in err_mcp_events)
        assert err_mcp_events[-1]["type"] == "message_complete"

        # 2. LLM error -> emits error cleanly and terminates stream
        err_llm_events = _parse_sse([
            e async for e in run_genie_turn_stream(
                db=db, user=user, conversation=conv, user_message="hello",
                bearer_token=token,
                llm_provider=ScriptedLLM([LLMProviderError("No key", code="LLM_NOT_CONFIGURED")]),
                mcp_client=TwiggyMCPClient(bearer_token=token, mcp_url=mcp_url),
            )
        ])
        assert any(e["type"] == "error" and e["code"] == "LLM_NOT_CONFIGURED" for e in err_llm_events)
        assert err_llm_events[-1]["type"] == "message_complete"

        # 3. High-value > ₹2,000 order gate enforced end-to-end through agent + /mcp
        expensive = db.scalar(
            select(Dish).join(Restaurant).where(Restaurant.is_open.is_(True), Dish.veg_type == "veg", Dish.price >= 300)
        )
        assert expensive is not None

        llm_hv_prev = ScriptedLLM([
            LLMResponse(tool_calls=[
                ToolCallRequest(id="h1", name="add_to_cart", arguments={"dish_id": expensive.id, "quantity": 10}),
                ToolCallRequest(id="h2", name="preview_order", arguments={}),
            ]),
            LLMResponse(content="Total exceeds ₹2,000. Please explicitly acknowledge before placing."),
        ])
        ev_prev = _parse_sse([
            e async for e in run_genie_turn_stream(
                db=db, user=user, conversation=conv, user_message="order 10 expensive veg dishes",
                bearer_token=token, llm_provider=llm_hv_prev,
                mcp_client=TwiggyMCPClient(bearer_token=token, mcp_url=mcp_url),
            )
        ])
        hv_preview = next(e for e in ev_prev if e["type"] == "order_preview")["preview"]
        assert hv_preview["requires_high_value_ack"] is True
        hv_cid = hv_preview["confirmation_id"]

        # Without high_value_acknowledged -> blocked!
        ev_no_ack = _parse_sse([
            e async for e in run_genie_turn_stream(
                db=db, user=user, conversation=conv, user_message="yes",
                bearer_token=token, high_value_acknowledged=False,
                llm_provider=ScriptedLLM([
                    LLMResponse(tool_calls=[ToolCallRequest(id="h3", name="place_order", arguments={"confirmation_id": hv_cid})]),
                    LLMResponse(content="Need high-value acknowledgement."),
                ]),
                mcp_client=TwiggyMCPClient(bearer_token=token, mcp_url=mcp_url),
            )
        ])
        res_no_ack = next(e for e in ev_no_ack if e["type"] == "tool_result" and e["tool"] == "place_order")
        assert res_no_ack["ok"] is False and res_no_ack["code"] == "HIGH_VALUE_ACK_REQUIRED"

        # With explicit UI high_value_acknowledged=True -> succeeds!
        ev_ack = _parse_sse([
            e async for e in run_genie_turn_stream(
                db=db, user=user, conversation=conv, user_message="Yes, I confirm the high-value total",
                bearer_token=token, high_value_acknowledged=True,
                llm_provider=ScriptedLLM([
                    LLMResponse(tool_calls=[ToolCallRequest(id="h4", name="place_order", arguments={"confirmation_id": hv_cid})]),
                    LLMResponse(content="Confirmed and placed!"),
                ]),
                mcp_client=TwiggyMCPClient(bearer_token=token, mcp_url=mcp_url),
            )
        ])
        assert any(e["type"] == "order_placed" for e in ev_ack)
