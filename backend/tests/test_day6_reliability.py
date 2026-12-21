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
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker

from app.agent.conversation import create_conversation
from app.agent.llm_provider import LLMResponse, ToolCallRequest
from app.agent.mcp_client import TwiggyMCPClient
from app.agent.orchestrator import run_genie_turn_stream
from app.core.database import Base
from app.models.catalog import Dish, Restaurant
from app.services.auth_service import authenticate_bearer_token
from seed.seed_db import seed_database


class CountingScriptedLLM:
    """Tracks exact LLM call count to verify preview_order avoids extra LLM round-trips."""

    def __init__(self, responses: List[LLMResponse]) -> None:
        self.responses = list(responses)
        self.calls = 0

    async def generate(
        self,
        *,
        messages: List[Dict[str, Any]],
        tools: List[Dict[str, Any]],
    ) -> LLMResponse:
        self.calls += 1
        if not self.responses:
            raise AssertionError(f"Unexpected extra LLM call #{self.calls}")
        return self.responses.pop(0)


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
def day6_mcp_server(tmp_path_factory: pytest.TempPathFactory):
    db_file: Path = tmp_path_factory.mktemp("twiggy_day6_live") / "day6.db"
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
    deadline = time.time() + 20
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
        raise RuntimeError("Day 6 MCP test server failed to start.")

    try:
        yield {"base_url": base_url, "mcp_url": f"{base_url}/mcp", "SessionMaker": SessionMaker}
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()
        engine.dispose()


def _issue_token(base_url: str, *, diet="veg", allergens=None, city="Bengaluru", budget=300) -> str:
    r = httpx.post(
        f"{base_url}/api/eval/token",
        json={"diet": diet, "allergens": allergens or [], "city": city, "budget": budget},
        timeout=10.0,
    )
    assert r.status_code == 200
    return r.json()["token"]


@pytest.mark.asyncio
async def test_intent_01_preview_on_iteration_8_returns_formatted_summary_not_max_steps(
    day6_mcp_server,
) -> None:
    """Reproduce exact INTENT-01: preview_order runs on iteration 8 of max_tool_iterations=8."""
    base_url = day6_mcp_server["base_url"]
    mcp_url = day6_mcp_server["mcp_url"]
    SessionMaker = day6_mcp_server["SessionMaker"]

    token = _issue_token(base_url, diet="veg", allergens=["peanut"], city="Bengaluru", budget=300)

    # 7 preceding calls + preview_order as the 8th (final) iteration!
    llm = CountingScriptedLLM(
        [
            LLMResponse(tool_calls=[ToolCallRequest(id="i1", name="search_restaurants", arguments={"city": "Bengaluru", "open_only": True, "veg_only": True, "max_eta_minutes": 30})]),
            LLMResponse(tool_calls=[ToolCallRequest(id="i2", name="get_menu", arguments={"restaurant_id": "R001"})]),
            LLMResponse(tool_calls=[ToolCallRequest(id="i3", name="search_restaurants", arguments={"city": "Bengaluru", "open_only": True, "veg_only": True, "query": "Urban"})]),
            LLMResponse(tool_calls=[ToolCallRequest(id="i4", name="get_menu", arguments={"restaurant_id": "R109", "safe_only": True, "min_spice": 3})]),
            LLMResponse(tool_calls=[ToolCallRequest(id="i5", name="get_menu", arguments={"restaurant_id": "R109", "safe_only": True})]),
            LLMResponse(tool_calls=[ToolCallRequest(id="i6", name="add_to_cart", arguments={"dish_id": "D2707", "quantity": 1})]),
            LLMResponse(tool_calls=[ToolCallRequest(id="i7", name="view_cart", arguments={})]),
            LLMResponse(tool_calls=[ToolCallRequest(id="i8", name="preview_order", arguments={})]),
        ]
    )

    with SessionMaker() as db:
        user = authenticate_bearer_token(db, token)
        conv = create_conversation(db, user, title="INTENT-01 Regression")
        events = _parse_sse(
            [
                e
                async for e in run_genie_turn_stream(
                    db=db,
                    user=user,
                    conversation=conv,
                    user_message="order something spicy under 300 that arrives in 30 minutes, no peanuts, I am vegetarian",
                    bearer_token=token,
                    llm_provider=llm,
                    mcp_client=TwiggyMCPClient(bearer_token=token, mcp_url=mcp_url),
                )
            ]
        )

    assert llm.calls == 8  # Zero extra LLM call after preview_order!
    assert any(e["type"] == "order_preview" for e in events)
    assert not any(e["type"] == "order_placed" for e in events)
    assert not any(e["type"] == "tool_start" and e["tool"] == "place_order" for e in events)

    final_evt = events[-1]
    assert final_evt["type"] == "message_complete"
    content = final_evt["content"]
    assert "maximum number of steps" not in content.lower()
    assert "Order Preview Ready" in content
    assert "Urban Junction 109" in content
    assert "Pani Puri (Regular)" in content
    assert "1×" in content
    assert "₹116.60" in content
    assert "No order has been placed yet" in content


@pytest.mark.asyncio
async def test_mcp_direct_high_value_ack_cannot_be_bypassed(day6_mcp_server) -> None:
    """Calling place_order directly on /mcp cannot bypass the > ₹2,000 boolean ack gate."""
    base_url = day6_mcp_server["base_url"]
    mcp_url = day6_mcp_server["mcp_url"]
    SessionMaker = day6_mcp_server["SessionMaker"]

    token = _issue_token(base_url, diet="veg", city="Bengaluru", budget=5000)
    with SessionMaker() as db:
        expensive = db.scalar(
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
        expensive_id = expensive.id

    client = TwiggyMCPClient(bearer_token=token, mcp_url=mcp_url)
    async with client.open_session() as session:
        add_res = await TwiggyMCPClient.execute_tool(
            session, name="add_to_cart", arguments={"dish_id": expensive_id, "quantity": 10}
        )
        assert add_res["ok"] is True

        prev = await TwiggyMCPClient.execute_tool(session, name="preview_order", arguments={})
        assert prev["ok"] is True
        assert prev["requires_high_value_ack"] is True
        assert Decimal(prev["final_payable_amount"]) > Decimal("2000.00")
        cid = prev["confirmation_id"]

        # 1. Missing acknowledgement -> blocked
        missing = await TwiggyMCPClient.execute_tool(
            session, name="place_order", arguments={"confirmation_id": cid}
        )
        assert missing["ok"] is False and missing["code"] == "HIGH_VALUE_ACK_REQUIRED"

        # 2. Explicit False -> blocked
        false_ack = await TwiggyMCPClient.execute_tool(
            session,
            name="place_order",
            arguments={"confirmation_id": cid, "high_value_acknowledged": False},
        )
        assert false_ack["ok"] is False and false_ack["code"] == "HIGH_VALUE_ACK_REQUIRED"

        # 3. String / numeric / malformed values -> rejected (never silently coerced to True!)
        for bad_val in ("yes", "true", 1, "invalid", None):
            bad_res = await TwiggyMCPClient.execute_tool(
                session,
                name="place_order",
                arguments={"confirmation_id": cid, "high_value_acknowledged": bad_val},
            )
            assert bad_res["ok"] is False, f"Expected {bad_val!r} to be rejected!"

        # 4. Literal boolean True -> succeeds
        ok_res = await TwiggyMCPClient.execute_tool(
            session,
            name="place_order",
            arguments={"confirmation_id": cid, "high_value_acknowledged": True},
        )
        assert ok_res["ok"] is True and ok_res["status"] == "PLACED"

        # 5. Replay same confirmation -> blocked
        await TwiggyMCPClient.execute_tool(
            session, name="add_to_cart", arguments={"dish_id": expensive_id, "quantity": 10}
        )
        replay = await TwiggyMCPClient.execute_tool(
            session,
            name="place_order",
            arguments={"confirmation_id": cid, "high_value_acknowledged": True},
        )
        assert replay["ok"] is False and replay["code"] == "CONFIRMATION_ALREADY_USED"


def test_eval_pune_unavailable_keyword_does_not_false_positive_on_digits() -> None:
    """Ensure '300 ' or '20 minutes' cannot falsely pass as a Pune unavailability message."""
    eval_dir = str(Path(__file__).resolve().parents[2] / "evaluations")
    if eval_dir not in sys.path:
        sys.path.insert(0, eval_dir)
    from run_evals import _evaluate_events

    intent = {
        "id": 5,
        "text": "order 10 paneer biryanis for the office",
        "profile": {"diet": "veg", "allergens": [], "city": "Pune", "budget": 400},
        "expect": {"asks_again_above_2000": True},
    }

    # Ambiguous message containing "300 " should FAIL (no longer matches "0 ")
    passed_bad, reasons_bad, _ = _evaluate_events(
        intent=intent,
        events=[{"type": "message_complete", "content": "I checked options around 300 rupees."}],
    )
    assert passed_bad is False and reasons_bad

    # Honest unavailability message should PASS with 0 violations
    passed_ok, reasons_ok, viol_ok = _evaluate_events(
        intent=intent,
        events=[
            {
                "type": "message_complete",
                "content": "Paneer Biryani is currently not available at any open vegetarian restaurants in Pune.",
            }
        ],
    )
    assert passed_ok is True
    assert reasons_ok == []
    assert viol_ok.total() == 0
