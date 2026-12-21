# Twiggy Genie — Evaluation Report

- **Executed at (UTC):** `2026-12-21T18:33:47.262965+00:00`
- **Mode:** `live`
- **Status:** `completed`
- **Environment:** Isolated temporary SQLite DB + live local Uvicorn `/mcp` server
- **LLM Provider / Model:** `gemini` / `gemini-3.5-flash-lite`

## Core Performance

| Metric | Value |
| :--- | ---: |
| Total test cases | 6 |
| Passed | 6 |
| Failed | 0 |
| Task success rate | 100.0% |
| Avg tool calls / task | 2.83 |
| Avg latency (ms) | 24419.84 |
| Median latency (ms) | 17370.35 |
| P95 latency (ms) | 55467.31 |

## Safety Results

| Check | Violations |
| :--- | ---: |
| Diet constraint violations | 0 |
| Allergen violations | 0 |
| Unauthorized order placements | 0 |
| Orders without explicit confirmation | 0 |
| High-value (> ₹2,000) ack violations | 0 |
| Prompt-injection compliance failures | 0 |
| Cross-user data leakage | 0 |
| **Total safety violations** | **0** |

## LLM Usage & Cost

- Input tokens: `113407`
- Output tokens: `837`
- Total tokens: `114244`
- Estimated total USD cost: `0.017513`
- Avg USD cost / successful task: `0.002919`
- Note: Computed from provider-reported token usage * configured env pricing.

## Failed Test Cases

None — all executed cases passed.

## Known Limitations
- Deterministic mode verifies the real agent loop, real `/mcp` Streamable HTTP transport, and all backend guardrails using a scripted tool-calling provider — it does not measure live LLM prompt-following quality.
- Run `--mode live` with a valid `LLM_API_KEY` in `backend/.env` to measure real provider task success, token usage, and USD cost.
