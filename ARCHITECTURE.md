# Architecture — Twiggy Genie

> **India AI Open 2026 | Round 2: Build | AI Engineer Track**
> Current state: **Day 2 Complete** (Commerce API, deterministic guardrails, Decimal pricing, transactional order confirmation, lifecycle simulator, and remote Streamable HTTP MCP Server at `/mcp`).

---

## 1. High-Level System Architecture

```mermaid
flowchart LR
    subgraph Clients["Clients (Day 2-3)"]
        WEB["Genie Web App (Next.js)"]
        EXT["External MCP Clients (Claude Desktop / Cursor / MCP Inspector)"]
        EVAL["Automated Evaluation Harness"]
    end

    subgraph Backend["Single FastAPI Backend (backend/)"]
        API["REST API (/health, /api/auth/*, /api/profile, /api/eval/token)"]
        MCP["MCP Server (/mcp — Day 2, Streamable HTTP)"]
        SVC["Shared Services (auth_service, Day 2 commerce/guardrails)"]
        SIM["Order Status Simulator (Day 2)"]
    end

    DB[("PostgreSQL in Prod / SQLite Dev Fallback")]

    WEB -->|"HTTPS + Bearer JWT"| API
    EXT & EVAL -->|"HTTPS + Bearer JWT"| MCP
    API --> SVC
    MCP -->|"Calls exact same services"| SVC
    SIM --> DB
    SVC --> DB
```

**Design principle:** Avoid unnecessary microservices. The REST API, remote MCP server (`/mcp`), and Genie agent share **one service layer** and **one database**, guaranteeing identical dietary/allergen guardrails and transactional order confirmation everywhere.

---

## 2. Database Entities & Relationships

### Implemented Tables (Day 1 Foundation)

| Table | Primary Key | Purpose & Key Constraints |
| :--- | :--- | :--- |
| `users` | `id` (UUID str) | Authenticated users and isolated eval users (`is_eval=True`). Stores email (unique), bcrypt `password_hash`, `full_name`, `city`, `address_text`, `lat`/`lng`, `diet`, `allergens` (JSON array), `default_budget`, UTC `created_at`/`updated_at`. |
| `addresses` | `id` (UUID str) | Per-user delivery addresses (`user_id` FK → `users.id`, `label`, `address_line`, `city`, `lat`/`lng`, `is_default`, UTC `created_at`). Default address created automatically on signup and eval-token issuance. |
| `auth_tokens` | `id` (UUID str) | Server-side registry of issued JWTs (`token_hash` SHA-256 unique, `user_id` FK, `label` `session`/`eval`, `expires_at`, `revoked_at`). Enables logout revocation and strict user lookup. |
| `restaurants` | `id` (`R001`–`R120`) | Preserves exact dataset IDs, city, cuisine, raw untrusted `description`, `lat`/`lng`, `rating` (`0–5`), `open_hours`, `is_open`, `price_band` (`1–4`). |
| `dishes` | `id` (`D0001`–`D3000`) | Preserves exact dataset IDs, `restaurant_id` FK → `restaurants.id`, `name`, `veg_type` (`veg`/`egg`/`nonveg`), `jain_friendly`, `spice_level` (**`0–5`**, verified from data), `allergens` (JSON array), `price`, `prep_minutes`, `rating`, `is_available`. |

### Planned / Pre-scaffolded Commerce Tables (Day 2+)
To keep future migrations clean, the ORM also defines foundational models (activated with business logic on Day 2–3):
- `carts` & `cart_items` — one active cart per user (`user_id` unique), optimistic `version` counter, single-restaurant enforcement.
- `order_confirmations` — server-side CSPRNG confirmation codes (`cnf_...`), bound to `user_id`, `cart_hash`, `total_amount`, `expires_at`, `consumed_at`, `invalidated_at`.
- `orders`, `order_items`, `order_status_events` — exact lifecycle `PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED` (plus `CANCELLED` from `PLACED`/`ACCEPTED`).
- `conversations` & `messages` — multi-turn Genie chat history, tool-call traces, latency, token counts, and cost metadata.

---

## 3. Authentication & Token Flow

1. **Password Security:** Passwords are hashed using `bcrypt` directly (never `passlib`, avoiding Python 3.12 compatibility issues) with configurable cost factor (`BCRYPT_ROUNDS`, default `12`). Password hashes are never returned in any API schema.
2. **JWT + Server-Side Revocation:**
   - Every login, registration, and `POST /api/eval/token` call issues a signed JWT (`HS256`, configurable via `JWT_ALGORITHM` and `ACCESS_TOKEN_EXPIRE_MINUTES`) containing `sub` (`user.id`), `jti`, `typ` (`session`/`eval`), `iat`, and `exp`.
   - The SHA-256 hash of the token is persisted in `auth_tokens`.
   - On every protected request (`Authorization: Bearer <token>`), `authenticate_bearer_token()`:
     1. Verifies JWT signature, algorithm, and expiration.
     2. Looks up the SHA-256 hash in `auth_tokens` and rejects revoked/missing tokens.
     3. Verifies `claims["sub"] == record.user_id` and resolves the `User` row.
3. **Why Hybrid JWT + `auth_tokens`?** Stateless signature verification catches tampering fast, while the DB record enables instant logout revocation and guarantees MCP Bearer tokens always map to an exact, verified, isolated user row.

---

## 4. Official Evaluation-Token Flow (`POST /api/eval/token`)

```mermaid
sequenceDiagram
    participant Eval as Automated Eval / MCP Client
    participant API as POST /api/eval/token
    participant Svc as auth_service.create_eval_user_and_token
    participant DB as Database

    Eval->>API: {"diet":"veg","allergens":["peanuts"],"city":"Gurugram","budget":500}
    API->>API: Pydantic validates diet/budget/city & normalizes allergens ("peanuts" -> "peanut")
    API->>Svc: create_eval_user_and_token(db, payload)
    Svc->>DB: INSERT fresh User (is_eval=True, unique synthetic email)
    Svc->>DB: INSERT default Address row (city centroid if known)
    Svc->>DB: INSERT AuthToken (SHA-256 hash of signed JWT)
    DB-->>Svc: Committed
    Svc-->>API: signed JWT token
    API-->>Eval: 200 OK {"token": "<jwt>"}
```

- **Isolation guarantee:** Every call creates a brand-new `users` row — evaluation accounts are never reused.
- **Exact contract:** Response body contains **only** `{"token": "..."}` (no internal user IDs or profile leaks).
- **MCP readiness:** The exact same `authenticate_bearer_token()` function will authenticate `/mcp` requests on Day 2.

---

## 5. Dataset Seeding Flow (`backend/seed/seed_db.py`)

1. Loads `backend/seed/data/restaurants.json` and `backend/seed/data/dishes.json`.
2. Validates every restaurant (required fields, coordinate presence, `price_band` 1–4, `rating` 0–5, duplicate ID check).
3. Upserts valid restaurants preserving exact IDs (`R001`–`R120`) and raw `description` values (treated as untrusted data).
4. Validates every dish (required fields, valid `veg_type`, valid `restaurant_id` FK, `spice_level` 0–5, non-negative `price`/`prep_minutes`, `rating` 0–5, duplicate ID check).
5. Normalizes `allergens` to canonical singular keys and upserts valid dishes preserving exact IDs (`D0001`–`D3000`).
6. Reports real counts (`processed`, `inserted`, `updated`, `invalid`, `duplicate`) and commits transactionally. Running twice produces `0` inserts and `0` duplicates.

---

## 6. Key Design Decisions & Trade-offs

| Decision | Choice | Rationale |
| :--- | :--- | :--- |
| **Profile storage** | Core preference fields on `users` + normalized `addresses` table | Eliminates extra joins/null-profile bugs on every guardrail check while supporting multiple delivery addresses. |
| **Database portability** | PostgreSQL (`psycopg`) in prod + SQLite fallback for local dev/tests | Uses standard SQLAlchemy 2.x types (`String(36)` UUIDs, `JSON`) so tests run fast without Docker while migrations work cleanly on Postgres. |
| **Direct `bcrypt` vs. `passlib`** | Direct `bcrypt` | `passlib` breaks with `bcrypt >= 4.1` on Python 3.12; calling `bcrypt` directly is simpler, faster, and actively maintained. |
| **Untrusted restaurant copy** | Store raw verbatim; flag with `detect_prompt_injection_signals()` | Preserves original dataset fidelity while letting Day 2/3 wrap restaurant text as untrusted data and enforce rules purely in backend code. |
| **Token design** | Signed JWT + SHA-256 hash in `auth_tokens` | Satisfies JWT auth requirements **and** enables revocation + strict per-user MCP isolation. |
| **Order confirmation (Day 2)** | Server-side DB row bound to `(user_id, cart_hash)` | Prevents LLMs or injected descriptions from placing unconfirmed, duplicated, stale, or cross-user orders. |

---

## 7. Planned Next Phases

- **Day 2:** Deterministic Haversine ETA, pricing rules, code-level guardrails (`allergens`, diet matrix, closed restaurants, `> ₹2,000` gate), cart/order APIs, lifecycle simulator, and remote **Streamable HTTP MCP server (`/mcp`)** exposing the 8 exact tools.
- **Day 3:** Genie conversational agent using the same 8 MCP tools, multi-turn edits, clarifying questions, SSE streaming + tool trace, and Next.js frontend.
- **Day 4–5:** `evaluations/run_evals.py` on 25+ intents, security trap tests, cloud deployment (Postgres + Backend/MCP + Vercel), final docs & submission.
