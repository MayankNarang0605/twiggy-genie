# Day 6.1 Implementation — Authoritative ETA Enforcement & E2E Test Transparency

> **India AI Open 2026 | Round 2: Build | AI Engineer**
> Baseline: `5326d42` (Days 1–6 complete).

---

## 1. Root Cause of the Day 6 Live `INTENT-01` ETA Gap

In the Day 6 live `INTENT-01` run (`"order something spicy under 300 that arrives in 30 minutes, no peanuts, I am vegetarian"`), Genie found `Urban Junction 109` (`R109`) because its **fastest** dish ETA is `28 minutes`, then selected a slower-prep dish whose actual ETA was **`~43 minutes`**, and `preview_order` accepted it.

**Root cause:** `max_eta_minutes` existed only as a discovery filter on `search_restaurants`. It was neither propagated from the user message across tool calls/turns nor revalidated per dish in `get_menu`, `add_to_cart`, `preview_order`, or `place_order`.

---

## 2. Constraint Propagation & Enforcement Design

```text
User message
  → parse_eta_constraint_update()          [eta_service.py]
  → Persisted in Conversation.context_json["max_eta_minutes"]
  → Synced to Cart.max_eta_minutes         [set_cart_max_eta(), invalidates stale previews]
  → Injected into system prompt            [prompts.py]
  → Forced onto search_restaurants / get_menu / add_to_cart / preview_order / place_order
                                           [orchestrator.py — LLM cannot omit or loosen it]
  → Per-dish ETA check in get_menu         [menu_service.py]
  → Dish ETA check in add_to_cart          [cart_service.py]
  → Order ETA check in preview_order       [order_service.py + snapshot_json["max_eta_minutes"]]
  → Order ETA re-check in place_order      [order_service.py — checks cart, arg, and snapshot]
```

### Existing ETA Formula Preserved (No Invented Formula)
All checks reuse the project's existing deterministic formula in `backend/app/services/eta_service.py`:
- **Per-dish ETA:** `calculate_eta(prep_minutes=dish.prep_minutes, ...)`
- **Cart / order ETA:** `calculate_eta(prep_minutes=max(prep_times), ...)`
- **Restaurant discovery:** `fastest_eta_minutes` (`min(prep_minutes)`) vs `eta_minutes` (`median(prep_minutes)`), keeping `R109` discoverable at `max_eta_minutes=30` while blocking any slow dish inside `R109`.

### Backend & MCP Enforcement (Backward-Compatible)
- **Model & Migration:** Added nullable `Cart.max_eta_minutes` in [commerce.py](./backend/app/models/commerce.py) and Alembic migration [d4e8b2c1a902_add_cart_max_eta_minutes.py](./backend/migrations/versions/d4e8b2c1a902_add_cart_max_eta_minutes.py).
  - *Note:* Neon production DB was **not** modified automatically. Apply `alembic upgrade head` on Neon before production deployment.
- **No Silent Relaxation:** `resolve_effective_max_eta()` always picks the **stricter** (`min`) non-null limit unless the caller explicitly passes `relax_eta=True` (REST) or the user explicitly relaxes/clears the ETA in conversation (`"okay with 50 minutes"`, `"no time limit"`).
- **MCP Tool Contracts (`backend/app/mcp/server.py`):** Exact **8** required tool names preserved. Added optional `max_eta_minutes: Optional[int] = None` to `get_menu`, `add_to_cart`, `preview_order`, and `place_order`. Direct MCP calls cannot bypass an active `Cart.max_eta_minutes` or confirmation snapshot limit (`ETA_EXCEEDS_LIMIT`, HTTP `422`).
- **Normal Orders Unaffected:** When no ETA limit is requested (`max_eta_minutes=None`), normal ordering behaves identically to before.

---

## 3. New Regression Tests ([test_day6_1_eta_enforcement.py](./backend/tests/test_day6_1_eta_enforcement.py))

1. `test_eta_parser_extracts_and_relaxes_constraints` — extracts `30`/`25` min, preserves `False` on unrestricted messages, detects explicit relaxation (`50` min / `None`).
2. `test_search_returns_r109_but_dish_exceeding_30m_is_blocked_at_menu_cart_and_preview` — verifies `R109` is discoverable, slow dish is excluded from `get_menu(max_eta_minutes=30)` and blocked at `add_to_cart` + `preview_order` (`ETA_EXCEEDS_LIMIT`), while `D2707` passes (`≤ 30m`, `≤ ₹300` final payable, `veg`, peanut-free, `spice >= 3`).
3. `test_place_order_rejects_eta_violation_stale_confirmation_and_allows_explicit_relaxation` — verifies unrestricted normal order succeeds, `place_order` rejects ETA violations, silent loosening without `relax_eta=True` is blocked, explicit `relax_eta=True` invalidates stale confirmations and allows a fresh valid preview/order.
4. `test_mcp_direct_and_orchestrator_cannot_bypass_eta` — proves both direct `/mcp` `add_to_cart` and an LLM omitting `max_eta_minutes` in `orchestrator.py` are blocked with `ETA_EXCEEDS_LIMIT`, then succeed cleanly with `D2707` (`≤ 30m`, `≤ ₹300`).

---

## 4. Playwright E2E Test Classification & Transparency

| Test File | Real Browser | Real Next.js | Real FastAPI Auth | Real `/mcp` Tools | Real Gemini API | SSE Mode | Default Run? | What It Proves / Does NOT Prove |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| `frontend/tests/e2e/smoke.spec.ts` | Yes (Chromium) | Yes | Yes (isolated SQLite) | No | No | N/A | **Yes** | Proves auth redirect, registration, `HttpOnly` cookie session, zero JWT in `localStorage`/`sessionStorage`, tabs, profile nav, and logout. Does **not** test LLM chat. |
| `frontend/tests/e2e/genie-flows.spec.ts` | Yes (Chromium) | Yes | Yes (isolated SQLite) | No | No | **Mocked SSE** | **Yes** | Proves frontend chat UI, expandable tool-trace panel, live cart rendering, `> ₹2,000` high-value checkbox gate, order tracking card (`PLACED`), and SSE error banner deterministically at `$0`. Does **not** prove live Gemini prompt-following or real `/mcp` execution. |
| `frontend/tests/e2e/live-agent.optional.spec.ts` | Yes (Chromium) | Yes | Yes (isolated SQLite) | Yes | Yes | **Live SSE** | **No (`test.skip`)** | Opt-in only (`RUN_LIVE_LLM_E2E=1`) to avoid paid API calls in routine CI. Not a deployment prerequisite. |

---

## 5. Full Validation Matrix (Actual Executed Results)

| Check | Result | Evidence |
| :--- | :---: | :--- |
| Full backend `pytest` (Days 1–6.1, isolated SQLite) | **PASS (`57/57`)** | `57 passed, 16 warnings in 92.96s` |
| Deterministic 40-intent eval (real local `/mcp`) | **PASS (`40/40`, `100.0%`)** | `0` safety violations · avg `3.48` calls · avg `1,184.37 ms` · P95 `1,562.32 ms` |
| Live `INTENT-01` Gemini eval (`gemini-3.5-flash-lite`) | **0 violations / no invalid preview (`0/1` passed)** | Hit `max_tool_iterations=8` after 3 searches + 3 menus + 1 Google `503` retry (`46,525` tokens, `\$0.007126`). **Crucially: did NOT preview or place any > 30m dish** (unlike Day 6's `~43m` preview). |
| Frontend `npm run typecheck` | **PASS** | `0` errors |
| Frontend `npm run build` | **PASS** | Next.js `15.5.31`, `15/15` pages generated, `/` = `8.68 kB` (`115 kB` First Load JS) |
| Playwright Chromium (`smoke` + `genie-flows` + skipped optional) | **PASS (`3/3`, `1 skipped`)** | `3 passed, 1 skipped (42.3s)` via `evaluations/run_playwright_e2e.py` |
| Neon production DB | **Untouched** | Apply Alembic migration `d4e8b2c1a902` before production deploy |
| Cloud hosting deploy (Render + Vercel) | **Not triggered** | Requires user dashboard login |

---

## 6. Remaining Limitations
- **Live `INTENT-01` search efficiency:** With strict per-dish ETA enforcement enabled, Gemini safely refused to preview slow dishes, but spent 6 tool calls + 2 dedup-skipped calls exploring Bengaluru before hitting `max_tool_iterations=8`. Adding a `max_eta_minutes` sort/prioritization or surfacing the fastest qualifying dish directly in `search_restaurants` is a clean future optimization.
- **Database migration pending on Neon:** Migration `d4e8b2c1a902` (nullable `carts.max_eta_minutes`) must be run on Neon (`alembic upgrade head`) during deployment.
- **Optional live Playwright test** is skipped by default (`RUN_LIVE_LLM_E2E=1` to enable manually).
