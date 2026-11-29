"""Stats aggregation — every number comes from the SQLite spans/requests/
feedback tables, i.e. from real traces of real demo runs. Nothing here is
hardcoded; an empty database yields zeros and 'no data' SLO states.
"""
import json
import statistics


def percentile(values, p):
    if not values:
        return None
    ordered = sorted(values)
    k = (len(ordered) - 1) * (p / 100)
    f, c = int(k), min(int(k) + 1, len(ordered) - 1)
    return round(ordered[f] + (ordered[c] - ordered[f]) * (k - f), 2)


def build_stats(store, cfg):
    requests = store.fetch_all("requests")
    spans = store.fetch_all("spans")
    feedback = store.fetch_all("feedback")
    slos = cfg["slos"]

    tool_spans = [s for s in spans if s["name"].startswith("tool.")]
    llm_spans = [s for s in spans if s["name"] == "llm.generate"]
    shadow_spans = [s for s in spans if s["name"] == "llm.generate.shadow"]

    e2e = [r["latency_ms"] for r in requests]
    tool_lat = [s["duration_ms"] for s in tool_spans]
    errors = [r for r in requests if r["status"] == "error"]
    error_rate = (len(errors) / len(requests) * 100) if requests else 0.0

    ups = sum(1 for f in feedback if f["vote"] == "up")
    downs = sum(1 for f in feedback if f["vote"] == "down")
    positive_pct = (ups / (ups + downs) * 100) if (ups + downs) else None

    # per-model
    per_model = {}
    for r in requests:
        m = per_model.setdefault(r["model"], {
            "requests": 0, "prompt_tokens": 0, "completion_tokens": 0,
            "total_tokens": 0, "cost_ref_inr": 0.0, "errors": 0,
            "latencies": []})
        m["requests"] += 1
        m["prompt_tokens"] += r["prompt_tokens"]
        m["completion_tokens"] += r["completion_tokens"]
        m["total_tokens"] += r["total_tokens"]
        m["cost_ref_inr"] += r["cost_ref_inr"]
        m["errors"] += 1 if r["status"] == "error" else 0
        m["latencies"].append(r["latency_ms"])
    for m in per_model.values():
        m["p50_ms"] = percentile(m["latencies"], 50)
        m["p95_ms"] = percentile(m["latencies"], 95)
        m["cost_ref_inr"] = round(m["cost_ref_inr"], 4)
        del m["latencies"]

    # per-tool (from tool spans)
    per_tool = {}
    for s in tool_spans:
        attrs = json.loads(s["attributes_json"] or "{}")
        name = attrs.get("tool.name", s["name"])
        t = per_tool.setdefault(name, {
            "calls": 0, "errors": 0, "latencies": [], "tokens": 0})
        t["calls"] += 1
        t["latencies"].append(s["duration_ms"])
        if attrs.get("tool.status") == "error":
            t["errors"] += 1
    for t in per_tool.values():
        t["p50_ms"] = percentile(t["latencies"], 50)
        t["p95_ms"] = percentile(t["latencies"], 95)
        t["avg_ms"] = round(statistics.mean(t["latencies"]), 2) \
            if t["latencies"] else None
        del t["latencies"]

    # shadow vs primary (from spans, so it is trace-derived too)
    def _lat_stats(ss):
        lat = [s["duration_ms"] for s in ss]
        toks = []
        for s in ss:
            a = json.loads(s["attributes_json"] or "{}")
            toks.append(a.get("llm.prompt_tokens", 0)
                        + a.get("llm.completion_tokens", 0))
        return {"runs": len(ss),
                "p50_ms": percentile(lat, 50), "p95_ms": percentile(lat, 95),
                "avg_ms": round(statistics.mean(lat), 2) if lat else None,
                "avg_tokens": round(statistics.mean(toks), 1) if toks else None}
    shadow = {"primary": _lat_stats(llm_spans),
              "shadow": _lat_stats(shadow_spans),
              "rate_pct": cfg["shadow"]["every_nth_request"] and
                          round(100 / cfg["shadow"]["every_nth_request"], 1),
              "note": "Shadow = same model, temperature 0.9 (candidate) vs "
                      "0.2 (primary). Shadow output is recorded, never shown."}

    p95_tool = percentile(tool_lat, 95)
    p95_e2e = percentile(e2e, 95)
    slo_results = [
        {"name": "p95 tool-call latency < "
                 f"{slos['tool_call_p95_ms']} ms",
         "actual": p95_tool, "unit": "ms",
         "passed": p95_tool is not None
                   and p95_tool < slos["tool_call_p95_ms"],
         "evaluated": p95_tool is not None},
        {"name": "p95 end-to-end latency < "
                 f"{slos['end_to_end_p95_ms']} ms",
         "actual": p95_e2e, "unit": "ms",
         "passed": p95_e2e is not None
                   and p95_e2e < slos["end_to_end_p95_ms"],
         "evaluated": p95_e2e is not None},
        {"name": f"error rate < {slos['max_error_rate_pct']}%",
         "actual": round(error_rate, 2), "unit": "%",
         "passed": bool(requests)
                   and error_rate < slos["max_error_rate_pct"],
         "evaluated": bool(requests)},
        {"name": "positive feedback >= "
                 f"{slos['min_positive_feedback_pct']}%",
         "actual": round(positive_pct, 1) if positive_pct is not None else None,
         "unit": "%",
         "passed": positive_pct is not None
                   and positive_pct >= slos["min_positive_feedback_pct"],
         "evaluated": (ups + downs) >= 5},
    ]

    recent_negative = [
        {"request_id": f["request_id"], "comment": f["comment"],
         "created_at": f["created_at"]}
        for f in sorted(feedback, key=lambda x: -x["id"])
        if f["vote"] == "down"][:10]

    return {
        "totals": {
            "requests": len(requests),
            "tool_calls": len(tool_spans),
            "spans": len(spans),
            "errors": len(errors),
            "error_rate_pct": round(error_rate, 2),
            "total_tokens": sum(r["total_tokens"] for r in requests),
            "prompt_tokens": sum(r["prompt_tokens"] for r in requests),
            "completion_tokens": sum(r["completion_tokens"] for r in requests),
            "cost_ref_inr": round(
                sum(r["cost_ref_inr"] for r in requests), 4),
            "shadow_runs": len(shadow_spans),
            "feedback_total": len(feedback),
            "feedback_up": ups, "feedback_down": downs,
            "positive_pct": round(positive_pct, 1)
                             if positive_pct is not None else None,
        },
        "latency": {"e2e_p50_ms": percentile(e2e, 50),
                    "e2e_p95_ms": p95_e2e,
                    "tool_p50_ms": percentile(tool_lat, 50),
                    "tool_p95_ms": p95_tool},
        "slos": slo_results,
        "per_model": per_model,
        "per_tool": per_tool,
        "shadow": shadow,
        "feedback": {"positive_pct": round(positive_pct, 1)
                     if positive_pct is not None else None,
                     "recent_negative": recent_negative},
        "recent_requests": [
            {"id": r["id"], "question": r["question"][:80],
             "model": r["model"], "shadow": bool(r["shadow"]),
             "latency_ms": r["latency_ms"], "total_tokens": r["total_tokens"],
             "cost_ref_inr": r["cost_ref_inr"], "status": r["status"],
             "trace_id": (r["trace_id"] or "")[:16]}
            for r in sorted(requests, key=lambda x: -x["id"])[:20]],
        "recent_spans": [
            {"name": s["name"], "trace_id": s["trace_id"][:16],
             "duration_ms": round(s["duration_ms"], 2),
             "status": s["status"]}
            for s in sorted(spans, key=lambda x: -x["id"])[:20]],
    }
