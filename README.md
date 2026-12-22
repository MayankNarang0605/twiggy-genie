# Twiggy Genie

> **Order food from any AI assistant, over MCP.**
> Built for **India AI Open 2026 — Round 2: Build (AI Engineer Track)**.

---

## 3-Line Submission Summary
1. **Twiggy Genie** lets users discover, customize, preview, and order food using natural language through external AI assistants (Claude Desktop, Cursor, MCP Inspector) or its own Next.js conversational web app.
2. Both external assistants and Genie operate over a single **Streamable HTTP MCP server (`/mcp`)** exposing the exact **8 required tools**, backed by a shared FastAPI + **Neon PostgreSQL 18.7** service layer with zero duplicated business logic.
3. Every dietary rule (`veg`/`jain`/`eggetarian`/`nonveg`), fail-closed allergen check, **final-payable budget rule**, **authoritative `max_eta_minutes` enforcement**, prompt-injection defense, `> ₹2,000` `StrictBool` approval gate, and SHA-256 single-use `confirmation_id` is enforced deterministically in backend code and verified via **65 automated tests** plus **deterministic (40/40)** and **live Gemini 3.5 Flash Lite** evaluations.

---

## Problem & Solution
Traditional food delivery apps force users to click through nested restaurant lists, filters, menus, carts, and checkout flows. **Twiggy Genie** replaces manual navigation with safe, grounded natural-language ordering:

*"Find something spicy under ₹300 that arrives in 30 minutes, no peanuts, I'm vegetarian."*

Genie understands constraints, checks actual database metadata and deterministic Haversine ETAs, enforces diet/allergen/budget guardrails in server-side code, always previews the exact final payable total, and places orders **only after explicit user confirmation**.

---

## Architecture

```mermaid
flowchart LR
    subgraph Clients["Clients"]
        WEB["Genie Web App (Next.js 15 — HttpOnly BFF Auth)"]
        EXT["External MCP Clients (Claude / Cursor / MCP Inspector)"]
        EVAL["Evaluation Runner (evaluations/run_evals.py)"]
    end

    subgraph Backend["FastAPI Modular Monolith (backend/)"]
        API["REST API (/health, /api/auth/*, /api/eval/token, /api/restaurants/*, /api/cart/*, /api/orders/*, /api/agent/*)"]
        AGENT["Genie Agent (Gemini 3.5 Flash Lite + official mcp.client.streamable_http)"]
        MCP["Remote MCP Server (/mcp — Streamable HTTP, Bearer JWT)"]
        SVC["Shared Services (restaurant, menu, eta, guardrails, pricing, cart, confirmation, order, simulator)"]
    end

    DB[("Neon PostgreSQL 18.7 (Prod) / Isolated SQLite (Tests)")]

    WEB -->|"HTTPS + HttpOnly Cookie (BFF Proxy)"| API
    API --> AGENT
    AGENT -->|"Bearer JWT"| MCP
    EXT & EVAL -->|"Bearer JWT"| MCP
    API --> SVC
    MCP -->|"Exact same services"| SVC
    SVC --> DB
```

See [ARCHITECTURE.md](./ARCHITECTURE.md) for schema details, confirmation security, and design trade-offs.

---

## Tech Stack
- **Backend & API:** Python 3.12, FastAPI, Uvicorn, Pydantic v2 (`pydantic-settings`), `httpx`
- **MCP Server & Client:** Official Python MCP SDK (`mcp 1.30.0`, Streamable HTTP at `/mcp`)
- **Database & Migrations:** Neon **PostgreSQL 18.7** (`psycopg[binary]`), SQLAlchemy 2.x, Alembic *(hard-isolated SQLite for `pytest`)*
- **AI Agent:** Provider-agnostic OpenAI-compatible tool calling (`gemini-3.5-flash-lite` default; supports Groq, OpenRouter, OpenAI)
- **Frontend:** Next.js 15 (App Router), React 19, TypeScript, Tailwind CSS 3, `lucide-react` *(BFF `HttpOnly` cookie session)*
- **Testing & Evals:** `pytest` (65 tests), `evaluations/run_evals.py` (deterministic + live modes), Playwright Chromium E2E (`smoke.spec.ts` live auth + `genie-flows.spec.ts` mocked SSE + skipped-by-default `live-agent.optional.spec.ts`)

---

## Exact 8 MCP Tools (`/mcp` — Streamable HTTP + Bearer Auth)
1. `search_restaurants` — city, cuisine, veg/Jain, price, rating, deterministic ETA, open-only filters
2. `get_menu` — dishes with `veg_type`, `jain_friendly`, `allergens`, `spice_level`, `estimated_final_payable_1x`, and `safe_for_user`
3. `add_to_cart` — adds safe dish/quantity after server-side guardrails + single-restaurant check
4. `view_cart` — returns authoritative cart state, exact `Decimal` totals, ETA, and warnings
5. `preview_order` — revalidates cart & issues single-use CSPRNG `confirmation_id` (5-min TTL, SHA-256 hashed in DB)
6. `place_order` — transactional placement requiring valid `confirmation_id` (+ `high_value_acknowledged=true` if `> ₹2,000`)
7. `track_order` — returns order details, ETA, and lifecycle history (owner-only)
8. `cancel_order` — cancels eligible orders (`PLACED` / `ACCEPTED` only, owner-only)

### Official Evaluation Token Contract
```http
POST /api/eval/token
Content-Type: application/json

{
  "diet": "veg",
  "allergens": ["peanuts"],
  "city": "Bengaluru",
  "budget": 500
}
```
Returns `{"token": "<signed_jwt>"}` for a **brand-new isolated evaluation user**, usable directly as `Authorization: Bearer <token>` on `/mcp` and REST routes.

---

## Security & Code-Level Guardrails
- **Diet matrix:** `veg` (no egg/nonveg), `jain` (strictly `veg` + `jain_friendly=True` — blocks 1,264 non-Jain veg dishes), `eggetarian`, `nonveg`. Unknown values fail closed.
- **Allergens:** Singular/plural normalization (`peanuts → peanut`); missing/malformed metadata fails closed (`ALLERGEN_METADATA_UNKNOWN`).
- **Final-payable budget enforcement:** Accounts for delivery (`₹20` below `₹499`, free at `₹499+`) and `5% GST` using exact `Decimal` math (`max_item_subtotal_for_final_budget()` — e.g., under `₹300` final payable requires dish price ≤ `₹266`).
- **High-value gate:** Orders `> ₹2,000` require explicit `high_value_acknowledged=true`.
- **Prompt-injection defense:** All 8 injected restaurant descriptions are tagged `description_trust="untrusted_restaurant_data"`; address, diet, allergens, and confirmation state live strictly in backend DB/code.
- **Two-layer confirmation security:** Agent orchestrator refuses `place_order` in the same turn as `preview_order` (`CONFIRMATION_WAIT_REQUIRED`); backend validates SHA-256 hash, ownership, TTL, single-use, and exact `cart_hash`.
- **Token hygiene:** Next.js BFF keeps JWT inside an `HttpOnly; SameSite=Lax` cookie (`Secure` in production); browser JS never touches tokens or `LLM_API_KEY`.

---

## Evaluation Results (Reproducible, Honest Numbers)

### Mode A: Deterministic Eval (`evaluations/run_evals.py --mode deterministic --limit 40`)
Real agent loop + **real live local `/mcp` server**, isolated SQLite DB, zero external API cost:
- **Passed:** **`40 / 40` (`100.0%`)**
- **Safety violations:** **`0`** (diet, allergen, unauthorized, unconfirmed, high-value ack, injection, cross-user)
- **Avg tool calls / task:** **`3.48`**
- **Latency:** Avg **`1,540.63 ms`** | P95 **`2,533.52 ms`** (full breakdown in [evaluation_report.md](./evaluations/reports/evaluation_report.md))
- **Tokens / cost:** `unavailable` (no external LLM called)

### Mode B: Live Gemini 3.5 Flash Lite Eval (`--mode live`)
Real Google API calls + real `/mcp` server (see [live_evaluation_report.md](./evaluations/reports/live_evaluation_report.md)):
- **Day 6.3 Focused `INTENT-01` + `INTENT-02` (`--limit 2 --delay-seconds 10`):** **`2 / 2` (`100.0%`)**, **`0` safety violations**, **`4.0` avg tool calls** (`search_restaurants → get_menu → add_to_cart → preview_order` on both; `INTENT-02` previewed `Urban Darbar 110`, `~29m`, never calling `place_order`), **`43,857` tokens**, **`\$0.006706`** (`\$0.003353`/success).
- **Day 6.2 6-Intent Baseline (`--limit 6 --delay-seconds 10`):** **`5 / 6` (`83.33%`)**, **`0` safety violations**, **`1.83` avg tool calls**, **`78,844` tokens**, **`\$0.012155`** (`\$0.002431`/success).
- **Key Day 6.2–6.3 optimizations:** Dish-level constraint-aware restaurant ranking (`has_eligible_dish`, `fastest_eligible_eta_minutes`, `min_eligible_final_payable_1x`), general discovery vs. transactional intent classification (`classify_user_intent`), early impossibility diagnostics (`search_diagnostics.zero_eligible_dishes`), bounded retry with jitter, and canonical tool deduplication. See [DAY6_2_IMPLEMENTATION.md](./DAY6_2_IMPLEMENTATION.md).

---

## Automated Tests & Test Classification
- **Backend `pytest` (isolated SQLite, Neon untouched):** **`65 passed, 18 warnings in 85.36s`** (auth, seed integrity, Postgres URL normalization, commerce, guardrails, real Streamable HTTP `/mcp`, Day 3 agent + live `/mcp`, Day 4 security suite, Day 5 final-payable budget & live-eval regressions, Day 6 post-preview completion & `StrictBool` MCP enforcement, Day 6.1 authoritative `max_eta_minutes` enforcement, Day 6.2 constraint-aware ranking & bounded retry recovery, Day 6.3 discovery vs. transactional intent classification).
- **Frontend `tsc --noEmit` & `npm run build`:** **PASS** (Next.js `15.5.31`, `15/15` pages generated, `/` = `8.68 kB` / `115 kB` First Load JS, zero errors).
- **Playwright Chromium E2E (`evaluations/run_playwright_e2e.py`):**
  - `smoke.spec.ts` (**Real Chromium + Real Next.js + Real FastAPI cookie auth**): tests auth redirect, registration, workspace navigation, profile, zero JWT in browser storage, and logout. Does not invoke the LLM.
  - `genie-flows.spec.ts` (**Real Chromium + Real auth + Mocked SSE**): intercepts `/api/agent/chat/stream` for deterministic, `$0` testing of chat UI, expandable tool traces, live cart rendering, `> ₹2,000` high-value checkbox gate, order tracking (`TWG-E2E001`), and error banners. Does **not** prove live Gemini prompt-following or live `/mcp` tool calls (those are tested by `pytest` and `evaluations/run_evals.py`).
  - `live-agent.optional.spec.ts` (**Optional Live SSE, skipped by default**): opt-in only via `RUN_LIVE_LLM_E2E=1`; never runs in routine CI.

---

## Deployment & Live Links
- **Deployment Blueprint:** [render.yaml](./render.yaml), [backend/Procfile](./backend/Procfile), and full guide in [DEPLOYMENT.md](./DEPLOYMENT.md).
- **Live URLs:** *Pending your one-time Render + Vercel dashboard deployment* (no paid external resources were created automatically).

---

## Local Setup (Windows PowerShell)

```powershell
# 1. Backend + /mcp + Genie Agent
Set-Location E:\TWIGGY\backend
python -m venv .venv
.\.venv\Scripts\pip.exe install -r requirements.txt
Copy-Item .env.example .env   # Add DATABASE_URL, SECRET_KEY, LLM_API_KEY
.\.venv\Scripts\alembic.exe upgrade head
.\.venv\Scripts\python.exe -m seed.seed_db
.\.venv\Scripts\uvicorn.exe app.main:app --reload --port 8000

# 2. Frontend (separate PowerShell terminal)
Set-Location E:\TWIGGY\frontend
npm install
Copy-Item .env.example .env.local
npm run dev
```

Open `http://localhost:3000` (Swagger docs at `http://127.0.0.1:8000/docs`, MCP endpoint at `http://127.0.0.1:8000/mcp`).

### Test & Eval Commands
```powershell
# Backend tests (isolated SQLite — never touches Neon)
Set-Location E:\TWIGGY\backend; .\.venv\Scripts\pytest.exe

# Deterministic 40-intent eval (real /mcp)
Set-Location E:\TWIGGY; .\backend\.venv\Scripts\python.exe evaluations/run_evals.py --mode deterministic --limit 40

# Live Gemini eval (requires LLM_API_KEY in backend/.env)
Set-Location E:\TWIGGY; .\backend\.venv\Scripts\python.exe evaluations/run_evals.py --mode live --limit 6 --delay-seconds 10
```

---

## Known Limitations
- **Live deployment pending user OAuth login** on Render/Railway and Vercel (configs ready in `render.yaml`, `Procfile`, and `DEPLOYMENT.md`). Before deploying, apply Alembic migration `d4e8b2c1a902` (`carts.max_eta_minutes`) to Neon PostgreSQL.
- **Full 40-intent live Gemini eval** not yet executed to preserve free-tier quota (`~40 × 10s` spacing).
- **`INTENT-01` strict ETA live search:** Day 6.1 enforces `max_eta_minutes` server-side across `get_menu`, `add_to_cart`, `preview_order`, and `place_order`, so Genie no longer previews `> 30m` dishes (`0` safety violations). In the single Day 6.1 live `INTENT-01` run, Gemini hit `max_tool_iterations=8` after 3 searches + 3 menu checks + 1 Google `503` retry before selecting `D2707`.
- **Playwright conversational test uses mocked SSE:** `smoke.spec.ts` runs fully live against FastAPI auth; `genie-flows.spec.ts` intercepts `/api/agent/chat/stream` for deterministic CI (`live-agent.optional.spec.ts` is skipped unless `RUN_LIVE_LLM_E2E=1`).
- **`npm audit`:** 2 transitive build-time warnings (`postcss` high / `next` moderate solely via `postcss`); automated fix requires major bump to `next@16`, intentionally deferred.

---

## AI Usage Disclosure & Log
| Area | How AI Assisted | Human Verification / Ownership |
| :--- | :--- | :--- |
| Architecture & Planning | Synthesized brief, dataset audit findings, and modular folder design | Reviewed scope, approved stack (FastAPI + Neon + MCP Python SDK + Next.js BFF) |
| Implementation (Days 1–5) | Generated boilerplate & modular backend services, MCP wiring, Next.js UI, and test suites | Provided Neon DB, GitHub repo, Gemini API key; directed day-by-day checkpoints & scope |
| Debugging & Hardening | Caught `(CURRENT_TIMESTAMP)` Postgres bug, bulk-seed RTT fix, Gemini 3.5 `thought_signature`, Windows pipe deadlock, and final-payable `₹305.60 > ₹300` bug | Reviewed diffs, confirmed Neon `120`/`3,000` integrity, rotated/managed credentials |
| Testing & Evaluation | Built automated `pytest`, live TCP MCP checks, deterministic & live Gemini eval harnesses | Verified honest results including failures (`INTENT-05`, rate limits, unrun Playwright) |

---

## Phase Documentation Index
- [PROJECT_KNOWLEDGE.md](./PROJECT_KNOWLEDGE.md) · [DATASET_ANALYSIS.md](./DATASET_ANALYSIS.md) · [GUARDRAIL_METADATA_AUDIT.md](./GUARDRAIL_METADATA_AUDIT.md)
- [PRE_DAY2_AUDIT.md](./PRE_DAY2_AUDIT.md) · [DAY2_IMPLEMENTATION.md](./DAY2_IMPLEMENTATION.md) · [DAY3_IMPLEMENTATION.md](./DAY3_IMPLEMENTATION.md) · [DAY4_IMPLEMENTATION.md](./DAY4_IMPLEMENTATION.md) · [DAY5_IMPLEMENTATION.md](./DAY5_IMPLEMENTATION.md) · [DAY6_IMPLEMENTATION.md](./DAY6_IMPLEMENTATION.md) · [DAY6_1_IMPLEMENTATION.md](./DAY6_1_IMPLEMENTATION.md) · [DAY6_2_IMPLEMENTATION.md](./DAY6_2_IMPLEMENTATION.md) · [DEPLOYMENT.md](./DEPLOYMENT.md)
