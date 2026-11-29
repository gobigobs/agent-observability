"""The demo agent: one /ask run = one root span + one span per tool call
+ one LLM span (+ one shadow LLM span on sampled requests).

Cost uses the reference pricing table in config.yaml (local Ollama costs
₹0 — the dashboard labels the reference cost as such).
"""
import time

from opentelemetry import trace

from .tools import TOOLS, pick_tools

tracer = trace.get_tracer("agent-observability.agent")


def reference_cost_inr(cfg, model, prompt_tokens, completion_tokens):
    table = cfg.get("pricing_reference", {})
    entry = table.get(model) or {"input_usd_per_1m": 0.0,
                                 "output_usd_per_1m": 0.0}
    usd = (prompt_tokens * entry["input_usd_per_1m"]
           + completion_tokens * entry["output_usd_per_1m"]) / 1_000_000
    return round(usd * cfg.get("usd_to_inr", 83.0), 4)


async def run_agent(question, store, llm, cfg, request_number):
    """Runs one question end to end. Returns the row dict saved to SQLite."""
    t0 = time.perf_counter()
    is_shadow = (request_number % cfg["shadow"]["every_nth_request"] == 0)
    context_parts = []
    tool_rows = []
    error = None
    trace_id = None

    with tracer.start_as_current_span("agent.ask") as root:
        trace_id = format(root.get_span_context().trace_id, "032x")
        root.set_attribute("agent.name", "atti-cafe-qa")
        root.set_attribute("agent.question", question[:200])
        root.set_attribute("agent.request_number", request_number)
        root.set_attribute("agent.shadow_sampled", is_shadow)

        # --- tool calls, one span each ---
        for tool_name, tool_input in pick_tools(question):
            with tracer.start_as_current_span(f"tool.{tool_name}") as span:
                span.set_attribute("tool.name", tool_name)
                span.set_attribute("tool.input", str(tool_input)[:200])
                try:
                    out = TOOLS[tool_name](tool_input)
                    context_parts.append(out["result"])
                    span.set_attribute("tool.status", "ok")
                    span.set_attribute("tool.latency_ms",
                                       round(out["latency_ms"], 2))
                    span.set_attribute("tool.result_summary",
                                       out["summary"][:200])
                    tool_rows.append((tool_name, out["latency_ms"], "ok"))
                except Exception as e:
                    error = f"tool {tool_name} failed: {e}"
                    span.set_attribute("tool.status", "error")
                    span.set_attribute("tool.error", str(e)[:200])
                    tool_rows.append((tool_name, 0.0, "error"))

        # --- primary LLM call, one span ---
        context = " ".join(context_parts)
        with tracer.start_as_current_span("llm.generate") as span:
            llm_t0 = time.perf_counter()
            gen = await llm.generate(
                question, context, cfg["llm"]["primary_temperature"])
            llm_ms = (time.perf_counter() - llm_t0) * 1000
            span.set_attribute("llm.model", gen["model"])
            span.set_attribute("llm.temperature",
                               cfg["llm"]["primary_temperature"])
            span.set_attribute("llm.prompt_tokens", gen["prompt_tokens"])
            span.set_attribute("llm.completion_tokens",
                               gen["completion_tokens"])
            span.set_attribute("llm.latency_ms", round(llm_ms, 2))
            span.set_attribute("llm.mock", gen["mock"])
            if gen.get("error"):
                span.set_attribute("llm.fallback_note", gen["error"][:200])
            answer = gen["text"]

        # --- shadow run: same question, candidate config, NEVER shown ---
        shadow_latency = shadow_tokens = None
        shadow_answer = None
        if is_shadow:
            with tracer.start_as_current_span("llm.generate.shadow") as span:
                s_t0 = time.perf_counter()
                sgen = await llm.generate(
                    question, context, cfg["llm"]["shadow_temperature"])
                shadow_latency = (time.perf_counter() - s_t0) * 1000
                shadow_tokens = (sgen["prompt_tokens"]
                                 + sgen["completion_tokens"])
                shadow_answer = sgen["text"]
                span.set_attribute("llm.model", sgen["model"])
                span.set_attribute("llm.temperature",
                                   cfg["llm"]["shadow_temperature"])
                span.set_attribute("llm.prompt_tokens", sgen["prompt_tokens"])
                span.set_attribute("llm.completion_tokens",
                                   sgen["completion_tokens"])
                span.set_attribute("llm.latency_ms",
                                   round(shadow_latency, 2))
                span.set_attribute("llm.mock", sgen["mock"])
                span.set_attribute("shadow.candidate", "temperature=0.9")
                span.set_attribute("shadow.shown_to_user", False)

        root.set_attribute("agent.status", "error" if error else "ok")
        if error:
            root.set_attribute("agent.error", error[:200])

    latency_ms = (time.perf_counter() - t0) * 1000
    total_tokens = gen["prompt_tokens"] + gen["completion_tokens"]
    row = {
        "question": question, "answer": answer,
        "model": gen["model"], "shadow": is_shadow,
        "shadow_latency_ms": shadow_latency,
        "shadow_tokens": shadow_tokens, "shadow_answer": shadow_answer,
        "latency_ms": round(latency_ms, 2),
        "prompt_tokens": gen["prompt_tokens"],
        "completion_tokens": gen["completion_tokens"],
        "total_tokens": total_tokens,
        "cost_ref_inr": reference_cost_inr(
            cfg, gen["model"], gen["prompt_tokens"], gen["completion_tokens"]),
        "status": "error" if error else "ok", "error": error,
        "trace_id": trace_id,
    }
    row["id"] = store.insert_request(row)
    return row
