"""SQLite store: requests, spans (written by the OTel exporter) and feedback.

The dashboard aggregates ONLY from these tables, and the spans table is
written by a real OpenTelemetry SpanExporter — so every number on the
dashboard comes from actual traces, not hardcoded values.
"""
import json
import sqlite3
import threading
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    question TEXT NOT NULL,
    answer TEXT NOT NULL,
    model TEXT NOT NULL,
    shadow INTEGER NOT NULL DEFAULT 0,
    shadow_latency_ms REAL,
    shadow_tokens INTEGER,
    shadow_answer TEXT,
    latency_ms REAL NOT NULL,
    prompt_tokens INTEGER NOT NULL,
    completion_tokens INTEGER NOT NULL,
    total_tokens INTEGER NOT NULL,
    cost_ref_inr REAL NOT NULL,
    status TEXT NOT NULL,
    error TEXT,
    trace_id TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS spans (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    trace_id TEXT NOT NULL,
    span_id TEXT NOT NULL,
    parent_span_id TEXT,
    name TEXT NOT NULL,
    start_ms REAL NOT NULL,
    duration_ms REAL NOT NULL,
    status TEXT NOT NULL,
    attributes_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS feedback (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    request_id INTEGER NOT NULL,
    vote TEXT NOT NULL CHECK (vote IN ('up','down')),
    comment TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_spans_trace ON spans(trace_id);
CREATE INDEX IF NOT EXISTS idx_spans_name ON spans(name);
CREATE INDEX IF NOT EXISTS idx_requests_created ON requests(created_at);
"""

_lock = threading.Lock()


class Store:
    def __init__(self, db_path: str):
        self.path = Path(db_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._conn() as c:
            c.executescript(SCHEMA)

    def _conn(self):
        conn = sqlite3.connect(str(self.path), timeout=30)
        conn.execute("PRAGMA journal_mode=WAL")
        return conn

    # -- spans (called by the OTel exporter) --
    def insert_span(self, trace_id, span_id, parent_span_id, name,
                    start_ms, duration_ms, status, attributes):
        with _lock, self._conn() as c:
            c.execute(
                "INSERT INTO spans (trace_id, span_id, parent_span_id, name,"
                " start_ms, duration_ms, status, attributes_json)"
                " VALUES (?,?,?,?,?,?,?,?)",
                (trace_id, span_id, parent_span_id, name, start_ms,
                 duration_ms, status, json.dumps(attributes, default=str)))

    # -- requests --
    def insert_request(self, row: dict) -> int:
        with _lock, self._conn() as c:
            cur = c.execute(
                "INSERT INTO requests (question, answer, model, shadow,"
                " shadow_latency_ms, shadow_tokens, shadow_answer, latency_ms,"
                " prompt_tokens, completion_tokens, total_tokens,"
                " cost_ref_inr, status, error, trace_id)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (row["question"], row["answer"], row["model"],
                 1 if row.get("shadow") else 0, row.get("shadow_latency_ms"),
                 row.get("shadow_tokens"), row.get("shadow_answer"),
                 row["latency_ms"], row["prompt_tokens"],
                 row["completion_tokens"], row["total_tokens"],
                 row["cost_ref_inr"], row["status"], row.get("error"),
                 row.get("trace_id")))
            return cur.lastrowid

    # -- feedback --
    def insert_feedback(self, request_id: int, vote: str, comment: str | None):
        with _lock, self._conn() as c:
            c.execute(
                "INSERT INTO feedback (request_id, vote, comment)"
                " VALUES (?,?,?)", (request_id, vote, comment))

    def request_exists(self, request_id: int) -> bool:
        with self._conn() as c:
            return c.execute("SELECT 1 FROM requests WHERE id=?",
                             (request_id,)).fetchone() is not None

    def request_count(self) -> int:
        with self._conn() as c:
            return c.execute("SELECT COUNT(*) FROM requests").fetchone()[0]

    # -- raw reads for aggregation --
    def fetch_all(self, table: str):
        with self._conn() as c:
            c.row_factory = sqlite3.Row
            return [dict(r) for r in c.execute(f"SELECT * FROM {table}")]

    def recent_spans(self, limit: int = 50):
        with self._conn() as c:
            c.row_factory = sqlite3.Row
            return [dict(r) for r in c.execute(
                "SELECT * FROM spans ORDER BY id DESC LIMIT ?", (limit,))]
