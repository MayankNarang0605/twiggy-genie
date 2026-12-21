# Day 3 Implementation — Twiggy Genie (AI Agent + Next.js Web App)

> **India AI Open 2026 | Round 2: Build | AI Engineer**
> Baseline: `d900d19` (Day 1 + Day 2 + live MCP check).

---

## 1. Architecture Overview

```text
USER
  │
  ▼
NEXT.JS WEB APP (frontend/ — HttpOnly BFF cookie auth, zero tokens in JS)
  │  POST /api/agent/chat/stream (SSE)
  ▼
FASTAPI AGENT API (backend/app/api/agent.py)
  │
  ▼
GENIE AGENT ENGINE (backend/app/agent/orchestrator.py)
  │  Tool-calling loop (OpenAI-compatible provider: Gemini / Groq / OpenRouter / OpenAI)
  ▼
OFFICIAL MCP STREAMABLE HTTP CLIENT (mcp.client.streamable_http)
  │  Authorization: Bearer <user JWT>
  ▼
/mcp SERVER (EXACT 8 MCP TOOLS)
  │
  ▼
SHARED COMMERCE SERVICES & GUARDRAILS
  │
  ▼
NEON POSTGRESQL 18.7 (SQLite isolated in pytest)
```

---

## 2. Backend Agent Components (`backend/app/agent/`)

- **`llm_provider.py`** — Provider-agnostic `OpenAICompatibleLLMProvider` using `httpx.AsyncClient` (works with Gemini, Groq, OpenRouter, OpenAI via `.env` config). Captures token usage & computes USD cost. Cleanly reports `LLM_NOT_CONFIGURED`, `LLM_TIMEOUT`, `LLM_RATE_LIMITED`, `LLM_HTTP_ERROR`, `LLM_MALFORMED`.
- **`mcp_client.py`** — Genuine official **`mcp.client.streamable_http.streamablehttp_client` + `ClientSession`** connecting to `/mcp` with the user's Bearer JWT. Dynamically discovers the 8 exact tools and converts schemas to function definitions. **Never** silently falls back to direct DB/services when `/mcp` fails (`MCP_UNAVAILABLE`).
- **`prompts.py`** — Grounded system prompt injecting only verified user profile fields (`city`, `diet`, `allergens`, `default_budget`, `address_text`), untrusted restaurant copy rules, clarifying question guidance, multi-turn cart authority, and mandatory confirmation sequence.
- **`conversation.py`** — Strict `user_id`-isolated persistence over existing Day 1 `conversations` and `messages` tables, bounded history window, and `pending_preview` state inside `context_json`.
- **`orchestrator.py`** — Bounded async tool-calling loop with:
  - Per-turn duplicate tool-call skipping.
  - **Two-layer confirmation gate:** both prompt instructions **and** a hard server-side code check (`CONFIRMATION_WAIT_REQUIRED`) that refuses `place_order` inside the same turn that called `preview_order` or without an active earlier-turn preview.
  - Real SSE event streaming: `message_start`, `tool_start`, `tool_result`, `clarification`, `cart_update`, `order_preview`, `order_placed`, `assistant_delta`, `error`, `message_complete`.
  - Sanitized tool-call traces (strips any sensitive keys).

### Agent REST & SSE Endpoints (`backend/app/api/agent.py`)
| Method | Endpoint | Auth | Purpose |
| :--- | :--- | :---: | :--- |
| `POST` | `/api/agent/conversations` | Bearer | Create user-isolated conversation |
| `GET` | `/api/agent/conversations` | Bearer | List authenticated user's conversations |
| `GET` | `/api/agent/conversations/{id}` | Bearer | Load conversation history & pending preview |
| `POST` | `/api/agent/chat/stream` | Bearer | Run Genie turn over `/mcp` and stream SSE |
| `GET` | `/api/agent/cart` | Bearer | Fetch synchronized cart |
| `GET` | `/api/agent/orders` | Bearer | Fetch user's orders |

---

## 3. Next.js Web Application (`frontend/`)

- **Stack:** Next.js 15 (App Router), React 19, TypeScript, Tailwind CSS 3, `lucide-react`.
- **BFF Security Pattern (`src/app/api/**`):** JWT stays strictly inside an **`HttpOnly; SameSite=Lax; Path=/`** cookie (`twiggy_session`). Browser JS never touches the JWT, MCP Bearer token, or `LLM_API_KEY`.
- **Pages & Components:**
  - `/login` & `/register` — Connected directly to Day 1 `/api/auth/*`.
  - `/profile` — Edit name, city, address, diet (`veg`/`jain`/`eggetarian`/`nonveg`), allergens, and default budget.
  - `/` (`GenieWorkspace.tsx`) — Responsive 3-pane food-tech UI:
    - Left sidebar: Branding, New Chat, conversation history, profile summary, Sign out.
    - Center chat: Welcome screen with starter prompts, streaming SSE assistant replies, collapsible **real MCP tool-call trace** (`ToolTracePanel.tsx`), inline clarification & error cards.
    - Right live panel: **Cart tab** (`CartPanel.tsx` + `OrderPreviewCard.tsx` with explicit **Confirm & Place Order** button and mandatory **`> ₹2,000` acknowledgement checkbox**) and **Orders tab** (`OrdersPanel.tsx` with lifecycle progress stepper, history, Cancel, and Simulate Next Step).

---

## 4. Running Locally (Windows PowerShell)

### Terminal 1 — Backend + `/mcp` + Genie Agent
```powershell
Set-Location E:\TWIGGY\backend
# Ensure LLM_API_KEY (and optional LLM_PROVIDER / LLM_MODEL) is set in backend/.env
.\.venv\Scripts\uvicorn.exe app.main:app --reload --port 8000
```

### Terminal 2 — Next.js Frontend
```powershell
Set-Location E:\TWIGGY\frontend
Copy-Item .env.example .env.local
npm run dev
```
Open `http://localhost:3000`.

---

## 5. Known Limitations (Honest Notes)
- `LLM_API_KEY` is **not** set in `backend/.env` yet; live natural-language replies require adding a Gemini / Groq / OpenRouter / OpenAI key to `backend/.env`. All automated tests run deterministically with a scripted mock LLM against the **real live `/mcp` server** (zero paid LLM calls in CI).
- End-to-end automated Playwright/browser tests for the React UI are deferred to Day 4 alongside `evaluations/run_evals.py`.
