# agent-observability

![Python 3.12](https://img.shields.io/badge/python-3.12-blue)
![Local only](https://img.shields.io/badge/local--only-no%20paid%20APIs-blue)
![OpenTelemetry](https://img.shields.io/badge/OpenTelemetry-traces%20%2B%20spans-orange)
![Verified 18/18](https://img.shields.io/badge/verified-18%2F18-brightgreen)

**Production observability for a demo agent — real OpenTelemetry traces for every tool call, token + cost dashboards, latency SLOs, user feedback, and 5% shadow traffic.** The agent is a small tool-calling Q&A agent for Atti Cafe (Salem) that answers from a seeded knowledge base with a local Ollama model. Everything on the dashboard comes from actual traces the demo generates — nothing is hardcoded.

![Dashboard](docs/screenshots/dashboard.png)

*Real capture, 25 Nov 2026: the dashboard after the 20-question demo batch — 20 requests, 1 shadow run, 5 feedback votes, SLOs computed from the run. See "Measured results" below.*

## What it does

| Feature | How it works |
|---|---|
| **Traced agent** | Every `/ask` is a root span `agent.ask` with a child span per tool call (`tool.search_kb`, `tool.get_menu_price`, `tool.calculate`, `tool.get_hours`) carrying tool name, input summary, latency, status — plus an `llm.generate` span with model, temperature, prompt/completion tokens. FastAPI itself also emits spans (native OTel support in FastAPI 0.165). |
| **Token + cost dashboard** | Per-model and per-tool tables: requests, tokens in/out, error counts, p50/p95 latency. Cost is shown at a *reference* hosted rate for the same class of 3B model — local Ollama inference actually costs ₹0, and the dashboard says so next to the number. |
| **Latency SLOs** | p95 tool-call < 2000 ms, p95 end-to-end < 60000 ms, error rate < 5%, positive feedback ≥ 70% (needs ≥ 5 votes). Each is computed live from the trace store and shown PASS / FAIL / NO DATA. |
| **User feedback** | `POST /feedback` — thumbs up/down per answer, stored in SQLite. Dashboard shows % positive and the recent negative feedback list with comments. Try it from the dashboard's Ask box. |
| **5% shadow traffic** | Every 20th request (deterministic, so the demo reliably shows it) also runs the candidate config — same model, temperature 0.9 vs primary 0.2 — in a `llm.generate.shadow` span. The shadow answer is recorded in the database and compared on the dashboard, and **never** shown to the user. |
| **OpenTelemetry export** | Spans go to console (stdout), an in-memory exporter, and a custom `SQLiteSpanExporter` that writes every finished span to SQLite — the dashboard aggregates from that table. If `OTEL_EXPORTER_OTLP_ENDPOINT` is set (e.g. a local collector on `:4318`), spans are also exported via OTLP HTTP. No collector, Jaeger, or any external service is required to run the demo. |

## Quick start — one command

```bash
./run.sh
# → warms the local Ollama model, starts the server on http://127.0.0.1:8005,
#   fires the 20-question demo batch (1 shadow run, 5 feedback votes),
#   then keeps serving until Ctrl-C.
```

Open **http://127.0.0.1:8005/**. Ask a question in the box, vote 👍/👎, watch the numbers move (refreshes every 5 s). Port busy? `AO_PORT=8010 ./run.sh`.

Prerequisites: Python 3.12, Ollama running with `qwen2.5:3b-instruct` (`ollama serve`, `ollama pull qwen2.5:3b-instruct`). If Ollama is unreachable, the agent falls back to a deterministic mock LLM — every trace and dashboard row is then labelled `mock-llm`, so a mock answer can never be mistaken for a real model call. `LLM_MODE=mock` forces it (used by the fast test suite).

## Endpoints

| Endpoint | Method | What it does |
|---|---|---|
| `/` | GET | Dashboard (no auth, local only) |
| `/health` | GET | Liveness + LLM backend + request count |
| `/ask` | POST | `{"question": "..."}` → answer, model, latency, tokens, reference cost, trace id, `shadow_sampled` flag |
| `/feedback` | POST | `{"request_id": N, "vote": "up"\|"down", "comment": "..."}` |
| `/api/stats` | GET | Everything the dashboard shows, computed from the trace store |
| `/api/traces` | GET | Recent spans (`?limit=`) |

## Architecture

```
question → POST /ask
  └─ agent.ask (root span)
       ├─ tool.search_kb ──► seeded KB (Atti Cafe menu, hours, delivery)
       ├─ tool.get_menu_price / tool.calculate / tool.get_hours (when asked)
       ├─ llm.generate ──► Ollama qwen2.5:3b-instruct (temp 0.2, ≤60 tokens)
       └─ llm.generate.shadow (every 20th request, temp 0.9, recorded only)
  └─ spans → console + in-memory + SQLite (spans table)
  └─ request row → SQLite (requests table) → /api/stats → dashboard
feedback → POST /feedback → SQLite (feedback table) → /api/stats → dashboard
```

How a request flows: keyword router picks tools (search_kb always runs, so every request emits ≥ 1 tool span) → tools run locally → LLM answers briefly from the tool results → shadow runs on sampled requests → everything is traced and stored.

## SLO definitions

Defined in `config.yaml`, computed from the stored traces:

| SLO | Threshold | Why this value |
|---|---|---|
| p95 tool-call latency | < 2000 ms | Tools are local lookups (KB search, price table, calculator) — they should be milliseconds. A breach means a tool regressed, not the model. |
| p95 end-to-end latency | < 60000 ms | Dominated by the 3B model generating on local CPU. 60 s is generous for ≤ 60 output tokens; see the measured note below. |
| Error rate | < 5% | Any tool failure marks the request `error`. |
| Positive feedback | ≥ 70% | Evaluated only once ≥ 5 votes exist. |

## Measured results — 25 Nov 2026, real demo run

`./run.sh` on this machine (Ollama `qwen2.5:3b-instruct`, local CPU, other demo services also running):

<!-- MEASURED: filled in from the demo run's /api/stats -->
- **Requests:** 20 · **tool calls:** 36 · **spans:** 195 · **errors:** 0 (0%)
- **Tokens:** 3017 total (2518 in / 499 out) · **reference cost:** ₹0.0561 (local Ollama cost: ₹0)
- **Latency:** e2e p50 15812 ms / p95 38968 ms · tool p50 0.12 ms / p95 0.37 ms
- **SLOs:** tool p95 0.37 ms PASS · e2e p95 38968 ms PASS · error rate 0% PASS · feedback 80% PASS — all 4 PASS
- **Shadow:** 1 run (request #20) — primary avg 19884 ms / 150.8 tokens vs shadow 8335 ms / 170 tokens (single shadow sample; see the dashboard's comparison table)
- **Feedback:** 80% positive (4 up / 1 down — the down vote: "Answer was too short")
- **Sample real answers** (Ollama `qwen2.5:3b-instruct`): "The price of Chicken Popcorn Large at Atti Cafe is Rs 319." · "Atti Cafe opens at 9 AM and operates seven days a week until 11 PM." · "The Crispy Chicken Leg 3Pcs + Coke costs Rs 359 at Atti Cafe."

Verification suite (mock-LLM mode, fast): `python scripts/verify.py` — **18/18 PASS**, including 20 requests recorded, ≥ 20 tool spans, exactly 1 shadow run, SLOs computed, feedback round-trip, traces endpoint.

## Honest notes — read before showing this to anyone

- **End-to-end latency is slow on this machine.** The 3B model generates on a single contended CPU core (this VM has 1.5 shared CPUs and other demo services were running); individual answers took roughly 10–50 s. That is a property of local CPU inference here, not of the observability code — and it is exactly what the e2e SLO is there to catch. On a GPU or a quieter machine the same SLO would pass comfortably.
- **Only one model is downloaded: `qwen2.5:3b-instruct`.** So the shadow "candidate" is the same model with a different temperature (0.9 vs 0.2), not a different model. The shadow *mechanism* — sampling, separate span, recorded-not-shown comparison — is real; for a genuinely different shadow model, `ollama pull llama3.2:3b` and change `llm.primary_model` for the shadow call in `app/agent.py`.
- **Token counts for Ollama are real** (`prompt_eval_count` / `eval_count` from the API); the mock fallback estimates ~4 chars/token and is labelled `mock-llm`.
- **"Cost" is a reference rate, not a bill.** The pricing table in `config.yaml` is a hosted-rate reference for the same class of 3B model; local inference costs ₹0.
- **Shadow sampling is deterministic (every 20th request), not random.** Real 5% random sampling would usually show zero shadow runs in a 20-request demo; determinism is a deliberate demo choice, stated in `config.yaml`.
- **The dashboard is single-node and local-only.** SQLite is the trace store; there is no auth, no multi-user support, and no retention policy. Do not expose port 8005 beyond localhost.
- **No Jaeger/collector in the default path.** Spans go to console + SQLite; OTLP export is opt-in via `OTEL_EXPORTER_OTLP_ENDPOINT`. To view traces in Jaeger: run a local OpenTelemetry Collector with an OTLP receiver, set the env var, restart — no code change needed.

## Project layout

```
app/
  main.py            FastAPI app: /ask, /feedback, /api/stats, /api/traces, dashboard
  agent.py           run_agent: root span + tool spans + LLM span + shadow span
  tools.py           the 4 tools, keyword router, Ollama client + labelled mock
  kb.py              seeded knowledge base (Atti Cafe menu, hours, delivery)
  tracing.py         OTel setup: console + in-memory + SQLite + optional OTLP
  store.py           SQLite: requests / spans / feedback tables
  stats.py           percentiles, SLO evaluation, per-model/per-tool/shadow aggregates
  static/dashboard.html   self-contained dashboard (vanilla JS, 5 s refresh)
config.yaml          server, LLM, shadow rate, SLOs, reference pricing
scripts/demo.py      20-question demo batch + 5 feedback votes
scripts/verify.py    end-to-end checks in mock mode (18 checks, no Ollama needed)
scripts/screenshot.mjs  re-take dashboard screenshots (Playwright)
run.sh               one-command demo: venv → Ollama check/warm-up → server → demo → serve
docs/screenshots/    real dashboard screenshots
requirements.txt     fastapi, uvicorn, httpx, opentelemetry-sdk, otlp exporter
```

## How this goes further than llm-gateway

`llm-gateway` (same author) tracks cost per request behind a proxy. This repo adds what a gateway does not have: per-tool-call tracing with OpenTelemetry spans, SLO evaluation from measured latencies, user feedback as a quality signal, and shadow traffic with a primary-vs-candidate comparison — the four things a team needs before it can say whether an agent change is safe to ship.

## Knowledge used

- **Tech:** FastAPI + Uvicorn, httpx, OpenTelemetry Python SDK (TracerProvider, SpanExporters), SQLite (WAL), vanilla JS/HTML/CSS, Playwright.
- **Patterns:** span-per-tool-call tracing; a custom OTel SpanExporter as the durable trace store; deterministic shadow sampling for demos; SLOs computed from stored spans, not from counters kept in memory.
- **Sources:** OpenTelemetry Python docs; FastAPI docs (0.165 emits OTel spans natively when a TracerProvider is set); Ollama API docs. All numbers above are measured on this machine — no paid API used.
