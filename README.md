# Twiggy Genie

> **Order food from any AI assistant, over MCP.**
> Built for **India AI Open 2026 — Round 2: Build (AI Engineer)**.

Twiggy Genie is an AI-powered food ordering platform composed of three interconnected pieces sharing a single business-logic and guardrail layer:

1. **Twiggy Commerce API** — FastAPI + PostgreSQL backend for auth, profiles, restaurant search with deterministic ETA, menus, carts, guardrails, transactional order confirmation, and an order-status lifecycle simulator (`PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED`).
2. **Twiggy MCP Server** — Remote **Streamable HTTP** MCP server at `/mcp` with per-user Bearer authentication and the 8 required typed tools: `search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`.
3. **Genie Web App** — Next.js conversational ordering interface powered by the **exact same 8 MCP tools**, featuring streaming replies, visible tool-call traces, a live cart panel, order preview & confirmation flow, and live order tracking.

> For the complete engineering blueprint and verified dataset audit, see [PROJECT_KNOWLEDGE.md](./PROJECT_KNOWLEDGE.md).

## Feature Status

- [x] Day 1 Kickoff — Dataset audit, master blueprint (`PROJECT_KNOWLEDGE.md`), repository setup
- [x] M1: Auth, profiles & exact `POST /api/eval/token` (verified with `pytest`: 7/7 passing)
- [ ] M2: Commerce API, deterministic ETA & order lifecycle simulator
- [ ] M3: Remote Streamable HTTP MCP server (`/mcp`) with 8 typed tools & Bearer auth
- [ ] M4: Genie conversational AI agent (multi-turn, clarifying questions, preview + confirmation)
- [ ] M5: Code-level guardrails (allergens, diet matrix, > ₹2,000 gate, prompt-injection defense)
- [ ] M6: Reproducible evaluation suite (`evaluations/run_evals.py`) on 25+ intents
- [ ] G1: Streaming replies & visible tool-call trace
- [ ] G3: Live order tracking (SSE)
- [ ] Public deployment & `ARCHITECTURE.md`

## Evaluation Token Contract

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

Returns a fresh isolated user's Bearer token:

```json
{ "token": "<generated_bearer_token>" }
```

## Setup

Full local setup, database seeding, MCP client connection (Claude Desktop, Cursor, MCP Inspector), test logins, evaluation results, and AI usage log will be updated here as each milestone ships.

## Environment Variables

Copy `.env.example` to `.env` and fill in your local credentials. Never commit `.env` or secrets.
