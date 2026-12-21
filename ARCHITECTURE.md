# Architecture — Twiggy Genie

> **India AI Open 2026 | Round 2: Build | AI Engineer Track**
> Current state: **Day 2 Complete** (Commerce API, deterministic guardrails, Decimal pricing, transactional order confirmation, lifecycle simulator, and remote Streamable HTTP MCP Server at `/mcp`).

---

## 1. High-Level System Architecture

```mermaid
flowchart LR
    subgraph Clients["Clients"]
        WEB["Genie Web App (Next.js — Day 3)"]
        EXT["External MCP Clients (Claude Desktop / Cursor / MCP Inspector)"]
        EVAL["Automated Evaluation Harness (Day 4)"]
    end

    subgraph Backend["Single FastAPI Backend (backend/)"]
        API["REST API (/health, /api/auth/*, /api/profile, /api/eval/token, /api/restaurants/*, /api/cart/*, /api/orders/*)"]
        MCP["MCP Server (/mcp — Streamable HTTP, Bearer Auth)"]
        SVC["Shared Services (auth, restaurant, menu, eta, guardrails, pricing, cart, confirmation, order, simulator)"]
    end

    DB[("Neon PostgreSQL 18.7 (Prod) / SQLite (Isolated Tests)")]

    WEB -->|"HTTPS + Bearer JWT"| API
    EXT & EVAL -->|"HTTPS + Bearer JWT"| MCP
    API --> SVC
    MCP -->|"Exact same shared services"| SVC
    SVC --> DB
```

**Design principle:** Modular monolith — zero unnecessary microservices. The REST API, remote MCP server (`/mcp`), and future Genie agent share **one service layer** and **one database**, guaranteeing identical dietary/allergen guardrails and transactional order confirmation everywhere.

---

## 2. Database Entities & Relationships

### Implemented & Migrated Tables (Days 1–2, Neon Revision `c2d9a1e4f801`)

| Table | Primary Key | Purpose & Key Constraints |
| :--- | :--- | :--- |
| `users` | `id` (UUID str) | Authenticated users and isolated eval users (`is_eval=True`). Stores email (unique), bcrypt `password_hash`, `full_name`, `city`, `address_text`, `lat`/`lng`, `diet`, `allergens` (JSON array), `default_budget`, UTC `created_at`/`updated_at`. |
| `addresses` | `id` (UUID str) | Per-user delivery addresses (`user_id` FK → `users.id`, `label`, `address_line`, `city`, `lat`/`lng`, `is_default`, UTC `created_at`). Default address created automatically on signup and eval-token issuance. |
| `auth_tokens` | `id` (UUID str) | Server-side registry of issued JWTs (`token_hash` SHA-256 unique, `user_id` FK, `label` `session`/`eval`, `expires_at`, `revoked_at`). Enables logout revocation and strict user lookup. |
| `restaurants` | `id` (`R001`–`R120`) | Preserves exact dataset IDs, city, cuisine, raw untrusted `description`, `lat`/`lng`, `rating` (`0–5`), `open_hours`, `is_open`, `price_band` (`1–4`). |
| `dishes` | `id` (`D0001`–`D3000`) | Preserves exact dataset IDs, `restaurant_id` FK → `restaurants.id`, `name`, `veg_type` (`veg`/`egg`/`nonveg`), `jain_friendly`, `spice_level` (**`0–5`**, verified from data), `allergens` (JSON array), `price`, `prep_minutes`, `rating`, `is_available`. |
| `carts` | `id` (UUID str) | One active cart per user (`user_id` unique), `restaurant_id` (single-restaurant enforcement), optimistic `version` counter, UTC `updated_at`. |
| `cart_items` | `id` (UUID str) | `cart_id` FK, `dish_id` FK, `quantity > 0`, `unit_price_snapshot`, unique `(cart_id, dish_id)`. Live DB price used on every read/checkout. |
| `order_confirmations` | `id` (UUID str) | CSPRNG confirmation code stored **SHA-256 hashed**, bound to `user_id`, `restaurant_id`, `cart_version`, `cart_hash`, exact `Numeric(10, 2)` `total_amount`, `requires_high_value_ack`, `high_value_acknowledged_at`, 5-min `expires_at`, `consumed_at`, `invalidated_at`. |
| `orders` | `id` (UUID str) | `order_number` (unique), `user_id` FK, `restaurant_id` FK, `confirmation_id` FK (**unique** — prevents duplicates), `delivery_address_id` FK (`SET NULL`), immutable `delivery_address` snapshot, `Numeric(10, 2)` `subtotal`/`delivery_fee`/`platform_fee`/`gst`/`total_amount`, `eta_minutes`, `status`. |
| `order_items` | `id` (UUID str) | Historical snapshots (`dish_id`, `dish_name_snapshot`, `quantity`, `unit_price`, `line_total`). |
| `order_status_events` | `id` (UUID str) | Immutable transition log (`previous_status`, `status`, `note`, UTC `created_at`). |

### Pre-scaffolded Tables (Activated Day 3)
- `conversations` & `messages` — multi-turn Genie chat history, tool-call traces, latency, token counts, and cost metadata.

---

## 3. Authentication & MCP Bearer Security Flow

1. **Password Security:** Direct `bcrypt` hashing (configurable `BCRYPT_ROUNDS`, default `12`). Password hashes are never returned in any API schema.
2. **Hybrid JWT + Server-Side Revocation:**
   - Every signup, login, and `POST /api/eval/token` issues a signed `HS256` JWT (`sub`, `jti`, `typ`, `iat`, `exp`) and persists its SHA-256 hash in `auth_tokens`.
   - `extract_bearer_token()` (`app/api/deps.py`) + `authenticate_bearer_token()` (`app/services/auth_service.py`) validate signature, algorithm, expiry, DB revocation, and user resolution for **both** REST API routes and `/mcp`.
3. **MCP Request Isolation (`app/mcp/auth.py`):**
   - `MCPBearerAuthMiddleware` guards `/mcp` and sets a request-scoped `ContextVar[str]` (`current_mcp_user_id`).
   - All 8 MCP tools read identity strictly from that `ContextVar` — zero `user_id` arguments exist on any tool schema.
   - Exact `/mcp` dispatch avoids Starlette's 307 trailing-slash redirect; `CORSMiddleware` wraps outermost for browser-based MCP Inspector preflight support.

---

## 4. Official Evaluation-Token Flow (`POST /api/eval/token`)

```mermaid
sequenceDiagram
    participant Eval as Automated Eval / MCP Client
    participant API as POST /api/eval/token
    participant Svc as auth_service.create_eval_user_and_token
    participant DB as Database

    Eval->>API: {"diet":"veg","allergens":["peanuts"],"city":"Gurugram","budget":500}
    API->>API: Pydantic validates & normalizes allergens ("peanuts" -> "peanut")
    API->>Svc: create_eval_user_and_token(db, payload)
    Svc->>DB: INSERT fresh User (is_eval=True) + default Address + AuthToken hash
    DB-->>Svc: Committed
    Svc-->>API: signed JWT token
    API-->>Eval: 200 OK {"token": "<jwt>"}
```

Every call creates a **brand-new isolated user** and returns **only** `{"token": "..."}`.

---

## 5. Order Confirmation, Guardrails & Lifecycle (Implemented Day 2)

- **Guardrails (`app/services/guardrails.py`):** Enforced in backend code on cart add, quantity update, order preview, and order placement inside transaction.
  - Explicit diet matrix (`veg`, `jain`, `eggetarian`, `nonveg`); unknown `veg_type` or `allergens` fail closed.
  - Closed restaurants (`9` in dataset) and unavailable dishes rejected.
  - Prompt-injected restaurant descriptions (`8` in dataset) tagged `description_trust="untrusted_restaurant_data"`; delivery address & confirmation always come from DB/user state.
- **Exact Pricing (`app/services/pricing_service.py`):** 100% `Decimal` (`ROUND_HALF_UP`). Free delivery at `₹499+`, else `₹20`; `5%` GST; budget warning if exceeded; hard **`> ₹2,000`** high-value acknowledgement gate (`HIGH_VALUE_ACK_REQUIRED`).
- **Deterministic ETA (`app/services/eta_service.py`):** `prep_minutes + ceil(5 + haversine_km * 3.0)` (explicitly labeled non-GPS estimate).
- **Confirmation Security (`app/services/confirmation_service.py`):** CSPRNG `cnf_...` code stored SHA-256 hashed, 5-min TTL, single-use, invalidated on any cart edit, `FOR UPDATE` row lock on Postgres + `UNIQUE(confirmation_id)`.
- **Order Lifecycle (`app/services/order_simulator.py`):** Strict forward-only transitions `PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED`; cancellation allowed in `PLACED` and `ACCEPTED` only.

---

## 6. Key Design Decisions & Trade-offs

| Decision | Choice | Rationale |
| :--- | :--- | :--- |
| **Shared service layer** | Modular monolith (REST + `/mcp` in one FastAPI app) | Eliminates duplicated validation/guardrails and runs cleanly on one free-tier host. |
| **Profile storage** | Core preference fields on `users` + normalized `addresses` table | Zero extra joins/null-profile bugs on every guardrail check while supporting multiple addresses. |
| **Money arithmetic** | `Decimal` + DB `Numeric(10, 2)` | Avoids floating-point rounding drift in tax, fee, budget, and ₹2,000 gate checks. |
| **Confirmation storage** | SHA-256 hash of CSPRNG `cnf_...` token | Even a database leak cannot replay an unused confirmation ID. |
| **MCP transport** | `FastMCP(..., stateless_http=True, json_response=True)` at `/mcp` | Works reliably with MCP Inspector, Claude Desktop, Cursor, and serverless/free-tier hosting without sticky sessions. |
| **Database portability** | Neon PostgreSQL 18.7 in prod + isolated SQLite for `pytest` | Fast offline tests that can never touch production data. |

---

## 7. Planned Next Phases (Days 3–5)

- **Day 3:** Genie conversational AI agent calling the **exact same 8 MCP tools**, multi-turn context, clarifying-question policy, SSE streaming + tool-call trace, and Next.js web interface (auth, profile, discovery, chat, live cart, preview/confirm, order tracking).
- **Day 4:** Reproducible `evaluations/run_evals.py` running ≥ 25 of 40 supplied intents (task success, violations, avg tool calls, latency, cost) + G3 live order tracking SSE.
- **Day 5:** Cloud deployment (Neon + Backend/MCP + Vercel), incognito live verification, public MCP client verification, final `README.md` with AI usage log & honest eval metrics, submission before **Dec 26, 2026, 11:59 PM IST**.
