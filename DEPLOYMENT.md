# Deployment Guide — Twiggy Genie

> **India AI Open 2026 | Round 2: Build**
> Target architecture: **Neon PostgreSQL 18.7** + **Render / Railway (FastAPI + `/mcp`)** + **Vercel (Next.js BFF Web App)**.
> Keep the live deployment running until **31 January 2027**.

---

## 1. Deployment Architecture

```text
Browser (Incognito-safe)
   │  HTTPS (HttpOnly; Secure; SameSite=Lax cookie)
   ▼
Vercel — Next.js 15 Frontend (frontend/)
   │  Server-side BFF proxy (Authorization: Bearer <jwt>)
   ▼
Render / Railway — FastAPI Backend + /mcp (backend/)
   ├── REST API (/health, /api/auth/*, /api/eval/token, /api/restaurants/*, /api/cart/*, /api/orders/*, /api/agent/*)
   └── Remote Streamable HTTP MCP Server (/mcp — 8 exact tools)
   │
   ▼
Neon PostgreSQL 18.7 (ap-southeast-1, SSL required)
```

---

## 2. Prerequisites
- Public GitHub repository: `https://github.com/MayankNarang0605/twiggy-genie`
- Neon PostgreSQL project (already provisioned & migrated to `c2d9a1e4f801`)
- Free Render/Railway/Fly.io web service for `backend/`
- Free Vercel project for `frontend/`
- LLM API key (Gemini / Groq / OpenRouter / OpenAI) for live Genie chat

---

## 3. Environment Variables

### Backend (Render / Railway — NEVER commit real values)
| Variable | Required | Example / Notes |
| :--- | :---: | :--- |
| `APP_ENV` | Yes | `production` *(enforces `SECRET_KEY >= 32` chars)* |
| `DATABASE_URL` | Yes | `postgresql+psycopg://USER:PASS@HOST/neondb?sslmode=require` *(`postgresql://` auto-normalized)* |
| `SECRET_KEY` | Yes | `python -c "import secrets; print(secrets.token_urlsafe(48))"` |
| `JWT_ALGORITHM` | Yes | `HS256` |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | Yes | `1440` |
| `ALLOWED_ORIGINS` | Yes | `https://<your-vercel-app>.vercel.app` |
| `MCP_INTERNAL_URL` | Yes | `http://127.0.0.1:$PORT/mcp` *(or unset — auto-resolves from `PORT`!)* |
| `MCP_PUBLIC_URL` | Yes | `https://<your-backend>.onrender.com/mcp` |
| `LLM_PROVIDER` | Live AI | `gemini` \| `groq` \| `openrouter` \| `openai` |
| `LLM_MODEL` | Live AI | e.g., `gemini-2.5-flash` |
| `LLM_API_KEY` | Live AI | Provider secret key (never exposed to frontend!) |
| `LLM_INPUT_COST_PER_1M_USD` | Optional | e.g., `0.15` (used for honest cost metrics) |
| `LLM_OUTPUT_COST_PER_1M_USD` | Optional | e.g., `0.60` |

### Frontend (Vercel — Root Directory: `frontend`)
| Variable | Required | Example / Notes |
| :--- | :---: | :--- |
| `NEXT_PUBLIC_API_URL` | Yes | `https://<your-backend>.onrender.com` |
| `BACKEND_API_URL` | Recommended | `https://<your-backend>.onrender.com` *(server-only BFF override)* |

> **Security:** Never put `LLM_API_KEY`, `DATABASE_URL`, or `SECRET_KEY` in Vercel env vars or any `NEXT_PUBLIC_*` variable.

---

## 4. Backend Service Commands (Render / Railway)
- **Root Directory:** `backend`
- **Build Command:**
  ```bash
  pip install -r requirements.txt
  ```
- **Pre-deploy / Release Command (idempotent):**
  ```bash
  alembic upgrade head && python -m seed.seed_db
  ```
- **Start Command:**
  ```bash
  uvicorn app.main:app --host 0.0.0.0 --port $PORT --proxy-headers --forwarded-allow-ips="*"
  ```
- **Health Check Path:** `/health` (returns `status: "ok"`, `restaurants_count: 120`, `dishes_count: 3000`).
- **MCP Endpoint:** `https://<your-backend>.onrender.com/mcp` (Streamable HTTP, `Authorization: Bearer <token>`).

---

## 5. Frontend Service Commands (Vercel)
- **Root Directory:** `frontend`
- **Framework Preset:** Next.js
- **Build Command:** `npm run build`
- **Install Command:** `npm install`

---

## 6. Post-Deploy Verification Checklist
1. Open `https://<your-backend>/health` → confirms `120` restaurants & `3000` dishes.
2. Call `POST https://<your-backend>/api/eval/token` with `{"diet":"veg","allergens":["peanuts"],"city":"Bengaluru","budget":500}` → confirms `{"token":"..."}` returned.
3. Connect **MCP Inspector** (`npx @modelcontextprotocol/inspector`) to `https://<your-backend>/mcp` (Streamable HTTP + `Authorization: Bearer <token>`) → confirms all **8 exact tools** appear and run.
4. Open `https://<your-vercel-app>` in an **incognito window** → register, update preferences, send a Genie message, inspect tool trace, preview order, confirm explicitly, track, and cancel.
5. Verify in DevTools → Application → Cookies that `twiggy_session` is `HttpOnly`, `Secure`, `SameSite=Lax`, and `localStorage` contains **zero** tokens or secrets.

---

## 7. Production Security Checklist
- [ ] `APP_ENV=production` enabled (rejects default/weak `SECRET_KEY`).
- [ ] `ALLOWED_ORIGINS` restricted strictly to deployed frontend origin (no `*`).
- [ ] Neon SSL (`sslmode=require`) enabled.
- [ ] Rotate Neon password after public build if previously shared outside `.env`.
- [ ] Zero secrets in Git history or frontend bundle.
- [ ] `confirmation_id` stored SHA-256 hashed, 5-min TTL, single-use.
- [ ] Free-tier cold start check: hit `/health` shortly before walkthrough/evals.
