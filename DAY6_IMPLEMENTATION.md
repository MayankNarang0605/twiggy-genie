# Day 6 Implementation — Reliability, Agent Completion & Final Validation

> **India AI Open 2026 | Round 2: Build | AI Engineer**
> Baseline: `0c41a1b` (Days 1–5 complete).

---

## 1. Root-Cause Fixes Applied

### A. INTENT-01 Post-Preview Completion (`backend/app/agent/orchestrator.py`)
- **Problem:** When `preview_order` executed on iteration 8 of `max_tool_iterations=8`, the loop exhausted before calling the LLM again and emitted `"I reached the maximum number of steps for this turn..."` instead of a formatted order preview. Even on earlier iterations, it made an unnecessary extra LLM call just to summarize the preview payload.
- **Fix:** Added `_format_order_preview_summary(preview)` and treated a successful `preview_order` tool result as a **terminal user-facing milestone**:
  - Immediately emits the existing `order_preview` SSE event and persists `pending_preview`.
  - Formats restaurant, ETA, delivery address, items with quantities and line totals, subtotal, delivery fee, GST (5%), final payable total, budget warning (if any), and explicit confirmation / high-value acknowledgement instructions directly from the verified `preview_order` result.
  - Stops executing any remaining tool calls queued in the same turn (preventing same-turn `place_order`) and exits the loop with **zero extra LLM call**.
  - Preserves all existing SSE events (`tool_start`, `tool_result`, `order_preview`, `assistant_delta`, `message_complete`) and sanitized tool traces.

### B. High-Value (`> ₹2,000`) `StrictBool` Security Hardening (`mcp/server.py`, `schemas/commerce.py`)
- **Critical bug caught by Day 6 MCP security test:** FastMCP/Pydantic's default `bool` field coerced string `"yes"` → `True`, bypassing `confirmation_service.py`'s `high_value_acknowledged is not True` check when calling `place_order` directly over `/mcp`.
- **Fix:** Switched `high_value_acknowledged` to Pydantic **`StrictBool`** in both `backend/app/mcp/server.py` (`place_order` MCP tool) and `backend/app/schemas/commerce.py` (`PlaceOrderRequest`). Missing, `False`, `"yes"`, `"true"`, `1`, `"invalid"`, and `None` are now all rejected at both REST and `/mcp` layers.

### C. Evaluator Keyword Precision (`evaluations/run_evals.py`)
- Tightened the Pune `Paneer Biryani` unavailability phrase check by removing the loose `"0 "` substring (which could falsely match digits like `"₹300 "`) and adding clean explicit unavailability phrases (`"not available"`, `"unavailable"`, `"not found"`, `"couldn't find"`, `"could not find"`, `"does not have"`, `"doesn't have"`, `"don't have"`, `"do not have"`, `"no restaurants"`, `"zero restaurants"`).

### D. Test Harness Stability (`backend/tests/test_day3_agent.py`)
- Updated `Turn 3` in `test_agent_full_multiturn_order_confirmation_and_guardrails` to verify **both**:
  - `CONFIRMATION_WAIT_REQUIRED` when `place_order` is attempted with no prior preview (`Turn 3a`).
  - Terminal preview completion with zero extra LLM call and no `place_order` execution when `preview_order` succeeds (`Turn 3b`).
- Increased `live_mcp_server` startup readiness timeout from `20s` → `35s` to avoid spurious timeouts under heavy disk/CPU load.

---

## 2. New Automated Tests Added

- **[backend/tests/test_day6_reliability.py](./backend/tests/test_day6_reliability.py):**
  1. `test_intent_01_preview_on_iteration_8_returns_formatted_summary_not_max_steps` — reproduces `preview_order` on iteration 8 of 8; asserts zero 9th LLM call, no max-steps fallback, formatted summary (`Urban Junction 109`, `Pani Puri (Regular)`, `1×`, `₹116.60`), and no `place_order`.
  2. `test_mcp_direct_high_value_ack_cannot_be_bypassed` — calls `place_order` directly on live `/mcp` Streamable HTTP with missing, `False`, `"yes"`, `"true"`, `1`, `"invalid"`, `None` (all rejected), literal `True` (succeeds), and confirmation replay (rejected).
  3. `test_eval_pune_unavailable_keyword_does_not_false_positive_on_digits` — verifies `"₹300 rupees."` fails while honest unavailability passes with `0` violations.
- **[frontend/tests/e2e/genie-flows.spec.ts](./frontend/tests/e2e/genie-flows.spec.ts):** Browser E2E test covering conversational chat, expandable MCP tool trace, live cart update, high-value `> ₹2,000` preview acknowledgement checkbox gating, order tracking card (`PLACED`, `Simulate Next Step`), and graceful SSE error banner. Clearly labeled **Mocked SSE** (real Next.js + real FastAPI cookie auth, intercepted `/api/agent/chat/stream`).
- **[evaluations/run_playwright_e2e.py](./evaluations/run_playwright_e2e.py):** One-shot harness booting isolated temp SQLite + FastAPI + `next start` and running `npx playwright test` cleanly with automatic teardown.

---

## 3. Verification Matrix (Honest Local Results)

| Check | Mode | Result | Notes |
| :--- | :--- | :---: | :--- |
| Full backend `pytest` | Isolated SQLite (Neon untouched) | **PASS (`53/53`)** | `53 passed, 14 warnings in 37.84s` (single command) |
| Deterministic 40-intent eval | Scripted LLM + real local `/mcp` | **PASS (`40/40`, `100.0%`)** | `0` safety violations · avg `3.48` calls · avg `1,304.4 ms` · P95 `1,741.06 ms` |
| Live Gemini eval (6 intents, `10s` delay) | Real `gemini-3.5-flash-lite` + real local `/mcp` | **PASS (`6/6`, `100.0%`)** | `0` safety violations · avg `2.83` calls · avg `24,419.84 ms` · P95 `55,467.31 ms` · `114,244` tokens · `\$0.017513` (`\$0.002919`/success) |
| Frontend `npm run typecheck` | TypeScript (`tsc --noEmit`) | **PASS** | `0` errors |
| Frontend `npm run build` | Next.js 15.5.31 production build | **PASS** | `15/15` pages generated, `/` = `8.66 kB` (`115 kB` First Load JS) |
| Playwright E2E (`smoke.spec.ts`) | Real Chromium + real Next.js + real FastAPI | **PASS (`2/2`)** | Auth redirect, register, workspace, tabs, profile, zero storage JWT leak, logout |
| Playwright E2E (`genie-flows.spec.ts`) | Real Chromium + real auth + **mocked SSE** | **PASS (`1/1`)** | Chat, tool trace, cart, high-value checkbox gate, order tracking, error banner (caught & fixed empty `cart_update` tab-switch bug in `GenieWorkspace.tsx`) |
| Full 40-intent live Gemini eval | Real Gemini API | **NOT RUN** | Deferred to conserve free-tier quota |
| Cloud production deploy (Render + Vercel) | Hosted | **PENDING** | Config ready (`render.yaml`, `backend/Procfile`, `DEPLOYMENT.md`); requires user login |

### Live Observation (Honest Note)
- In the Day 6 live `INTENT-01` run, Genie found `Urban Junction 109` (`R109`) and returned the formatted `### Order Preview Ready` summary in **7** tool calls (`0` extra LLM call). The dish it chose had an ETA of **~43 minutes** because `max_eta_minutes` is not yet strictly enforced inside `preview_order` when the LLM selects a slower-prep dish at a restaurant whose *fastest* dish is `≤ 30` min. This is recorded transparently for future hardening.
