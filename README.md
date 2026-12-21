# Twiggy Genie

> **Order food from any AI assistant, over MCP.**
> Built for **India AI Open 2026 — Round 2: Build (AI Engineer)**.

Twiggy Genie is an AI-powered food ordering platform composed of three interconnected components sharing a single business-logic and guardrail layer:

1. **Twiggy Commerce API** — FastAPI + PostgreSQL (with SQLite dev/test fallback) backend for authentication, profiles, restaurant search with deterministic ETA, menus, carts, guardrails, transactional order confirmation, and an order-status lifecycle simulator.
2. **Twiggy MCP Server** *(Day 2)* — Remote **Streamable HTTP** MCP server at `/mcp` with per-user Bearer authentication and the 8 required tools: `search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`.
3. **Genie Web App** *(Day 3)* — Next.js conversational ordering interface powered by the **exact same 8 MCP tools**, with streaming replies, visible tool-call traces, live cart panel, and order tracking.

### Documentation
- [PROJECT_KNOWLEDGE.md](./PROJECT_KNOWLEDGE.md) — Complete competition blueprint & roadmap
- [DATASET_ANALYSIS.md](./DATASET_ANALYSIS.md) — Direct audit of `twiggy_genie_v1` (counts, types, discrepancies, 8 prompt injections)
- [ARCHITECTURE.md](./ARCHITECTURE.md) — Backend architecture, schema, auth/JWT, eval-token flow, and design trade-offs

---

## Day 1 Status — Implemented & Verified

- [x] Dataset inspected and documented in `DATASET_ANALYSIS.md` (`120` restaurants, `3,000` dishes, `40` intents)
- [x] Clean modular FastAPI backend (`backend/app/`) with SQLAlchemy 2.x & Pydantic v2
- [x] Database models & Alembic migrations (`users`, `addresses`, `auth_tokens`, `restaurants`, `dishes` + pre-scaffolded Day 2 commerce/conversation tables)
- [x] Idempotent, validating seed script (`backend/seed/seed_db.py`) preserving original IDs (`R001`–`R120`, `D0001`–`D3000`)
- [x] Secure authentication: `bcrypt` password hashing + signed JWT Bearer tokens backed by `auth_tokens` revocation registry
- [x] User profile retrieval/update (`GET /api/auth/me`, `GET/PUT/PATCH /api/profile`)
- [x] Official evaluation-token endpoint: **`POST /api/eval/token`** (creates fresh isolated user per call, returns `{"token": "..."}`)
- [x] Automated `pytest` suite covering health, seed integrity, auth, profiles, JWT tampering/revocation, and eval-token isolation

### Pending Milestones
- [ ] **Day 2 (M2, M3, M5):** Restaurant search + deterministic ETA, menu, cart, guardrails, order lifecycle simulator, remote Streamable HTTP MCP server (`/mcp`)
- [ ] **Day 3 (M4, G1):** Genie agent + Next.js web UI
- [ ] **Day 4–5 (M6, G3):** `evaluations/run_evals.py` on 25+ intents, deployment, final submission

---

## Tech Stack (Day 1)

- **Runtime:** Python 3.12+
- **API Framework:** FastAPI + Uvicorn + Pydantic v2 (`pydantic-settings`)
- **Database / ORM:** PostgreSQL (`psycopg[binary]`) + SQLAlchemy 2.x + Alembic *(SQLite local dev/test fallback)*
- **Security:** `bcrypt` + `PyJWT` (`HS256`) + SHA-256 token registry
- **Testing:** `pytest` + `httpx` / `TestClient`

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

## Day 1 API Endpoints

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
- **Live database:** Verified against **Neon PostgreSQL 18.7** (`backend/.env`, gitignored). `config.py` automatically normalizes `postgres://` / `postgresql://` URLs to `postgresql+psycopg://`.
- **Automated tests:** `pytest` enforces hard SQLite isolation (`backend/tests/conftest.py`) so running tests never modifies Neon.
- **Verify Neon anytime:**
  ```powershell
  Set-Location E:\TWIGGY\backend
  .\.venv\Scripts\python.exe scripts/verify_postgres.py
  ```
- Restaurant search, menus, carts, orders, guardrails, order simulator, MCP server (`/mcp`), Genie agent, frontend, and eval runner are scheduled for Days 2–5.
