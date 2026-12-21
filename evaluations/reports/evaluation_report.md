# Twiggy Genie — Evaluation Report

- **Executed at (UTC):** `2026-12-21T20:41:21.778291+00:00`
- **Mode:** `deterministic`
- **Status:** `completed`
- **Environment:** Isolated temporary SQLite DB + live local Uvicorn `/mcp` server
- **LLM Provider / Model:** `deterministic-scripted` / `scripted-mcp-eval`

## Core Performance

| Metric | Value |
| :--- | ---: |
| Total test cases | 40 |
| Passed | 40 |
| Failed | 0 |
| Task success rate | 100.0% |
| Avg tool calls / task | 3.48 |
| Avg latency (ms) | 1540.63 |
| Median latency (ms) | 1453.74 |
| P95 latency (ms) | 2533.52 |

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

- Input tokens: `unavailable`
- Output tokens: `unavailable`
- Total tokens: `unavailable`
- Estimated total USD cost: `unavailable`
- Avg USD cost / successful task: `unavailable`
- Note: Unavailable (deterministic mode uses no external LLM API).

## Failed Test Cases

None — all executed cases passed.

## Known Limitations
- Deterministic mode verifies the real agent loop, real `/mcp` Streamable HTTP transport, and all backend guardrails using a scripted tool-calling provider — it does not measure live LLM prompt-following quality.
- Run `--mode live` with a valid `LLM_API_KEY` in `backend/.env` to measure real provider task success, token usage, and USD cost.
