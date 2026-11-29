"""agent-observability — FastAPI server.

Endpoints:
  GET  /            dashboard (static HTML, data from /api/stats)
  GET  /health      liveness + LLM backend + counts
  POST /ask         run the demo agent (traced, shadow-sampled)
  POST /feedback    thumbs up/down per answer
  GET  /api/stats   dashboard data, aggregated from real traces
  GET  /api/traces  recent spans
"""
import logging
import os
# This VM's default no_proxy contains IPv6 bracket entries ([::1]) that make
# httpx reject even localhost URLs ("Invalid port: ':1]'"). Local traffic
# must bypass the proxy anyway, so narrow it to loopback hosts.
os.environ["no_proxy"] = "localhost,127.0.0.1"
os.environ["NO_PROXY"] = "localhost,127.0.0.1"
from pathlib import Path

import yaml
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel

from .agent import run_agent
from .stats import build_stats
from .store import Store
from .tools import LLMClient
from .tracing import setup_tracing

logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("agent-observability")

BASE = Path(__file__).resolve().parent.parent
CFG = yaml.safe_load((BASE / "config.yaml").read_text())
DB_PATH = os.environ.get("AO_DB", str(BASE / CFG["database"]["path"]))

store = Store(DB_PATH)
tracer, _memory = setup_tracing(store)
llm = LLMClient(CFG)
_counter = {"n": store.request_count()}

app = FastAPI(title="agent-observability")


class AskRequest(BaseModel):
    question: str


class FeedbackRequest(BaseModel):
    request_id: int
    vote: str  # "up" | "down"
    comment: str | None = None


@app.get("/")
async def dashboard():
    return FileResponse(BASE / "app" / "static" / "dashboard.html")


@app.get("/health")
async def health():
    return {"status": "ok",
            "llm_mode": llm.mode,
            "ollama_available": await llm.ollama_available(),
            "primary_model": CFG["llm"]["primary_model"],
            "requests": store.request_count(),
            "shadow_every_nth": CFG["shadow"]["every_nth_request"]}


@app.post("/ask")
async def ask(req: AskRequest):
    q = req.question.strip()
    if not q:
        raise HTTPException(400, "question must not be empty")
    _counter["n"] += 1
    row = await run_agent(q, store, llm, CFG, _counter["n"])
    return {"request_id": row["id"], "answer": row["answer"],
            "model": row["model"], "shadow_sampled": row["shadow"],
            "latency_ms": row["latency_ms"],
            "tokens": {"prompt": row["prompt_tokens"],
                       "completion": row["completion_tokens"],
                       "total": row["total_tokens"]},
            "cost_ref_inr": row["cost_ref_inr"],
            "status": row["status"], "trace_id": row["trace_id"]}


@app.post("/feedback")
async def feedback(req: FeedbackRequest):
    if req.vote not in ("up", "down"):
        raise HTTPException(400, "vote must be 'up' or 'down'")
    if not store.request_exists(req.request_id):
        raise HTTPException(404, "unknown request_id")
    store.insert_feedback(req.request_id, req.vote, req.comment)
    return {"ok": True, "request_id": req.request_id, "vote": req.vote}


@app.get("/api/stats")
async def stats():
    return JSONResponse(build_stats(store, CFG))


@app.get("/api/traces")
async def traces(limit: int = 50):
    return {"spans": store.recent_spans(limit=min(limit, 200))}
