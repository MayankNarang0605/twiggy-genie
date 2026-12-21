# Twiggy Genie

> **Order food from any AI assistant, over MCP.**
> Built for **India AI Open 2026 — Round 2: Build (AI Engineer)**.

Twiggy Genie is an AI-powered food ordering platform composed of three interconnected components sharing a single business-logic and guardrail layer:

1. **Twiggy Commerce API** — FastAPI + PostgreSQL (with SQLite dev/test fallback) backend for authentication, profiles, restaurant search with deterministic ETA, menus, carts, guardrails, transactional order confirmation, and an order-status lifecycle simulator.
2. **Twiggy MCP Server** — Remote **Streamable HTTP** MCP server at `/mcp` with per-user Bearer authentication and the 8 required tools: `search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`.
3. **Genie Web App** *(Day 3)* — Next.js conversational ordering interface powered by the **exact same 8 MCP tools**, with streaming replies, visible tool-call traces, live cart panel, and order tracking.

### Documentation
- [PROJECT_KNOWLEDGE.md](./PROJECT_KNOWLEDGE.md) — Complete competition blueprint & roadmap
- [DATASET_ANALYSIS.md](./DATASET_ANALYSIS.md) — Direct audit of `twiggy_genie_v1` (counts, types, discrepancies, 8 prompt injections)
- [ARCHITECTURE.md](./ARCHITECTURE.md) — Backend architecture, schema, auth/JWT, eval-token flow, and design trade-offs

---

## Project Status

- [x] **Day 1 — Foundation:** Dataset audit (`DATASET_ANALYSIS.md`), Alembic schema, Neon PostgreSQL 18.7 verified, idempotent bulk seeding (`120` restaurants / `3,000` dishes), JWT auth + revocation, profiles, addresses, exact `POST /api/eval/token`
- [x] **Day 2 — Commerce API & Remote MCP Server (`/mcp`):**
  - Restaurant discovery, Haversine ETA, menu retrieval with per-user safety flags
  - Cart management (single-restaurant enforcement, `extra="forbid"` tamper protection)
  - Deterministic backend guardrails (`veg`/`jain`/`eggetarian`/`nonveg`, fail-closed allergens, closed restaurants, prompt-injection defense)
  - Exact `Decimal` pricing, budget warnings & mandatory **`> ₹2,000`** high-value acknowledgement gate
  - Secure server-side single-use `confirmation_id` (SHA-256 hashed, 5-min TTL, invalidated on cart edit)
  - Order lifecycle simulator (`PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED`) & safe cancellation
  - Remote **Streamable HTTP MCP server at `/mcp`** (`mcp 1.30.0`) with Bearer auth and exact **8 required tools**

- [x] **Day 3 — Genie AI Agent & Next.js Web App:**
  - Provider-agnostic tool-calling agent (`backend/app/agent/`) connecting over **real official `mcp.client.streamable_http`** to `/mcp`
  - Bounded tool-calling loop, hard code-level `CONFIRMATION_WAIT_REQUIRED` gate, SSE event streaming, sanitized tool traces, strict user-isolated conversations
  - Next.js 15 + React 19 + TypeScript + Tailwind UI (`frontend/`) using **HttpOnly BFF cookie auth** (JWT never exposed to browser JS)
  - Login, Register, Profile, 3-pane Genie Workspace with streaming chat, collapsible MCP tool trace, live Cart, Order Preview (+ `> ₹2,000` ack checkbox), and Order Tracking stepper

- [x] **Day 4 — Evaluation Framework, Security Hardening & Deployment Docs:**
  - `evaluations/run_evals.py` + `evaluations/metrics.py` supporting `--mode deterministic` (40/40 intents passing, **0** safety violations, **3.48** avg tool calls, **656 ms** avg latency against real `/mcp`) and `--mode live` (honestly reports `LLM_NOT_CONFIGURED` until `LLM_API_KEY` is added)
  - Dedicated security test suite (`test_day4_security.py`) — total backend suite **`41/41` passing**
  - `npm audit` findings documented (2 transitive Next.js 15 / PostCSS build-time warnings; no breaking major bump)
  - Playwright E2E config/smoke spec added (`frontend/playwright.config.ts`)
  - Full production guide in [DEPLOYMENT.md](./DEPLOYMENT.md)

### Pending Milestones (Day 5 — Final Delivery)
- [ ] Add `LLM_API_KEY` in `backend/.env` & run `--mode live` evals for real provider token/cost metrics
- [ ] Deploy backend + `/mcp` (Render/Railway) and frontend (Vercel), verify live link in incognito window
- [ ] Install Playwright locally if running browser E2E (`npm install -D @playwright/test`)
- [ ] Final AI usage log + 3-line submission summary before **Dec 26, 2026, 11:59 PM IST**

See [DAY2_IMPLEMENTATION.md](./DAY2_IMPLEMENTATION.md), [DAY3_IMPLEMENTATION.md](./DAY3_IMPLEMENTATION.md), [DAY4_IMPLEMENTATION.md](./DAY4_IMPLEMENTATION.md), and [DEPLOYMENT.md](./DEPLOYMENT.md) for full details.

---

## Tech Stack

- **Runtime:** Python 3.12+
- **API Framework:** FastAPI + Uvicorn + Pydantic v2 (`pydantic-settings`)
- **MCP Server:** Official Python MCP SDK (`mcp 1.30.0`, Streamable HTTP at `/mcp`)
- **Database / ORM:** PostgreSQL (`psycopg[binary]`, Neon 18.7) + SQLAlchemy 2.x + Alembic *(SQLite local dev/test fallback)*
- **Security:** `bcrypt` + `PyJWT` (`HS256`) + SHA-256 token & confirmation-code hashing
- **Testing:** `pytest` + `httpx` / `TestClient` + official `mcp.client.streamable_http`

---

## Local Setup (Windows PowerShell)

### Prerequisites
- Python **3.11+** (verified with `3.12.10`)
- Git
- *(Optional for Day 1 local dev)* PostgreSQL URL (e.g., Neon or Supabase) — if unset, backend uses local `backend/twiggy_dev.db` SQLite fallback automatically.

### 1. Create & activate virtual environment
Run from `E:\TWIGGY\backend`:
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 2. Configure environment variables
Copy the example env file and set your own `SECRET_KEY` (and `DATABASE_URL` if using PostgreSQL):
```powershell
Copy-Item .env.example .env
.\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(48))"
```
> **Never commit `.env` or real credentials.** Root `.env.example` and `backend/.env.example` contain placeholders only.

### 3. Run Alembic migrations
Run from `E:\TWIGGY\backend`:
```powershell
.\.venv\Scripts\alembic.exe upgrade head
```

### 4. Seed the dataset (idempotent)
Run from `E:\TWIGGY\backend`:
```powershell
.\.venv\Scripts\python.exe -m seed.seed_db
```
Running this command a second time inserts `0` new rows and reports `0` duplicates / `0` invalid records.

### 5. Start the API server
Run from `E:\TWIGGY\backend`:
```powershell
.\.venv\Scripts\uvicorn.exe app.main:app --reload --port 8000
```
- Interactive Swagger docs: `http://127.0.0.1:8000/docs`
- Health check: `http://127.0.0.1:8000/health`

### 6. Run automated tests
Run from `E:\TWIGGY\backend`:
```powershell
.\.venv\Scripts\pytest.exe
```

---

## API Endpoints (Day 1 + Day 2)

| Method | Endpoint | Auth | Purpose |
| :--- | :--- | :---: | :--- |
| `GET` | `/health` | No | Application health + seeded counts |
| `GET` | `/api/health` | No | API-prefixed health alias |
| `POST` | `/api/auth/register` | No | Register a new user & receive JWT |
| `POST` | `/api/auth/login` | No | Login with email/password & receive JWT |
| `GET` | `/api/auth/me` | Bearer | Current authenticated user |
| `POST` | `/api/auth/logout` | Bearer | Revoke current token |
| `GET` | `/api/profile` | Bearer | Retrieve current user's profile |
| `PUT` | `/api/profile` | Bearer | Update current user's profile |
| `PATCH` | `/api/profile` | Bearer | Partial update of current user's profile |
| `POST` | `/api/eval/token` | No | Official evaluation-token contract |
| `GET` | `/api/restaurants` | Optional | Search & filter restaurants (city, cuisine, veg/jain, price, rating, ETA, open) |
| `GET` | `/api/restaurants/{restaurant_id}` | Optional | Restaurant details + deterministic ETA + untrusted description flag |
| `GET` | `/api/restaurants/{restaurant_id}/menu` | Optional | Menu dishes + dietary/allergen metadata + per-user safety flags |
| `GET` | `/api/cart` | Bearer | View active cart with Decimal totals, ETA & warnings |
| `POST` | `/api/cart/items` | Bearer | Add dish (enforces all guardrails + single-restaurant rule) |
| `PATCH` | `/api/cart/items/{item_id}` | Bearer | Update quantity (re-runs guardrails, invalidates confirmations) |
| `DELETE` | `/api/cart/items/{item_id}` | Bearer | Remove cart item |
| `DELETE` | `/api/cart` | Bearer | Clear cart |
| `POST` | `/api/orders/preview` | Bearer | Validate cart, compute Decimal total/ETA, generate `confirmation_id` |
| `POST` | `/api/orders` | Bearer | Place order transactionally with `confirmation_id` (+ high-value ack > ₹2,000) |
| `GET` | `/api/orders` | Bearer | List authenticated user's orders |
| `GET` | `/api/orders/{order_id}` | Bearer | Track order by `id` or `order_number` (owner-only) |
| `POST` | `/api/orders/{order_id}/cancel` | Bearer | Cancel eligible order (`PLACED` or `ACCEPTED`) |
| `POST` | `/api/orders/{order_id}/advance` | Bearer | Deterministic order lifecycle simulator step |
| `POST/GET/DELETE` | `/mcp` | Bearer | Remote **Streamable HTTP MCP server** (8 exact tools) |

### Evaluation Token Contract

```http
POST /api/eval/token
Content-Type: application/json

{
  "diet": "veg",
  "allergens": ["peanuts"],
  "city": "Gurugram",
  "budget": 500
}
```

Response (`200 OK`):

```json
{
  "token": "<signed_jwt_bearer_token>"
}
```

Supported `diet` values: `veg`, `jain`, `eggetarian`, `nonveg`. Allergens are normalized to singular canonical forms (`"peanuts"` → `"peanut"`). Every call creates a **brand-new isolated evaluation user**.

---

## Known Limitations & Environment Notes
- **Live database:** Verified against **Neon PostgreSQL 18.7** (`backend/.env`, gitignored; revision `c2d9a1e4f801`). `config.py` automatically normalizes `postgres://` / `postgresql://` URLs to `postgresql+psycopg://`.
- **Automated tests:** `pytest` enforces hard SQLite isolation (`backend/tests/conftest.py`) so running tests never modifies Neon.
- **Verify Neon anytime:**
  ```powershell
  Set-Location E:\TWIGGY\backend
  .\.venv\Scripts\python.exe scripts/verify_postgres.py
  ```
- **Connect MCP Inspector** to `http://127.0.0.1:8000/mcp` (Transport: **Streamable HTTP**, Header: `Authorization: Bearer <token>`) using `npx @modelcontextprotocol/inspector`.
- **Scheduled next (Days 3–5):** Genie conversational AI agent (calling the same 8 MCP tools), Next.js web UI with SSE streaming & live cart, `evaluations/run_evals.py` on 25+ intents, and public cloud deployment.
