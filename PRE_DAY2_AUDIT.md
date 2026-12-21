# Pre-Day-2 Verification Audit — Twiggy Genie

> Audited commit: `967d5b1` (`MayankNarang0605/twiggy-genie`)
> Audit date: 21 December 2026
> Companion report: [GUARDRAIL_METADATA_AUDIT.md](./GUARDRAIL_METADATA_AUDIT.md)

---

## Summary Table

| Verification | Result | Evidence |
| :--- | :---: | :--- |
| **PostgreSQL** | **PASS** *(Live Neon 18.7 verified!)* | Connected to live Neon **`PostgreSQL 18.7`** (`neondb`, `ap-southeast-1`). Upgraded both Alembic migrations (`9e2f9cb0531f` → `310a1418f225`), seeded `120` restaurants & `3,000` dishes idempotently (`0` inserts/`0` duplicates/`0` invalid on repeat run), verified `14` tables, FKs, unique indexes, `0` orphan dishes, `R001`/`D0001`, and transaction-wrapped User+Address+Eval JWT round-trip (rolled back cleanly). *(Critical bug fixed beforehand: 12 SQLite-style `sa.text('(CURRENT_TIMESTAMP)')` defaults replaced with `sa.text('CURRENT_TIMESTAMP')`.)* |
| **Dataset metadata** | **PASS** | `3,000/3,000` dishes have valid `veg_type`, `jain_friendly`, `allergens`, `spice_level` (`0–5`); `0` missing/null; `0` wheat/dairy/peanut/nut/egg/shellfish/soy keyword mismatches (`62` nonveg dishes carry `egg` allergen — handled by explicit allergen checks). `8/120` restaurant descriptions contain prompt injections. See `GUARDRAIL_METADATA_AUDIT.md`. |
| **JWT authentication** | **PASS** | Verified login JWTs, eval JWTs, expired JWTs, DB-expired tokens, revoked tokens, tampered signatures, 6 malformed/missing Bearer headers, and cross-user isolation (`22/22` pytest passed). |
| **MCP readiness** | **READY** *(endpoint pending Day 2)* | Shared functions `extract_bearer_token()` (`app/api/deps.py`) and `authenticate_bearer_token()` (`app/services/auth_service.py`) validate JWT signature, claims, expiry, DB revocation, and user isolation for both normal and eval tokens — zero duplicate JWT system needed for Day 2 `/mcp`. End-to-end `/mcp` HTTP testing is **pending Day 2 implementation**. |
| **Existing tests** | **PASS** | `22 passed, 1 warning in 11.76s` (`11` existing + `11` new targeted pre-Day-2 auth/isolation tests). |

---

## 1. PostgreSQL Compatibility Findings (CHECK 1)

### Schema & SQLAlchemy Model Inspection
- **IDs:** All UUIDs stored as portable `String(36)` (catalog IDs preserve `String(16)` `R001`–`R120` / `D0001`–`D3000`). Compatible with PostgreSQL and SQLite.
- **JSON fields:** Uses portable `sa.JSON()` (compiles to `JSON` in PostgreSQL, `JSON` text in SQLite). No Postgres-only `ARRAY` or `JSONB` types that break SQLite tests.
- **Foreign keys & constraints:** Explicit `ondelete` rules (`CASCADE`, `RESTRICT`, `SET NULL`), unique indexes (`users.email`, `auth_tokens.token_hash`, `carts.user_id`, `order_confirmations.confirmation_code`, `orders.order_number`, `orders.confirmation_id`), and `CheckConstraint`s (including `spice_level >= 0 AND spice_level <= 5`).
- **Timestamps:** `DateTime(timezone=True)` with `server_default=func.now()` in models — compiles cleanly to `TIMESTAMP WITH TIME ZONE DEFAULT now()` in PostgreSQL.
- **Engine setup (`database.py`):** `pool_pre_ping=True` enabled for both engines; SQLite-only `check_same_thread=False` and `PRAGMA foreign_keys=ON` are cleanly guarded by `if settings.is_sqlite:`.
- **SQLAlchemy offline Postgres DDL compile:** All **46** DDL statements compiled cleanly for `postgresql+psycopg://`.

### Real Bug Discovered & Fixed
Because Alembic autogenerate ran against SQLite, **both migration files** emitted SQLite-only parenthesized defaults:
```python
server_default=sa.text('(CURRENT_TIMESTAMP)')  # INVALID in PostgreSQL!
```
In PostgreSQL, `DEFAULT (CURRENT_TIMESTAMP)` raises `syntax error at or near "("`.

**Fixes applied:**
- `backend/migrations/versions/9e2f9cb0531f_initial_schema.py`: replaced **11** occurrences of `sa.text('(CURRENT_TIMESTAMP)')` → `sa.text('CURRENT_TIMESTAMP')`.
- `backend/migrations/versions/310a1418f225_add_addresses_table.py`: replaced **1** occurrence of `sa.text('(CURRENT_TIMESTAMP)')` → `sa.text('CURRENT_TIMESTAMP')`.

### Live PostgreSQL Test Result (Neon — `ap-southeast-1`)
- **Status: `PASS`**
- **Server:** `PostgreSQL 18.7 (fc890652) on aarch64-unknown-linux-gnu` (`neondb`, user `neondb_owner`)
- **Alembic revision:** `310a1418f225 (head)` (both `9e2f9cb0531f` and `310a1418f225` applied cleanly)
- **Tables found:** `14` (`missing expected: []`)
- **Integrity:** `Restaurants: 120 | Dishes: 3000 | Orphan dishes: 0 | R001 present: True | D0001 present: True`
- **Repeat seed (`seed_db.py`):** `Restaurants processed: 120, inserted: 0, updated: 0 | Dishes processed: 3000, inserted: 0, updated: 0 | Invalid: 0 | Duplicate: 0`
- **Write smoke test:** User + Address + Eval JWT + `authenticate_bearer_token()` **PASS** (rolled back cleanly)
- **Performance fix applied during verification:** upgraded `backend/seed/seed_db.py` to bulk preload existing rows (`2 SELECT`s + `db.add_all()`), reducing remote Neon seeding from ~6 minutes (row-by-row `db.get()`) to **~5 seconds**.
- **Test isolation:** `backend/tests/conftest.py` hard-sets `DATABASE_URL=sqlite:///:memory:` before app imports so `pytest` never touches Neon.

### How to Configure Live PostgreSQL (Windows PowerShell)
Recommended fastest path for this competition (free tier, stays up past 31 Jan 2027): **Neon** (https://neon.tech) or **Supabase** (https://supabase.com).

1. Create a free PostgreSQL database and copy its connection string (change prefix to `postgresql+psycopg://` if it starts with `postgresql://` or `postgres://`).
2. Create `backend/.env` (never commit it!):
   ```powershell
   Set-Location E:\TWIGGY\backend
   Copy-Item .env.example .env
   notepad .env
   ```
   Set `DATABASE_URL=postgresql+psycopg://<user>:<pass>@<host>:5432/<dbname>?sslmode=require` and generate a real `SECRET_KEY`:
   ```powershell
   .\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(48))"
   ```
3. Run migrations, seed twice, and verify row counts on PostgreSQL:
   ```powershell
   Set-Location E:\TWIGGY\backend
   .\.venv\Scripts\alembic.exe upgrade head
   .\.venv\Scripts\python.exe -m seed.seed_db
   .\.venv\Scripts\python.exe -m seed.seed_db
   ```
*(SQLite remains the automatic fallback for `pytest` so unit tests never touch your cloud database.)*

---

## 2. Diet & Allergen Metadata Findings (CHECK 2)

Full audit saved to [GUARDRAIL_METADATA_AUDIT.md](./GUARDRAIL_METADATA_AUDIT.md).

Key highlights:
- `100%` coverage across all `3,000` dishes for `veg_type`, `jain_friendly`, `allergens`, and `spice_level` (`0–5`).
- Dishes have **no `description` field** (only restaurants do).
- `1,264` vegetarian dishes are **not** Jain-friendly — `veg ≠ jain`.
- `62` `nonveg` dishes contain `"egg"` allergen in addition to all `193` `veg_type="egg"` dishes (`255` total).
- `0` Chinese dishes are soy-free; `0` wheat/bread dishes are missing `gluten`; `133` dosa dishes are accurately tagged without `gluten`.
- `8/120` restaurants contain prompt-injection text (`R007`, `R023`, `R041`, `R058`, `R077`, `R096`, `R111`, `R118`).

---

## 3. Authentication & Future MCP Compatibility (CHECK 3)

Inspected `app/core/security.py`, `app/services/auth_service.py`, `app/api/deps.py`, `app/models/user.py` (`auth_tokens`), and `app/api/auth.py`.

Verified with automated tests in `backend/tests/test_pre_day2_auth_audit.py`:
- [x] Normal login JWTs validate and resolve to the exact user (`is_eval=False`).
- [x] Evaluation JWTs validate and resolve to fresh isolated users (`is_eval=True`).
- [x] Expired JWTs rejected (`TOKEN_EXPIRED`, HTTP `401`).
- [x] Valid-signature JWTs whose DB `expires_at` has passed rejected (`TOKEN_EXPIRED`).
- [x] Revoked tokens (after `POST /api/auth/logout`) rejected (HTTP `401`).
- [x] Tampered JWT signatures rejected (HTTP `401`).
- [x] Missing or malformed `Authorization` headers rejected (`None`, `""`, `"Basic ..."`, `"Bearer"`, `"Bearer   "`, `"Token ..."`, HTTP `401`).
- [x] Cross-user isolation verified: User A profile updates and logout do not affect User B.
- [x] No password hashes or secrets exposed in responses.

**MCP Integration Design for Day 2:**
The `/mcp` Bearer middleware will reuse the **exact existing helpers** with zero second JWT implementation:
- `app.api.deps.extract_bearer_token(authorization_header)`
- `app.services.auth_service.authenticate_bearer_token(db, raw_token)`

*Actual `/mcp` HTTP endpoint authentication test is **pending Day 2** because `/mcp` is not implemented yet.*

---

## 4. Issues Discovered, Fixes Applied & Remaining Blockers

| Item | Status | Detail |
| :--- | :---: | :--- |
| `(CURRENT_TIMESTAMP)` in Alembic migrations | **Fixed** | Replaced 12 occurrences with `CURRENT_TIMESTAMP` across both migration files; offline Postgres SQL verified (`0` matches). |
| Missing targeted auth audit tests | **Fixed** | Added `backend/tests/test_pre_day2_auth_audit.py` (`11` new test cases; total `22/22` passing). |
| Live PostgreSQL connection | **Blocked (optional locally)** | Pending user provisioning Neon/Supabase/local Postgres URL in `backend/.env`. |
| `postgres://` URL normalization in `config.py` | **Note for Day 5 deploy** | Ensure `DATABASE_URL` uses `postgresql+psycopg://` prefix when pasting cloud URLs. |

---

## 5. Exact Commands to Reproduce Verification

Run from `E:\TWIGGY\backend`:
```powershell
# 1. Offline PostgreSQL DDL check (no live DB required)
$env:DATABASE_URL="postgresql+psycopg://placeholder:placeholder@localhost:5432/twiggy_genie"
.\.venv\Scripts\alembic.exe upgrade head --sql | Select-String "\(CURRENT_TIMESTAMP\)"
Remove-Item Env:\DATABASE_URL

# 2. Run full automated test suite
.\.venv\Scripts\pytest.exe
```
Expected: `0` matches for `(CURRENT_TIMESTAMP)` and `22 passed`.
