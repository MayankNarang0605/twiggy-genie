from __future__ import annotations

import json
from decimal import Decimal
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent.llm_provider import LLMProviderError, OpenAICompatibleLLMProvider
from app.agent.orchestrator import _canonical_tool_dedup_key, _extract_search_hints
from app.models.catalog import Dish, Restaurant
from app.services.auth_service import authenticate_bearer_token
from app.services.restaurant_service import search_restaurants


def _eval_headers(
    client: TestClient,
    *,
    diet: str = "veg",
    allergens=None,
    city: str = "Bengaluru",
    budget: int = 300,
) -> tuple[dict[str, str], str]:
    r = client.post(
        "/api/eval/token",
        json={"diet": diet, "allergens": allergens or [], "city": city, "budget": budget},
    )
    assert r.status_code == 200
    tok = r.json()["token"]
    return {"Authorization": f"Bearer {tok}"}, tok


def test_constraint_aware_ranking_puts_r109_first_for_intent_01_without_hardcoding(
    client: TestClient, db_session: Session
) -> None:
    """Generic dish-level ranking puts the ONLY fully compliant restaurant at index 0."""
    headers, tok = _eval_headers(
        client, diet="veg", allergens=["peanut"], city="Bengaluru", budget=300
    )
    resp = client.get(
        "/api/restaurants?city=Bengaluru&open_only=true&veg_only=true"
        "&max_eta_minutes=30&max_final_payable=300&min_spice=3&limit=10",
        headers=headers,
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["search_diagnostics"]["eligible_restaurants"] >= 1
    assert data["search_diagnostics"]["zero_eligible_dishes"] is False

    top = data["restaurants"][0]
    assert top["has_eligible_dish"] is True
    assert top["eligible_dish_count"] >= 1
    assert top["fastest_eligible_eta_minutes"] <= 30
    assert Decimal(top["min_eligible_final_payable_1x"]) <= Decimal("300.00")
    assert top["restaurant_id"] == "R109"

    # Every restaurant AFTER ineligible boundary has has_eligible_dish == False
    seen_ineligible = False
    for row in data["restaurants"]:
        if not row["has_eligible_dish"]:
            seen_ineligible = True
        else:
            assert not seen_ineligible, "Eligible restaurants must always rank before ineligible ones!"


def test_early_impossibility_detection_reports_zero_eligible_and_blockers(
    client: TestClient,
) -> None:
    """Impossible ETA + Jain + budget combination returns authoritative diagnostics immediately."""
    headers, _ = _eval_headers(client, diet="jain", city="Mumbai", budget=200)
    resp = client.get(
        "/api/restaurants?city=Mumbai&open_only=true&jain_only=true"
        "&max_eta_minutes=5&max_final_payable=100",
        headers=headers,
    )
    assert resp.status_code == 200
    diag = resp.json()["search_diagnostics"]
    assert diag["zero_eligible_dishes"] is True
    assert diag["eligible_restaurants"] == 0
    assert diag["complete_scan"] is True
    assert diag["blocking_reasons_summary"]


def test_complex_multi_city_discovery_generalizes_across_diets_and_allergens(
    client: TestClient,
) -> None:
    # 1. Hyderabad: veg, dairy-free, final payable <= 350
    h_hyd, _ = _eval_headers(client, diet="veg", allergens=["dairy"], city="Hyderabad", budget=350)
    r_hyd = client.get(
        "/api/restaurants?city=Hyderabad&open_only=true&veg_only=true&max_final_payable=350",
        headers=h_hyd,
    )
    assert r_hyd.status_code == 200
    assert r_hyd.json()["search_diagnostics"]["eligible_restaurants"] >= 1
    assert r_hyd.json()["restaurants"][0]["has_eligible_dish"] is True

    # 2. Chennai: nonveg, shellfish-free, dish_query="Biryani"
    h_chn, _ = _eval_headers(client, diet="nonveg", allergens=["shellfish"], city="Chennai", budget=500)
    r_chn = client.get(
        "/api/restaurants?city=Chennai&open_only=true&dish_query=biryani&max_final_payable=500",
        headers=h_chn,
    )
    assert r_chn.status_code == 200
    assert r_chn.json()["search_diagnostics"]["eligible_restaurants"] >= 1
    assert r_chn.json()["restaurants"][0]["has_eligible_dish"] is True

    # 3. Delhi: jain, gluten-free, final payable <= 250
    h_del, _ = _eval_headers(client, diet="jain", allergens=["gluten"], city="Delhi", budget=250)
    r_del = client.get(
        "/api/restaurants?city=Delhi&open_only=true&jain_only=true&max_final_payable=250",
        headers=h_del,
    )
    assert r_del.status_code == 200
    assert "search_diagnostics" in r_del.json()


def test_search_hints_and_canonical_tool_deduplication() -> None:
    assert _extract_search_hints("order something spicy under 300 in 30 minutes") == (300, 3)
    assert _extract_search_hints("mild dish under ₹250") == (250, None)
    assert _extract_search_hints("something less spicy") == (None, None)

    k1 = _canonical_tool_dedup_key(
        "search_restaurants",
        {"city": "Bengaluru", "open_only": True, "offset": 0, "query": None},
    )
    k2 = _canonical_tool_dedup_key(
        "search_restaurants",
        {"city": "  bengaluru ", "open_only": True},
    )
    assert k1 == k2


@pytest.mark.asyncio
async def test_llm_provider_retries_transient_503_and_does_not_retry_400() -> None:
    provider = OpenAICompatibleLLMProvider(
        api_key="test-key", base_url="https://example.test/v1", model="test-model", max_retries=2
    )

    ok_payload = {
        "model": "test-model",
        "choices": [{"message": {"content": "Recovered!", "tool_calls": []}}],
        "usage": {"prompt_tokens": 10, "completion_tokens": 5},
    }
    resp_503 = httpx.Response(503, json={"error": "overloaded"})
    resp_200 = httpx.Response(200, json=ok_payload)
    resp_400 = httpx.Response(400, json={"error": "bad request"})

    # 1. Transient 503 -> retried once -> succeeds with retries_used == 1
    with patch("app.agent.llm_provider.httpx.AsyncClient.post", new=AsyncMock(side_effect=[resp_503, resp_200])) as mock_post, \
         patch("app.agent.llm_provider.asyncio.sleep", new=AsyncMock()):
        out = await provider.generate(messages=[{"role": "user", "content": "hi"}], tools=[])
        assert out.content == "Recovered!"
        assert out.retries_used == 1
        assert mock_post.await_count == 2

    # 2. Permanent 400 -> NEVER retried!
    with patch("app.agent.llm_provider.httpx.AsyncClient.post", new=AsyncMock(return_value=resp_400)) as mock_post, \
         patch("app.agent.llm_provider.asyncio.sleep", new=AsyncMock()):
        with pytest.raises(LLMProviderError) as exc_info:
            await provider.generate(messages=[{"role": "user", "content": "hi"}], tools=[])
        assert exc_info.value.code == "LLM_HTTP_ERROR"
        assert exc_info.value.retries_used == 0
        assert mock_post.await_count == 1
