"""Time to first token on Cloud Run: cold start (first request after the service scaled to zero) vs warm.

Each round sends one chat question to an idle service (the cold request), checks with /api/health that
this request started a new instance, then sends the same question --warm more times to that instance.
Between rounds it waits --idle-min minutes so the service scales back to zero (Cloud Run keeps an idle
instance for up to about 15 minutes). TTFT is measured on this machine, as a user sees it: from sending
the request to the first answer token. A cold request's TTFT includes starting the container, importing
the app and opening the Chroma index and the Tavily MCP connection (the port opens only after that).

How a cold start is detected: the server sets `started_at` (UTC) at the end of its startup, so a request
that was sent before that time is the one that started the instance.

Usage (app virtualenv, project root; caffeinate keeps the Mac awake during the waits):
    caffeinate -i python eval/cold_warm.py https://YOUR-SERVICE-URL --rounds 3
Appends one line per request to eval/latency/cloud_run.jsonl and prints a summary.
"""

import argparse
import json
import statistics
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

QUESTION = "How does Self-RAG decide when to retrieve?"  # one research step: the most common path
OUT = Path(__file__).resolve().parent / "latency" / "cloud_run.jsonl"
CLOCK_SLACK_S = 2  # started_at has 1 s resolution, and the two clocks differ slightly


def ask(base: str, question: str) -> dict:
    session = f"coldwarm-{uuid.uuid4().hex[:12]}"
    sent_at = datetime.now(timezone.utc)
    start = time.perf_counter()
    ttft, done, event = None, None, None
    with httpx.stream("POST", f"{base}/api/chat", json={"query": question, "session_id": session}, timeout=300) as response:
        response.raise_for_status()
        for line in response.iter_lines():
            if line.startswith("event: "):
                event = line[7:]
                if event == "token" and ttft is None:
                    ttft = time.perf_counter() - start
            elif line.startswith("data: ") and event == "done":
                done = json.loads(line[6:])
    total = time.perf_counter() - start
    httpx.post(f"{base}/api/reset", json={"session_id": session}, timeout=60)  # leave no test sessions in Firestore
    return {"sent_at": sent_at.isoformat(timespec="seconds"), "client_ttft_s": round(ttft, 2) if ttft else None,
            "client_total_s": round(total, 2), "server_timing": done["timing"], "cost_usd": done["cost_usd"],
            "providers": done["providers"], "errors": done["errors"], "_sent_at": sent_at}


def instance_started(base: str) -> datetime:
    health = httpx.get(f"{base}/api/health", timeout=60).json()
    return datetime.fromisoformat(health["started_at"]).replace(tzinfo=timezone.utc)  # the container runs in UTC


def record(result: dict, **fields) -> dict:
    row = {**{k: v for k, v in result.items() if not k.startswith("_")}, **fields}
    with OUT.open("a") as f:
        f.write(json.dumps(row) + "\n")
    return row


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("base_url")
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--warm", type=int, default=3, help="warm requests after each cold one")
    parser.add_argument("--idle-min", type=float, default=20, help="minutes to wait between rounds")
    parser.add_argument("--wait-first", action="store_true", help="also wait before the first round")
    args = parser.parse_args()
    base = args.base_url.rstrip("/")
    OUT.parent.mkdir(exist_ok=True)
    run_id = time.strftime("%Y%m%d-%H%M%S")
    rows = []

    for round_ in range(1, args.rounds + 1):
        if round_ > 1 or args.wait_first:
            until = datetime.now() + timedelta(minutes=args.idle_min)
            print(f"Waiting {args.idle_min:g} min for the service to scale to zero (until {until:%H:%M}) ...", flush=True)
            time.sleep(args.idle_min * 60)

        first = ask(base, QUESTION)
        started = instance_started(base)
        cold = started >= first["_sent_at"] - timedelta(seconds=CLOCK_SLACK_S)
        startup = round((started - first["_sent_at"]).total_seconds(), 1) if cold else None
        rows.append(record(first, run=run_id, round=round_, kind="cold" if cold else "first-but-warm",
                           instance_started_at=started.isoformat(), instance_startup_s=startup))
        print(f"round {round_}: {'COLD' if cold else 'first request found a warm instance (not counted as cold)'}  "
              f"TTFT {first['client_ttft_s']}s  total {first['client_total_s']}s  server TTFT {first['server_timing']['ttft_s']}s"
              + (f"  instance ready {startup}s after the request was sent" if cold else ""), flush=True)

        for i in range(args.warm):
            warm = ask(base, QUESTION)
            rows.append(record(warm, run=run_id, round=round_, kind="warm"))
            print(f"         warm {i + 1}: TTFT {warm['client_ttft_s']}s  total {warm['client_total_s']}s  "
                  f"server TTFT {warm['server_timing']['ttft_s']}s", flush=True)

    cold_rows = [r for r in rows if r["kind"] == "cold"]
    warm_rows = [r for r in rows if r["kind"] == "warm"]
    print(f"\nQuestion: {QUESTION!r} ({len(cold_rows)} cold, {len(warm_rows)} warm requests)")
    for name, group in (("cold", cold_rows), ("warm", warm_rows)):
        if group:
            ttfts = [r["client_ttft_s"] for r in group if r["client_ttft_s"]]
            print(f"  {name:4}  TTFT median {statistics.median(ttfts):.2f}s (min {min(ttfts):.2f}, max {max(ttfts):.2f})  "
                  f"total median {statistics.median(r['client_total_s'] for r in group):.2f}s  "
                  f"server TTFT median {statistics.median(r['server_timing']['ttft_s'] for r in group):.2f}s")
    if cold_rows and warm_rows:
        gap = statistics.median(r["client_ttft_s"] for r in cold_rows) - statistics.median(r["client_ttft_s"] for r in warm_rows)
        startups = [r["instance_startup_s"] for r in cold_rows]
        print(f"  cold-start penalty on TTFT: {gap:.2f}s (instance ready {statistics.median(startups):.1f}s after the request, median)")
    print(f"Saved to {OUT}")


if __name__ == "__main__":
    main()
