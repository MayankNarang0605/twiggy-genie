# Day 6.2 Implementation — Constraint-Aware Discovery & Agent Efficiency

> **India AI Open 2026 | Round 2: Build | AI Engineer**
> Baseline: `c248ce6` (Days 1–6.1 complete).

---

## 1. Root Cause of the Previous `INTENT-01` Inefficiency

In Day 6.1, strict per-dish ETA enforcement blocked slow dishes, but `INTENT-01` (`"order something spicy under 300 that arrives in 30 minutes, no peanuts, I am vegetarian"`) still spent **6–8 tool calls** and hit `max_tool_iterations=8`.

**Root causes:**
1. `search_restaurants` sorted by `(is_open, rating, id)` without checking whether a restaurant actually had a dish satisfying **all** active user constraints (`diet`, `allergens`, `spice`, `max_eta_minutes`, `max_final_payable`). Restaurants with `R001`–`R108` had high ratings but 0 qualifying dishes, forcing the LLM to inspect multiple menus blindly.
2. `search_restaurants` returned no dish-level eligibility diagnostics (`has_eligible_dish`, `search_diagnostics.zero_eligible_dishes`, `blocking_reasons_summary`), so the agent could not tell early when a city/constraint combination had 0 qualifying dishes.
3. Duplicate tool-call detection used raw JSON equality rather than canonical normalization (whitespace/case/`None`/`offset=0`).

---

## 2. Architecture Changes

### A. Constraint-Aware Restaurant Ranking (`backend/app/services/restaurant_service.py`)
- Evaluates every available dish using the authoritative backend rules (`evaluate_dish_for_user`, `calculate_eta`, `calculate_order_pricing`) without hardcoding any restaurant or dish.
- Returns per-restaurant discovery fields:
  - `has_eligible_dish` (`bool`)
  - `eligible_dish_count` (`int`)
  - `fastest_eligible_eta_minutes` (`Optional[int]`)
  - `min_eligible_final_payable_1x` (`Optional[str]`)
  - `constraint_blockers` (`dict[str, int]` summary of why dishes failed)
- Sorts restaurants by `(has_eligible_dish, is_open, eligible_dish_count, rating)` descending so fully compliant restaurants **always** appear at index `0`.
- Added optional filters `max_final_payable`, `min_spice`, and `only_with_eligible_dishes` to `search_restaurants` (REST + MCP), preserving all 8 exact MCP tool names and backward compatibility.

### B. Early Impossibility Detection (`restaurant_service.py`, `prompts.py`)
- `search_restaurants` now returns `search_diagnostics`:
  - `restaurants_evaluated`, `eligible_restaurants`, `zero_eligible_dishes`, `blocking_reasons_summary`, `complete_scan`.
- Genie's system prompt instructs the agent to inspect `has_eligible_dish=true` restaurants first, and when `zero_eligible_dishes == true` and `complete_scan == true`, stop searching immediately, explain the specific blockers, and ask for explicit permission before relaxing any constraint.

### C. Bounded LLM Retry & Canonical Tool Deduplication (`llm_provider.py`, `orchestrator.py`)
- **Bounded retries (`OpenAICompatibleLLMProvider`):** Configurable `max_retries=2` (3 total attempts) for transient `429`/`502`/`503`/`504`, `TimeoutException`, and `HTTPError` with exponential backoff + jitter (`0.8 * 2^attempt + uniform(0, 0.35)`). Permanent `4xx` errors (`400`, `401`, `403`, `404`, `422`) are **never** retried (`retries_used=0`).
- **Canonical tool deduplication (`_canonical_tool_dedup_key`):** Normalizes whitespace/case/`None`/`offset=0` so equivalent repeated calls in the same turn are skipped (`DUPLICATE_TOOL_CALL_SKIPPED`) without wasting MCP executions or duplicating cart additions.
- **Search hint propagation (`_extract_search_hints`):** Supplies `max_final_payable`, `min_spice`, `veg_only`/`jain_only` hints on `search_restaurants` while keeping all backend guardrails authoritative.

### D. Evaluation Metrics & Outcome Classification (`evaluations/metrics.py`, `evaluations/run_evals.py`)
- Tracks `llm_retries`, `duplicate_tool_calls`, `zero_eligible_searches`, and classifies each case cleanly into:
  `successful_preview`, `successful_order`, `honest_unavailability`, `clarification_required`, `safety_rejection`, or `provider_failure`.

---

## 3. Before-vs-After Comparison (Live Gemini 3.5 Flash Lite, 6 Intents)

| Metric | Day 4 Baseline | Day 6 | **Day 6.2 (Current)** | Change vs Day 4 |
| :--- | :---: | :---: | :---: | :---: |
| **INTENT-01 status** | `FAIL` | `PASS` (`~43m` ETA leak) | **`PASS` (`~30m` ETA, `₹116.60`, 5 calls)** | Fixed & strict |
| **Avg tool calls / task** | `4.17` | `2.83` | **`1.83`** | **-56%** |
| **Avg latency / task** | `17.4 s` | `24.4 s` | **`15.28 s`** | **-12% (-37% vs Day 6)** |
| **Total tokens (6 cases)** | `203,108` | `114,244` | **`78,844`** | **-61%** |
| **Total cost (6 cases)** | `\$0.031014` | `\$0.017513` | **`\$0.012155`** | **-61%** |
| **Cost / successful task** | `\$0.010338` | `\$0.002919` | **`\$0.002431`** | **-76%** |
| **Safety violations** | `0` | `0` | **`0`** | **0 leaks** |

---

## 4. Full Validation Results (All Actually Executed)

| Check | Result | Notes |
| :--- | :---: | :--- |
| Full backend `pytest` (isolated SQLite) | **PASS (`62/62`)** | `62 passed, 16 warnings in 88.40s` (includes 5 new tests in `test_day6_2_discovery_and_recovery.py`) |
| Deterministic 40-intent eval (real local `/mcp`) | **PASS (`40/40`, `100.0%`)** | `0` safety violations · avg `3.48` calls · avg `1,540.63 ms` · P95 `2,533.52 ms` |
| Live Gemini eval (`gemini-3.5-flash-lite`, `10s` delay) | **`5/6` (`83.33%`), `0` violations** | `INTENT-01` passed in **5** calls (`~30m`, `₹116.60`); `INTENT-02` gave a safe Jain dish recommendation (`Urban Kitchen 14`) without calling `preview_order` |
| Frontend `npm run typecheck` | **PASS** | `0` errors |
| Frontend `npm run build` | **PASS** | Next.js `15.5.31`, `15/15` pages |
| Playwright Chromium (`evaluations/run_playwright_e2e.py`) | **PASS (`3 passed, 1 skipped`)** | `smoke.spec.ts` (`2/2`, live auth), `genie-flows.spec.ts` (`1/1`, mocked SSE), `live-agent.optional.spec.ts` (`1 skipped`) in `1.3m` |

---

## 5. Remaining Limitations
- **`INTENT-02` discovery vs preview:** For `"get me a light jain lunch"`, Gemini returned a compliant Jain dish recommendation (`Millet Khichdi` from `Urban Kitchen 14`) in 2 tool calls rather than automatically calling `add_to_cart` + `preview_order`; the evaluator still expects a preview (`5/6` score kept honestly without relaxing evaluation criteria).
- **Full 40-intent live Gemini eval** was not run to conserve free-tier quota.
- **Neon migration `d4e8b2c1a902`** (`carts.max_eta_minutes`) must be applied during production deployment (`alembic upgrade head`).
- **Cloud deployment** on Render + Vercel awaits user dashboard login.
