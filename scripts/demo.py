"""Demo batch: fires 20 questions at the running agent (exactly 1 of them,
the 20th, is shadow-sampled at the 5% rate), then submits 5 feedback votes
(4 up, 1 down with a comment) against real request ids.

Usage:  python scripts/demo.py [--base http://127.0.0.1:8005]
"""
import argparse
import os
import sys
import time

os.environ["no_proxy"] = "localhost,127.0.0.1"
os.environ["NO_PROXY"] = "localhost,127.0.0.1"

import httpx

QUESTIONS = [
    "What is the price of chicken popcorn?",
    "How much is the Crispy Chicken Strips 4pcs?",
    "What time does Atti Cafe open?",
    "Tell me about Atti Cafe",
    "How much is the Ultimate Chicken Feast Bucket?",
    "What is 12 + 34?",
    "How much is the High Protein Chicken Salad?",
    "Is Atti Cafe open on Sundays?",
    "What is the price of the Super 10 Combo?",
    "Tell me about Salem",
    "How much is the Egg Salad?",
    "What is 250 - 75?",
    "What is the price of the Tandoori Paneer Tikka Delight Pizza?",
    "Does Atti Cafe deliver?",
    "How much is Fried Chicken 1pc?",
    "What is Budget Bite Box?",
    "How much is the Atti Popcorn Combo?",
    "What is 8 x 7?",
    "How much are Crispy Chicken Wings?",
    "What is the price of the Crispy Chicken Leg 3pcs + Coke?",
]

FEEDBACK = [("up", None), ("up", None), ("down", "Answer was too short"),
            ("up", None), ("up", None)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8005")
    args = ap.parse_args()
    base = args.base.rstrip("/")

    with httpx.Client(timeout=180) as c:
        # wait for the server
        for _ in range(30):
            try:
                if c.get(f"{base}/health").status_code == 200:
                    break
            except Exception:
                pass
            time.sleep(2)
        else:
            print("server did not become healthy", file=sys.stderr)
            return 1

        ids, shadowed = [], []
        for i, q in enumerate(QUESTIONS, 1):
            r = c.post(f"{base}/ask", json={"question": q})
            r.raise_for_status()
            d = r.json()
            ids.append(d["request_id"])
            if d["shadow_sampled"]:
                shadowed.append(d["request_id"])
            print(f"[{i:2d}/20] id={d['request_id']} shadow={d['shadow_sampled']} "
                  f"model={d['model']} {d['latency_ms']}ms "
                  f"{d['tokens']['total']}tok :: {q}")

        for rid, (vote, comment) in zip(ids[:5], FEEDBACK):
            r = c.post(f"{base}/feedback",
                       json={"request_id": rid, "vote": vote,
                             "comment": comment})
            r.raise_for_status()
            print(f"feedback: request {rid} -> {vote}"
                  + (f" ({comment})" if comment else ""))

        stats = c.get(f"{base}/api/stats").json()["totals"]
        print("\nDemo done.")
        print(f"  requests={stats['requests']} tool_calls={stats['tool_calls']} "
              f"spans={stats['spans']} shadow_runs={stats['shadow_runs']} "
              f"tokens={stats['total_tokens']} "
              f"positive={stats['positive_pct']}% "
              f"({stats['feedback_up']} up / {stats['feedback_down']} down)")
        print(f"  shadow-sampled request ids: {shadowed}")
        print(f"  dashboard: {base}/")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
