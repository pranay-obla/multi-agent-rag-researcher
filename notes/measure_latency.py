"""Time questions through the real HTTP/SSE path, as a browser sees it.

Per run: time to the first answer `token` frame (TTFT) and to `done`, the server's breakdown (LLM,
retrieval, web, SQL time), and a per-step timeline built from the trace frames (planning, each agent,
the merge call). Each run uses a fresh session. Results are appended to notes/latency_runs.jsonl.

Usage:
    python notes/measure_latency.py [base_url] [--repeat N] [--only KIND]
    (default base_url http://localhost:8090, N = 1)
"""

import argparse
import json
import statistics
import time
import uuid
from pathlib import Path

import httpx

QUESTIONS = [
    ("research-corpus", "How does Self-RAG decide when to retrieve?"),
    ("research-corpus", "What is the lost-in-the-middle effect?"),
    ("research-web", "What changed in the most recent Model Context Protocol specification release?"),
    ("data", "How many papers in the corpus are about tool use, and from which years?"),
    ("summary", "Summarize the ReAct paper."),
    ("multi-step", "Which RAG papers in the corpus are from 2024, and what do they propose?"),
]


def ask(base: str, question: str) -> dict:
    start = time.perf_counter()
    ttft, done, trace = None, None, []
    body = {"query": question, "session_id": f"latency-{uuid.uuid4().hex[:12]}"}
    with httpx.stream("POST", f"{base}/api/chat", json=body, timeout=180) as response:
        response.raise_for_status()
        event = None
        for line in response.iter_lines():
            if line.startswith("event: "):
                event = line[7:]
                if event == "token" and ttft is None:
                    ttft = time.perf_counter() - start
            elif line.startswith("data: "):
                data = json.loads(line[6:])
                if event == "trace":
                    trace.append({**data, "client_s": round(time.perf_counter() - start, 2)})
                elif event == "done":
                    done = data
    return {"client_ttft_s": round(ttft, 2) if ttft else None, "client_total_s": round(time.perf_counter() - start, 2),
            "steps": timeline(trace), "calls": calls(trace),
            **{k: done[k] for k in ("timing", "llm_calls", "providers", "cost_usd", "errors", "plan")}}


def calls(trace: list[dict]) -> list[dict]:
    """Every model call: which node, which model and rule, how long, how many tokens."""
    rows, pending = [], {}
    for event in trace:
        if event["type"] == "llm_route":
            pending[event["node"]] = event
        elif event["type"] == "llm_done" and event["node"] in pending:
            route = pending.pop(event["node"])
            rows.append({"node": event["node"], "model": route["model"], "rule": route["rule"],
                         "prompt_tokens": route["prompt_tokens"], "latency_s": event["latency_s"],
                         "input_tokens": event["input_tokens"], "output_tokens": event["output_tokens"]})
    return rows


def timeline(trace: list[dict]) -> list[str]:
    """'planning 1.3s', 'data 3.1s (2 calls, tools: run_sql)', ... in the order they happened."""
    steps, llm_by_node = [], {}
    for event in trace:
        if event["type"] == "llm_done":
            llm_by_node.setdefault(event["node"], []).append(event["latency_s"])
        if event["type"] == "plan":
            steps.append(f"planning {sum(llm_by_node.get('supervisor', [])):.1f}s")
        elif event["type"] == "agent_end":
            n = len(llm_by_node.get(event["agent"], []))
            tools = ", ".join(event["tools_used"]) or "none"
            steps.append(f"{event['agent']} {event['latency_s']:.1f}s ({n} calls; tools: {tools})")
            llm_by_node[event["agent"]] = []
        elif event["type"] == "final" and llm_by_node.get("finalize"):
            steps.append(f"merge {sum(llm_by_node['finalize']):.1f}s")
    return steps


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("base_url", nargs="?", default="http://localhost:8090")
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--only", help="run only questions of this kind, e.g. multi-step")
    parser.add_argument("--skip", default="", help="comma-separated kinds to leave out, e.g. research-web")
    parser.add_argument("--label", default="", help="tag stored with each run, e.g. fast-paths-off")
    args = parser.parse_args()
    base = args.base_url.rstrip("/")
    out = Path(__file__).resolve().parent / "latency_runs.jsonl"
    skip = set(filter(None, args.skip.split(",")))
    questions = [q for q in QUESTIONS if (not args.only or q[0] == args.only) and q[0] not in skip]

    # Confirm which server will answer: a stale server still holding the port once made a whole
    # "fast-paths-on" run measure the old code.
    health = httpx.get(f"{base}/api/health", timeout=30).json()
    print(f"server pid {health.get('pid')} started {health.get('started_at')}, fast paths "
          f"{'on' if health.get('fast_paths') else 'off' if 'fast_paths' in health else 'UNKNOWN (old server code)'}")
    expected = {"on": True, "off": False}.get(args.label.rsplit("-", 1)[-1])
    if expected is not None and health.get("fast_paths") is not expected:
        raise SystemExit(f"Label {args.label!r} doesn't match the server (fast_paths={health.get('fast_paths')}). "
                         "Is another server holding the port?")

    results = []
    print(f"{'kind':16} {'TTFT':>6} {'total':>6} {'LLM':>6} {'retr':>5} {'web':>5} {'calls':>5} {'cost':>8}  steps")
    for round_ in range(args.repeat):
        for kind, question in questions:
            r = ask(base, question)
            t = r["timing"]
            results.append((kind, question, r))
            print(f"{kind:16} {r['client_ttft_s'] or 0:6.2f} {r['client_total_s']:6.2f} {t['llm_s']:6.2f} {t['retrieval_s']:5.2f} "
                  f"{t['web_s']:5.2f} {r['llm_calls']:5d} {r['cost_usd']:8.5f}  {' | '.join(r['steps'])}"
                  f"{'  ERRORS: ' + str(r['errors']) if r['errors'] else ''}")
            with out.open("a") as f:
                f.write(json.dumps({"base": base, "label": args.label, "server_pid": health.get("pid"),
                                    "server_fast_paths": health.get("fast_paths"), "kind": kind, "question": question, "round": round_ + 1,
                                    "at": time.strftime("%Y-%m-%dT%H:%M:%S"), **r}) + "\n")

    if args.repeat > 1:
        print(f"\nMedians over {args.repeat} runs:")
        for kind, question in questions:
            runs = [r for k, q, r in results if q == question]
            ttft = statistics.median(r["client_ttft_s"] or 0 for r in runs)
            total = statistics.median(r["client_total_s"] for r in runs)
            ttfts = ", ".join(f"{r['client_ttft_s'] or 0:.1f}" for r in runs)
            print(f"  {kind:16} TTFT {ttft:5.2f}s (runs: {ttfts})  total {total:5.2f}s  | {question[:50]}")


if __name__ == "__main__":
    main()
