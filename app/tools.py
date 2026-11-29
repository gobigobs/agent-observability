"""Tool implementations + the LLM client.

Tools are real local functions (KB lookup, price lookup, calculator, hours).
Each call is timed by the agent and wrapped in its own OpenTelemetry span.

The LLM client talks to local Ollama. If Ollama is unreachable (or
LLM_MODE=mock), it uses a deterministic mock that builds its answer from the
tool results — and every trace/row is labelled model="mock-llm" so a mock
answer can never be mistaken for a real model call.
"""
import ast
import os
import re
import time

import httpx

from .kb import MENU_PRICES, SHOP_HOURS, search_kb


def estimate_tokens(text: str) -> int:
    return max(1, len(text) // 4)  # ~4 chars/token, OpenAI's rule of thumb


# ---------------------------------------------------------------- tools ---
def tool_search_kb(query: str):
    t0 = time.perf_counter()
    results = search_kb(query)
    text = " | ".join(r["text"] for r in results)
    return {
        "result": text,
        "summary": f"{len(results)} KB hit(s): " + ", ".join(r["id"] for r in results),
        "latency_ms": (time.perf_counter() - t0) * 1000,
    }


def tool_get_menu_price(item: str):
    t0 = time.perf_counter()
    key = item.strip().lower()
    best, best_score = None, 0
    for name, price in MENU_PRICES.items():
        score = sum(1 for w in key.split() if w in name)
        if score > best_score:
            best, best_score = name, score
    if best is None:
        out = f"No price found for '{item}'."
    else:
        out = f"{best.title()} costs Rs {MENU_PRICES[best]} at Atti Cafe."
    return {"result": out, "summary": out,
            "latency_ms": (time.perf_counter() - t0) * 1000}


def tool_calculate(expression: str):
    t0 = time.perf_counter()
    expr = expression.strip().replace("x", "*").replace("X", "*")
    try:
        tree = ast.parse(expr, mode="eval")
        allowed = (ast.Expression, ast.BinOp, ast.UnaryOp, ast.Num,
                   ast.Constant, ast.Add, ast.Sub, ast.Mult, ast.Div,
                   ast.Mod, ast.Pow, ast.USub, ast.UAdd, ast.FloorDiv)
        if not all(isinstance(n, allowed) for n in ast.walk(tree)):
            raise ValueError("unsupported expression")
        value = eval(compile(tree, "<calc>", "eval"), {"__builtins__": {}})
        out = f"{expr} = {value}"
    except Exception as e:
        out = f"Could not calculate '{expression}': {e}"
    return {"result": out, "summary": out,
            "latency_ms": (time.perf_counter() - t0) * 1000}


def tool_get_hours(_query: str = ""):
    t0 = time.perf_counter()
    return {"result": SHOP_HOURS, "summary": SHOP_HOURS,
            "latency_ms": (time.perf_counter() - t0) * 1000}


TOOLS = {
    "search_kb": tool_search_kb,
    "get_menu_price": tool_get_menu_price,
    "calculate": tool_calculate,
    "get_hours": tool_get_hours,
}


def pick_tools(question: str):
    """Deterministic keyword router. search_kb always runs first so every
    request emits at least one tool span; a second tool is added when the
    question clearly asks for a price, hours or arithmetic."""
    q = question.lower()
    plan = [("search_kb", question)]
    if any(w in q for w in ("price", "cost", "much", "rs ", "₹", "how much")):
        item = re.sub(r"(?i).*?(price|cost) of\s*", "", question).strip(" ?.")
        plan.append(("get_menu_price", item or question))
    if any(w in q for w in ("open", "hours", "timing", "close")):
        plan.append(("get_hours", question))
    m = re.search(r"(\d[\d\s+\-*/x().]*\d)", question)
    if m and any(op in m.group(1) for op in ("+", "-", "*", "x", "/", "%")):
        plan.append(("calculate", m.group(1)))
    return plan


# ------------------------------------------------------------------ LLM ---
class LLMClient:
    def __init__(self, cfg):
        self.cfg = cfg
        self.mode = os.environ.get("LLM_MODE", "ollama").lower()
        self.ollama_url = cfg["llm"]["ollama_url"].rstrip("/")
        self.model = cfg["llm"]["primary_model"]
        self.timeout = cfg["llm"]["timeout_seconds"]
        self._ollama_ok = None  # lazy check

    async def ollama_available(self) -> bool:
        if self.mode == "mock":
            return False
        if self._ollama_ok is None:
            try:
                async with httpx.AsyncClient(timeout=5) as c:
                    r = await c.get(f"{self.ollama_url}/api/tags")
                    self._ollama_ok = r.status_code == 200
            except Exception:
                self._ollama_ok = False
        return self._ollama_ok

    async def generate(self, question, context, temperature, model=None):
        """Returns dict(text, model, prompt_tokens, completion_tokens, mock)."""
        model = model or self.model
        prompt = (f"Answer briefly (2 sentences max) using only these facts:\n"
                  f"{context}\n\nQuestion: {question}")
        if await self.ollama_available():
            try:
                async with httpx.AsyncClient(timeout=self.timeout) as c:
                    r = await c.post(
                        f"{self.ollama_url}/api/chat",
                        json={"model": model, "stream": False,
                              "messages": [
                                  {"role": "system",
                                   "content": "You are Atti Cafe's helpful assistant. Answer briefly from the given facts."},
                                  {"role": "user", "content": prompt}],
                              "options": {"temperature": temperature,
                                          "num_predict": self.cfg["llm"]["max_tokens"]}})
                    r.raise_for_status()
                    data = r.json()
                    return {
                        "text": data["message"]["content"].strip(),
                        "model": model,
                        "prompt_tokens": data.get("prompt_eval_count")
                        or estimate_tokens(prompt),
                        "completion_tokens": data.get("eval_count")
                        or estimate_tokens(data["message"]["content"]),
                        "mock": False,
                    }
            except Exception as e:
                # Ollama failed mid-run: fall through to the labelled mock
                # rather than failing the request. The trace records it.
                return self._mock(question, context, model,
                                  error=f"ollama failed ({e}); mock fallback")
        return self._mock(question, context, model)

    def _mock(self, question, context, model, error=None):
        text = ("[mock answer] Based on the shop information: " + context[:400]
                + " — please ask the shop for anything beyond this.")
        prompt = f"{question}\n{context}"
        return {"text": text, "model": "mock-llm",
                "prompt_tokens": estimate_tokens(prompt),
                "completion_tokens": estimate_tokens(text),
                "mock": True, "error": error}
