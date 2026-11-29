#!/usr/bin/env bash
# agent-observability — one-command demo.
#   ./run.sh
# Starts the agent + dashboard on http://127.0.0.1:8005, warms the local
# Ollama model, fires the 20-question demo batch (incl. 1 shadow run and
# 5 feedback votes), then keeps serving until Ctrl-C.
# No external services required. If Ollama is not running it is started
# from ~/workspace/tools/ollama/dist/bin/ollama; if it is unreachable the
# agent falls back to a clearly-labelled deterministic mock LLM.
set -euo pipefail
cd "$(dirname "$0")"
# This VM's default no_proxy breaks httpx on localhost URLs; narrow it.
export no_proxy="localhost,127.0.0.1" NO_PROXY="localhost,127.0.0.1"

PORT="${AO_PORT:-8005}"
OLLAMA_BIN="${OLLAMA_BIN:-$HOME/workspace/tools/ollama/dist/bin/ollama}"

if [ ! -d .venv ]; then
  python3 -m venv .venv
  .venv/bin/pip install -q -r requirements.txt
fi

# --- Ollama (optional but preferred) ---
if curl -s -m 3 http://127.0.0.1:11434/api/tags >/dev/null 2>&1; then
  echo "Ollama already running."
else
  if [ -x "$OLLAMA_BIN" ]; then
    echo "Starting Ollama in the background..."
    nohup "$OLLAMA_BIN" serve > ollama-serve.log 2>&1 &
    for _ in $(seq 1 30); do
      curl -s -m 2 http://127.0.0.1:11434/api/tags >/dev/null 2>&1 && break
      sleep 2
    done
  else
    echo "Ollama not found at $OLLAMA_BIN — demo will use the labelled mock LLM."
  fi
fi

# --- warm the model so the first demo query is not a cold-load outlier ---
if curl -s -m 3 http://127.0.0.1:11434/api/tags >/dev/null 2>&1; then
  echo "Warming up qwen2.5:3b-instruct (one tiny call; can take a minute on CPU)..."
  .venv/bin/python - "$OLLAMA_BIN" <<'EOF' || echo "warm-up failed — continuing anyway (first query will be slow)"
import json, sys, urllib.request
req = urllib.request.Request("http://127.0.0.1:11434/api/generate",
    data=json.dumps({"model": "qwen2.5:3b-instruct", "prompt": "hi",
                     "stream": False, "options": {"num_predict": 5}}).encode(),
    headers={"Content-Type": "application/json"})
with urllib.request.urlopen(req, timeout=300) as r:
    print("warm-up ok:", json.loads(r.read())["response"][:40].replace("\n", " "))
EOF
fi

# --- start the server ---
echo "Starting agent-observability on http://127.0.0.1:$PORT ..."
.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port "$PORT" > server.log 2>&1 &
SERVER_PID=$!
trap 'kill $SERVER_PID 2>/dev/null || true' EXIT INT TERM

for _ in $(seq 1 30); do
  curl -s -m 2 "http://127.0.0.1:$PORT/health" >/dev/null 2>&1 && break
  sleep 1
done

# --- demo batch: 20 questions, 1 shadow run, 5 feedback votes ---
.venv/bin/python scripts/demo.py --base "http://127.0.0.1:$PORT"

echo ""
echo "Demo data is live. Open the dashboard:"
echo "  http://127.0.0.1:$PORT/"
echo "Try it yourself: ask a question, then vote thumbs up/down."
echo "Press Ctrl-C to stop the server."
wait $SERVER_PID
