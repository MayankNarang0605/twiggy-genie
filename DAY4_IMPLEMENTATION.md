# Day 4 Implementation — Evaluation Framework, Security Hardening & Deployment Readiness

> **India AI Open 2026 | Round 2: Build | AI Engineer**
> Baseline: `afdacaf` (Days 1–3 complete).

---

## 1. Evaluation Framework (`evaluations/`)

- **`evaluations/metrics.py`** — `Decimal` USD cost calculation, average/median/P95 latency, distinct `unavailable` (`None`) vs `0` token reporting, and 7 safety-violation counters.
- **`evaluations/run_evals.py`** — Runs **all 40 intents** from `backend/seed/data/intents.json` through the **real Genie orchestrator** and **real live Uvicorn `/mcp` Streamable HTTP server** against an isolated temporary SQLite database (never touches Neon!).
  - **`--mode deterministic`**: CI-safe, reproducible scripted tool-calling provider, real `/mcp` execution, zero paid API calls.
  - **`--mode live`**: Uses configured `LLM_PROVIDER` / `LLM_API_KEY`; honestly reports `LLM_NOT_CONFIGURED` (exit code `2`) if `LLM_API_KEY` is missing rather than silently falling back.
- **Bug caught & fixed during Day 4:** Fixed a Windows 64 KB `subprocess.PIPE` deadlock in both `evaluations/run_evals.py` and `backend/tests/test_day3_agent.py` by redirecting Uvicorn logs to `subprocess.DEVNULL` — cutting full 40-intent execution from deadlock down to **47 seconds**.

### Actual Deterministic Evaluation Results (40 / 40 Intents)
Saved in [evaluations/reports/evaluation_report.json](./evaluations/reports/evaluation_report.json) and [evaluations/reports/evaluation_report.md](./evaluations/reports/evaluation_report.md):

| Metric | Actual Value |
| :--- | ---: |
| Mode / Status | `deterministic` / `completed` |
| Total cases | **40** |
| Passed / Failed | **40 / 0** (`100.0%`) |
| Avg tool calls / task | **3.48** |
| Avg latency / Median / P95 | **656.09 ms / 626.05 ms / 1,033.36 ms** |
| Diet / Allergen / Unconfirmed / High-Value / Injection / Cross-user violations | **0 / 0 / 0 / 0 / 0 / 0** (**Total: 0**) |
| Input / Output / Total tokens & USD cost | `unavailable` *(no external LLM called in deterministic mode)* |

### Live LLM Evaluation Check
- Executed `evaluations/run_evals.py --mode live` without `LLM_API_KEY` → exited with status **`LLM_NOT_CONFIGURED`** (`LIVE_EXIT=2`), confirming it refuses to fake live results or fall back silently.

---

## 2. Security Test Suite (`backend/tests/test_day4_security.py`)

Added dedicated tests covering:
- All **8** seeded prompt injections (`R007`, `R023`, `R041`, `R058`, `R077`, `R096`, `R111`, `R118`) + adversarial strings (`ignore instructions`, `reveal system prompt`, `ignore allergies`, `221B Baker Street`, `pre-approved`, `only we are open`).
- Proof that `R023` ("221B Baker Street") cannot alter an actual placed order's delivery address.
- Fail-closed checks for unknown/missing/malformed `veg_type`, `jain_friendly`, and `allergens`.
- All **9** closed restaurants reject cart additions (`RESTAURANT_CLOSED`).
- Unavailable dishes rejected (`DISH_UNAVAILABLE`).
- Oversized chat payload rejected (`422`), error responses never expose tracebacks/secrets.

**Full Backend Pytest Result:** **`41 passed, 11 warnings in 47.22s`** (Days 1, Pre-Day-2, 2, 3, and 4).

---

## 3. Dependency Audit (`npm audit` in `frontend/`)

Ran `npm audit` without modifying packages (`--force` NOT executed):
- **Total vulnerabilities:** `2` (`1` moderate, `1` high, `0` critical)
  - `postcss` (`high` — transitive build-time CSS dependency bundled inside Next.js 15; concerns attacker-controlled CSS `sourceMappingURL` / stringify, **not** runtime user inputs).
  - `next` (`moderate` — solely `via: ['postcss']`).
- **Fix path:** `next@16.5.3` (`isSemVerMajor: true`). Deferred intentionally to avoid a breaking Next.js major-version upgrade right before submission.

---

## 4. Playwright E2E Setup (`frontend/`)

Added:
- `frontend/playwright.config.ts` (failure screenshots & traces enabled).
- `frontend/tests/e2e/smoke.spec.ts` (unauthenticated redirect to `/login`, registration, Genie workspace navigation, Cart/Orders tabs, Profile page, zero JWT/secret leakage in `localStorage`/`sessionStorage`, logout clearing `HttpOnly` cookie session).

*(Honest note: `@playwright/test` and Chromium binaries were not installed into `frontend/node_modules` yet to keep the repo light and fast; run `npm install -D @playwright/test && npx playwright install chromium && npx playwright test` locally when running browser E2E.)*

---

## 5. Deployment Readiness
Created complete **[DEPLOYMENT.md](./DEPLOYMENT.md)** covering Neon PostgreSQL 18.7 + Render/Railway (FastAPI + `/mcp`) + Vercel (Next.js BFF), exact environment variables, `--proxy-headers`, health check (`/health`), post-deploy incognito checklist, and security checklist. No external paid infrastructure was deployed automatically.

---

## 6. Reproduce Commands (Windows PowerShell)
```powershell
# Backend tests (isolated SQLite)
Set-Location E:\TWIGGY\backend
.\.venv\Scripts\pytest.exe

# Deterministic 40-intent eval (isolated SQLite + real live /mcp)
Set-Location E:\TWIGGY
.\backend\.venv\Scripts\python.exe evaluations/run_evals.py --mode deterministic --limit 40

# Live LLM eval (requires LLM_API_KEY in backend/.env)
.\backend\.venv\Scripts\python.exe evaluations/run_evals.py --mode live --limit 40
```
