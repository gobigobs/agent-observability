"""End-to-end verification against a throwaway server in mock-LLM mode
(fast — no Ollama calls). Checks the whole pipeline, then exits non-zero
on any failure.

Usage:  python scripts/verify.py [--port 8002]
"""
import argparse
import os
import subprocess
import sys
import tempfile
import time

# See AGENTS.md: this VM's default no_proxy breaks httpx on localhost URLs.
os.environ["no_proxy"] = "localhost,127.0.0.1"
os.environ["NO_PROXY"] = "localhost,127.0.0.1"

import httpx

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def check(name, cond, detail=""):
    cond = bool(cond)
    print(f"  {'PASS' if cond else 'FAIL'}  {name}" + (f" — {detail}" if detail else ""))
    return cond


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="8006")
    args = ap.parse_args()
    base = f"http://127.0.0.1:{args.port}"
    tmp = tempfile.mkdtemp(prefix="ao-verify-")
    db = os.path.join(tmp, "verify.db")
    env = dict(os.environ, AO_DB=db, LLM_MODE="mock",
               no_proxy="localhost,127.0.0.1",
               NO_PROXY="localhost,127.0.0.1",
               PYTHONPATH=os.path.dirname(os.path.dirname(
                   os.path.abspath(__file__))))
    root = env["PYTHONPATH"]
    venv_py = os.path.join(root, ".venv", "bin", "python")
    py = venv_py if os.path.exists(venv_py) else sys.executable
    proc = subprocess.Popen(
        [py, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1",
         "--port", args.port], cwd=root, env=env,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    ok = True
    try:
        with httpx.Client(timeout=30) as c:
            for _ in range(30):
                try:
                    if c.get(f"{base}/health").status_code == 200:
                        break
                except Exception:
                    time.sleep(1)
            else:
                print("FAIL  server did not start")
                return 1

            ok &= check("health ok", True)
            d = c.post(f"{base}/ask",
                       json={"question": "What is the price of chicken popcorn?"}).json()
            ok &= check("ask returns answer + trace_id",
                        d.get("answer") and d.get("trace_id"),
                        f"id={d.get('request_id')} model={d.get('model')}")
            ok &= check("mock model labelled mock-llm",
                        d.get("model") == "mock-llm", d.get("model", ""))
            first_id = d["request_id"]

            # 19 more asks -> 20 total, so the 20th is shadow-sampled (5%)
            for i in range(19):
                c.post(f"{base}/ask",
                       json={"question": f"What is {i} + {i}?"}).raise_for_status()

            fb = c.post(f"{base}/feedback",
                        json={"request_id": first_id, "vote": "up"})
            ok &= check("feedback accepted", fb.status_code == 200)
            bad = c.post(f"{base}/feedback",
                         json={"request_id": 99999, "vote": "up"})
            ok &= check("feedback on unknown id -> 404",
                        bad.status_code == 404)

            s = c.get(f"{base}/api/stats").json()
            t = s["totals"]
            ok &= check("20 requests recorded", t["requests"] == 20,
                        f"got {t['requests']}")
            ok &= check("tool span per ask (>=20 tool calls)",
                        t["tool_calls"] >= 20, f"got {t['tool_calls']}")
            ok &= check("spans recorded", t["spans"] >= 60,
                        f"got {t['spans']}")
            ok &= check("exactly 1 shadow run at 5%",
                        t["shadow_runs"] == 1, f"got {t['shadow_runs']}")
            ok &= check("shadow comparison has primary + shadow runs",
                        s["shadow"]["primary"]["runs"] == 20
                        and s["shadow"]["shadow"]["runs"] == 1)
            ok &= check("SLOs computed (4 entries)",
                        len(s["slos"]) == 4)
            ok &= check("tool p95 SLO passes (local tools are fast)",
                        s["slos"][0]["passed"], str(s["slos"][0]))
            ok &= check("per-tool table non-empty", bool(s["per_tool"]),
                        str(list(s["per_tool"])))
            ok &= check("per-model table has mock-llm",
                        "mock-llm" in s["per_model"])
            ok &= check("feedback counted", t["feedback_up"] == 1)

            tr = c.get(f"{base}/api/traces?limit=200").json()
            ok &= check("traces endpoint returns spans",
                        len(tr["spans"]) > 0)
            names = {x["name"] for x in tr["spans"]}
            ok &= check("trace names include tool spans",
                        any(n.startswith("tool.") for n in names), str(names))

            dash = c.get(f"{base}/")
            ok &= check("dashboard HTML serves",
                        dash.status_code == 200
                        and "Agent Observability" in dash.text)
        print("VERIFY: " + ("ALL PASS" if ok else "FAILURES — see above"))
        return 0 if ok else 1
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except Exception:
            proc.kill()


if __name__ == "__main__":
    raise SystemExit(main())
