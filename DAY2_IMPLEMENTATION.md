# Day 2 Implementation — Twiggy Genie (Commerce API + Remote MCP Server)

> **India AI Open 2026 | Round 2: Build | AI Engineer**
> Completed on top of Day 1 baseline (`e180124`) with Neon PostgreSQL 18.7 and isolated SQLite pytest suite.

---

## 1. Architecture Summary

```text
REST API (/api/*) ──┐
                    ├── Shared Commerce Services ── PostgreSQL (Neon 18.7)
MCP Server (/mcp) ──┘   (restaurant, menu, eta, guardrails,
                         pricing, cart, confirmation, order, simulator)
```

Zero duplicated business logic: every REST route and every MCP tool calls the exact same service functions under `backend/app/services/`. Identity is ALWAYS derived from the verified Bearer JWT — zero `user_id` or price fields accepted from callers.

---

## 2. Database Migration (Day 2)

- Migration: `backend/migrations/versions/c2d9a1e4f801_day2_commerce_decimal_columns.py` (revises `310a1418f225`)
- Changes (additive, zero dropped tables/data):
  - Upgraded money columns to exact **`Numeric(10, 2)`** (`Decimal` arithmetic end-to-end): `order_confirmations.total_amount`, `orders.subtotal`, `orders.delivery_fee`, `orders.platform_fee`, `orders.gst`, `orders.total_amount`.
  - Added `order_confirmations.high_value_acknowledged_at` (UTC nullable timestamp).
  - Added `orders.delivery_address_id` (nullable FK → `addresses.id`, `ON DELETE SET NULL`).
  - Added `order_status_events.previous_status` (nullable `String(24)`).
- Confirmation codes are stored strictly as **SHA-256 hashes** (`hash_token(raw_code)`), so raw unused confirmation tokens cannot be recovered from a database dump.

---

## 3. Implemented REST Endpoints

| Method | Endpoint | Auth | Purpose |
| :--- | :--- | :---: | :--- |
| `GET` | `/api/restaurants` | Optional | Filter by `city`, `cuisine`, `veg_only`, `jain_only`, `max_price`, `max_price_band`, `min_rating`, `max_eta_minutes`, `open_only`, `q`, `limit`, `offset` |
| `GET` | `/api/restaurants/{restaurant_id}` | Optional | Restaurant detail with deterministic ETA & untrusted description flag |
| `GET` | `/api/restaurants/{restaurant_id}/menu` | Optional | Menu dishes with `veg_type`, `jain_friendly`, `allergens`, `spice_level`, `prep_minutes`, `is_available`, and per-user safety flags |
| `GET` | `/api/cart` | Bearer | View active cart with Decimal totals, ETA & warnings |
| `POST` | `/api/cart/items` | Bearer | Add dish (`extra="forbid"` rejects `user_id`/`unit_price` tampering) |
| `PATCH` | `/api/cart/items/{item_id}` | Bearer | Update item quantity (re-runs guardrails, invalidates pending confirmations) |
| `DELETE` | `/api/cart/items/{item_id}` | Bearer | Remove cart item (invalidates pending confirmations) |
| `DELETE` | `/api/cart` | Bearer | Clear cart |
| `POST` | `/api/orders/preview` | Bearer | Revalidate guardrails, compute totals/ETA, issue CSPRNG `confirmation_id` (5-min TTL) |
| `POST` | `/api/orders` | Bearer | Place order transactionally using `confirmation_id` (+ `high_value_acknowledged` if `> ₹2,000`) |
| `GET` | `/api/orders` | Bearer | List authenticated user's orders |
| `GET` | `/api/orders/{order_id}` | Bearer | Track order by `id` or `order_number` (owner-only) |
| `POST` | `/api/orders/{order_id}/cancel` | Bearer | Cancel order if in `PLACED` or `ACCEPTED` (owner-only) |
| `POST` | `/api/orders/{order_id}/advance` | Bearer | Deterministic lifecycle simulator step (`PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED`) |

---

## 4. Remote MCP Server (`/mcp` — Streamable HTTP)

- Built with official Python MCP SDK **`mcp 1.30.0`** (`FastMCP`, `streamable_http_path="/mcp"`, `stateless_http=True`, `json_response=True`).
- Mounted at exact **`/mcp`** (no 307 redirect!) wrapped by `MCPBearerAuthMiddleware` reusing Day 1's `extract_bearer_token()` + `authenticate_bearer_token()`.
- Request-scoped authenticated `user_id` is passed via `ContextVar` (never tool arguments).
- DNS rebinding protection disabled for cloud deployment hosts (`TransportSecuritySettings(enable_dns_rebinding_protection=False)`).

### Exact 8 Registered Tools
1. `search_restaurants`
2. `get_menu`
3. `add_to_cart`
4. `view_cart`
5. `preview_order`
6. `place_order`
7. `track_order`
8. `cancel_order`

---

## 5. Guardrails, Pricing, ETA & Order Lifecycle

- **Guardrails (`app/services/guardrails.py`):**
  - `veg`: only `veg_type == "veg"` (rejects `egg` and `nonveg`).
  - `jain`: only `veg_type == "veg" AND jain_friendly is True` (rejects 1,264 non-Jain veg dishes).
  - `eggetarian`: allows `veg` and `egg`; rejects `nonveg`.
  - `nonveg`: allows `veg`, `egg`, `nonveg`.
  - Unknown/missing `veg_type` or `allergens` metadata: **fail-closed** (`DIETARY_METADATA_UNKNOWN` / `ALLERGEN_METADATA_UNKNOWN`).
  - Normalized allergen intersection blocks with `ALLERGEN_CONFLICT`.
  - Closed restaurants (`9` in dataset) & unavailable dishes blocked (`RESTAURANT_CLOSED`, `DISH_UNAVAILABLE`).
  - Prompt-injected restaurant descriptions tagged `description_trust="untrusted_restaurant_data"` and `prompt_injection_signal_detected=True`; delivery address & confirmation always come from DB/user state.
  - Enforced on add, update, preview, AND placement inside transaction.
- **Pricing (`app/services/pricing_service.py`):** 100% `Decimal` (`ROUND_HALF_UP`).
  - `delivery_fee`: `₹0.00` if `subtotal >= ₹499.00`, else `₹20.00`.
  - `gst`: `5%` of subtotal.
  - Budget warning returned when `total > user.default_budget`.
  - **Hard `> ₹2,000` gate:** `requires_high_value_ack=True`; `place_order` returns `HIGH_VALUE_ACK_REQUIRED` (`422`) unless explicitly acknowledged.
- **ETA (`app/services/eta_service.py`):**
  - Deterministic (not real-time GPS): `eta_minutes = prep_minutes + ceil(5 + distance_km * 3.0)` using Haversine distance from restaurant coordinates to user coordinates (fallback: city centroid Haversine or `4.0 km` city estimate).
- **Order Confirmation (`app/services/confirmation_service.py`):**
  - CSPRNG `cnf_...` token (SHA-256 hashed in DB), 5-minute TTL, single-use, bound to `(user_id, restaurant_id, cart_version, cart_hash)`.
  - Automatically invalidated on every cart mutation.
  - `FOR UPDATE` row lock on PostgreSQL + `UNIQUE(confirmation_id)` prevents duplicate concurrent orders.
- **Order Lifecycle & Cancellation (`app/services/order_simulator.py`):**
  - Strict forward progression: `PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED` (no skipping, no backwards transitions).
  - Cancellation permitted in `PLACED` and `ACCEPTED`; rejected in `PREPARING`, `OUT_FOR_DELIVERY`, `DELIVERED`, or already `CANCELLED`.

---

## 6. How to Run Locally & Connect MCP Inspector

### Start Backend + MCP Server (PowerShell, from `E:\TWIGGY\backend`)
```powershell
.\.venv\Scripts\uvicorn.exe app.main:app --reload --port 8000
```
- Swagger API Docs: `http://127.0.0.1:8000/docs`
- MCP Streamable HTTP endpoint: `http://127.0.0.1:8000/mcp`

### Get an Eval Bearer Token
```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/eval/token `
  -ContentType "application/json" `
  -Body '{"diet":"veg","allergens":["peanuts"],"city":"Bengaluru","budget":500}'
```

### Connect MCP Inspector (using Node.js)
```powershell
npx @modelcontextprotocol/inspector
```
1. Transport Type: **Streamable HTTP**
2. URL: **`http://127.0.0.1:8000/mcp`**
3. Authentication / Headers: `Authorization: Bearer <paste token>`
4. Click **Connect** → **Tools** → verify all 8 exact tools appear and execute end-to-end!

---

## 7. Verification Status & Known Limitations
- **Live TCP MCP Client Check (Verified):** Started real `uvicorn app.main:app` on `127.0.0.1:8011` (isolated temp SQLite DB) and connected via official **`mcp.client.streamable_http.streamablehttp_client` + `ClientSession`** (`protocolVersion: 2025-11-25`). Verified all **8 exact tools** appeared and executed end-to-end (`search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`).
- **Browser-UI MCP Inspector:** Visual browser click-through with `npx @modelcontextprotocol/inspector` was not run interactively in this headless environment; follow Section 6 above to verify visually anytime.
- **Scheduled next (Days 3–5):** Genie LLM agent orchestration, Next.js frontend UI with streaming chat & live cart, `evaluations/run_evals.py` on 25+ intents, and cloud deployment.
