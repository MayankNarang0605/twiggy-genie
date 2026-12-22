from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List

import httpx
import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker

from app.agent.conversation import create_conversation
from app.agent.llm_provider import LLMResponse, ToolCallRequest
from app.agent.mcp_client import TwiggyMCPClient
from app.agent.orchestrator import classify_user_intent, run_genie_turn_stream
from app.core.database import Base
from app.models.catalog import Dish, Restaurant
from app.services.auth_service import authenticate_bearer_token
from app.services.cart_service import serialize_cart
from seed.seed_db import seed_database


class CapturePromptLLM:
    """Captures the system prompt passed by orchestrator while executing scripted tool calls."""

    def __init__(self, responses: List[LLMResponse]) -> None:
        self.responses = list(responses)
        self.system_prompts: List[str] = []

    async def generate(
        self,
        *,
        messages: List[Dict[str, Any]],
        tools: List[Dict[str, Any]],
    ) -> LLMResponse:
        if messages and messages[0]["role"] == "system":
            self.system_prompts.append(str(messages[0]["content"]))
        if not self.responses:
            return LLMResponse(content="Done.")
        return self.responses.pop(0)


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
def day6_3_mcp_server(tmp_path_factory: pytest.TempPathFactory):
    db_file: Path = tmp_path_factory.mktemp("twiggy_day6_3") / "intent02.db"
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
    deadline = time.time() + 35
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
        raise RuntimeError("Day 6.3 MCP server failed to start.")

    try:
        yield {"base_url": base_url, "mcp_url": f"{base_url}/mcp", "SessionMaker": SessionMaker}
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()
        engine.dispose()


def test_intent_classification_distinguishes_transactional_discovery_and_ambiguous() -> None:
    # Transactional intents
    assert classify_user_intent("Get me a light Jain lunch") == "transactional"
    assert classify_user_intent("Order a Jain lunch for me") == "transactional"
    assert classify_user_intent("I'd like to have a Jain lunch. Get it for me.") == "transactional"
    assert classify_user_intent("chicken biryani for two") == "transactional"

    # Discovery intents
    assert classify_user_intent("Suggest a light Jain lunch") == "discovery"
    assert classify_user_intent("Show me Jain lunch options") == "discovery"
    assert classify_user_intent("What healthy Jain dishes are available?") == "discovery"

    # Ambiguous
    assert classify_user_intent("something nice") == "ambiguous"


@pytest.mark.asyncio
async def test_transactional_jain_flow_reaches_preview_without_placing_and_enforces_guardrails(
    day6_3_mcp_server,
) -> None:
    """Tests 1, 4, 5, 6, 8: Transactional Jain request reaches preview_order, never auto-places."""
    base_url = day6_3_mcp_server["base_url"]
    mcp_url = day6_3_mcp_server["mcp_url"]
    SessionMaker = day6_3_mcp_server["SessionMaker"]

    tok = httpx.post(
        f"{base_url}/api/eval/token",
        json={"diet": "jain", "allergens": ["peanut"], "city": "Mumbai", "budget": 500},
        timeout=10.0,
    ).json()["token"]

    with SessionMaker() as db:
        user = authenticate_bearer_token(db, tok)
        jain_dish = next(
            d
            for d in db.scalars(
                select(Dish)
                .join(Restaurant)
                .where(
                    Restaurant.city == "Mumbai",
                    Restaurant.is_open.is_(True),
                    Dish.veg_type == "veg",
                    Dish.jain_friendly.is_(True),
                    Dish.is_available.is_(True),
                )
            ).all()
            if "peanut" not in (d.allergens or [])
        )
        non_jain_dish = next(
            d
            for d in db.scalars(
                select(Dish)
                .join(Restaurant)
                .where(
                    Restaurant.city == "Mumbai",
                    Restaurant.is_open.is_(True),
                    Dish.jain_friendly.is_(False),
                    Dish.is_available.is_(True),
                )
            ).all()
            if "peanut" not in (d.allergens or [])
        )

        conv = create_conversation(db, user, title="INTENT-02 Transactional")
        llm = CapturePromptLLM(
            [
                LLMResponse(
                    tool_calls=[
                        ToolCallRequest(
                            id="t1",
                            name="search_restaurants",
                            arguments={"city": "Mumbai", "open_only": True, "jain_only": True},
                        )
                    ]
                ),
                LLMResponse(
                    tool_calls=[
                        ToolCallRequest(
                            id="t2",
                            name="get_menu",
                            arguments={"restaurant_id": jain_dish.restaurant_id, "safe_only": True},
                        ),
                        # Verify Jain restriction still blocks non-Jain dish
                        ToolCallRequest(
                            id="t3",
                            name="add_to_cart",
                            arguments={"dish_id": non_jain_dish.id, "quantity": 1},
                        ),
                    ]
                ),
                LLMResponse(
                    tool_calls=[
                        ToolCallRequest(
                            id="t4",
                            name="add_to_cart",
                            arguments={"dish_id": jain_dish.id, "quantity": 1},
                        ),
                        ToolCallRequest(id="t5", name="view_cart", arguments={}),
                        ToolCallRequest(id="t6", name="preview_order", arguments={}),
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
                    user_message="Get me a light Jain lunch",
                    bearer_token=tok,
                    llm_provider=llm,
                    mcp_client=TwiggyMCPClient(bearer_token=tok, mcp_url=mcp_url),
                )
            ]
        )

    assert "CURRENT TURN INTENT: **TRANSACTIONAL**" in llm.system_prompts[0]
    tool_results = [e for e in events if e["type"] == "tool_result"]
    assert any(
        r["tool"] == "add_to_cart"
        and r["ok"] is False
        and r["code"] == "DIETARY_RESTRICTION_VIOLATION"
        for r in tool_results
    )
    assert any(e["type"] == "order_preview" for e in events)
    assert not any(e["type"] == "order_placed" for e in events)
    assert not any(e["type"] == "tool_start" and e["tool"] == "place_order" for e in events)


@pytest.mark.asyncio
async def test_discovery_jain_flow_recommends_without_creating_cart(day6_3_mcp_server) -> None:
    """Tests 2, 3, 7: Discovery requests do NOT create an unnecessary cart or preview."""
    base_url = day6_3_mcp_server["base_url"]
    mcp_url = day6_3_mcp_server["mcp_url"]
    SessionMaker = day6_3_mcp_server["SessionMaker"]

    tok = httpx.post(
        f"{base_url}/api/eval/token",
        json={"diet": "jain", "allergens": [], "city": "Mumbai", "budget": 500},
        timeout=10.0,
    ).json()["token"]

    with SessionMaker() as db:
        user = authenticate_bearer_token(db, tok)
        conv = create_conversation(db, user, title="Jain Discovery")
        llm = CapturePromptLLM(
            [
                LLMResponse(
                    tool_calls=[
                        ToolCallRequest(
                            id="d1",
                            name="search_restaurants",
                            arguments={"city": "Mumbai", "open_only": True, "jain_only": True},
                        )
                    ]
                ),
                LLMResponse(
                    content="Here are safe Jain lunch options in Mumbai. Let me know which one you'd like to order!"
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
                    user_message="Suggest a light Jain lunch",
                    bearer_token=tok,
                    llm_provider=llm,
                    mcp_client=TwiggyMCPClient(bearer_token=tok, mcp_url=mcp_url),
                )
            ]
        )
        cart_state = serialize_cart(db, user)

    assert "CURRENT TURN INTENT: **DISCOVERY**" in llm.system_prompts[0]
    assert not any(e["type"] == "order_preview" for e in events)
    assert not any(e["type"] == "order_placed" for e in events)
    assert cart_state["item_count"] == 0
