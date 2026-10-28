"""Run the test set through the real system and save what RAGAS needs, plus latency and cost.

Each question in eval/testset.json goes through the same code path as the chat page (the SSE generator
in src/api/streaming.py, run in process on an in-memory checkpointer, one fresh session per question).
For every question this records:
- the final answer, the plan, the providers and every model call (rule, latency, tokens, cost),
- timing: time to the first answer token, total, LLM/retrieval/web/SQL time, planning/agent/merge stages,
- every passage the agents retrieved (search hits, fetched paper text, SQL rows, web results), captured
  with a LangChain callback so pre-fetched and agent-requested tool calls are both included,
- whether the reference chunks listed in the test set were among the retrieved passages.

Provider modes (--provider): `routed` uses the production router; `openai` and `anthropic` force every
call onto that provider. A failed call still falls back to the other provider; fallbacks are counted.

Usage (app virtualenv, from the project root):
    python -m eval.collect --provider routed
    python -m eval.collect --provider openai --only R01,D02     # re-run some questions, keep the others
    FAST_PATHS=0 python -m eval.collect --provider routed       # without the TTFT fast paths
Writes eval/runs/<provider>.jsonl, or <provider>-fastoff.jsonl when FAST_PATHS=0. Scoring is a separate
step: eval/score.py.
"""

import argparse
import asyncio
import json
import logging
import os
import statistics
import time
import uuid
from pathlib import Path

from dotenv import load_dotenv
from langchain_core.callbacks import AsyncCallbackHandler
from langgraph.checkpoint.memory import InMemorySaver

from src.agents import models, router
from src.agents.graph import build_graph, load_tools
from src.agents.workers import fast_paths_enabled
from src.api.streaming import chat_events
from src.tools.tavily_mcp import MAX_EXTRACT_CHARS, MAX_SNIPPET_CHARS, redact

ROOT = Path(__file__).resolve().parent.parent
EVAL_DIR = ROOT / "eval"
RUNS_DIR = EVAL_DIR / "runs"
WARMUP_QUESTION = "How many papers are in the corpus?"  # opens model clients before the timed questions
CALL_FIELDS = ("node", "kind", "provider", "model", "rule", "fast", "ok", "fallback", "latency_s",
               "input_tokens", "output_tokens", "cost_usd")


class ToolRecorder(AsyncCallbackHandler):
    """Collects the output of every tool call in one turn. A tool that calls another tool (the Tavily
    wrapper calls the raw MCP tool) is recorded once, as the outer call: that is what the agent saw."""

    def __init__(self):
        self.names: dict = {}  # run_id -> tool name, or None for a nested call
        self.results: list[tuple[str, str]] = []

    async def on_tool_start(self, serialized, input_str, *, run_id, parent_run_id=None, **kwargs):
        nested = parent_run_id is not None and parent_run_id in self.names
        self.names[run_id] = None if nested else (serialized or {}).get("name") or kwargs.get("name")

    async def on_tool_end(self, output, *, run_id, **kwargs):
        if name := self.names.get(run_id):
            self.results.append((name, models.text_of(output)))


def contexts_from(name: str, content: str) -> list[str]:
    """What one tool result contributes to RAGAS `retrieved_contexts`: one string per passage, paper,
    query result or web page, labelled the way the agent saw it."""
    try:
        data = json.loads(content)
    except (json.JSONDecodeError, TypeError):
        return []  # tool errors and the schema description are not evidence
    if name == "search_papers" and isinstance(data, list):
        return [f"{h['citation']} {h['title']}\n{h['text']}" for h in data]
    if name == "get_paper" and isinstance(data, dict) and data.get("text"):
        return [f"[arXiv:{data['arxiv_id']}] {data['title']}\n{data['text']}"]
    if name == "run_sql" and isinstance(data, dict) and "rows" in data:
        return [f"[sql] {data['sql']}\ncolumns: {json.dumps(data['columns'])}\nrows: {json.dumps(data['rows'], default=str)}"]
    if name in ("tavily_search", "tavily_extract") and isinstance(data, dict):
        cap = MAX_SNIPPET_CHARS if name == "tavily_search" else MAX_EXTRACT_CHARS
        return [f"[web: {r['url']}] {r.get('title') or ''}".rstrip() + "\n" + (r.get("content") or r.get("raw_content") or "")[:cap]
                for r in data.get("results", []) if r.get("url")]
    return []


def contexts_for(results: list[tuple[str, str]]) -> list[str]:
    """All retrieved contexts of a turn in retrieval order, without exact repeats (a pre-fetched passage
    the agent searched for again counts once)."""
    contexts = []
    for name, content in results:
        contexts += [c for c in contexts_from(name, content) if c not in contexts]
    return contexts


def _squash(text: str) -> str:
    return " ".join(text.split())


def load_chunk_texts(chunk_ids: set[str]) -> dict[str, str]:
    found = {}
    with (ROOT / "data" / "chunks.jsonl").open() as f:
        for line in f:
            chunk = json.loads(line)
            if chunk["chunk_id"] in chunk_ids:
                found[chunk["chunk_id"]] = chunk["text"]
    return found


def gold_found(gold: dict[str, str], contexts: list[str]) -> dict[str, bool]:
    """Was each reference chunk among the retrieved contexts? Matched on the chunk's last 200 characters:
    get_paper trims the overlap at the start of each chunk, never the end."""
    joined = _squash("\n".join(contexts))
    return {chunk_id: _squash(text)[-200:] in joined for chunk_id, text in gold.items()}


def run_mode(provider: str) -> str:
    """Name of the run (and its file): a run with the fast paths off is kept apart from the normal one."""
    return provider if fast_paths_enabled() else f"{provider}-fastoff"


def force_provider(provider: str) -> None:
    """Send every routed call to `provider`. call_with_fallback still retries a failed call on the other one."""
    production_rule = router.rule_for

    def forced(kind: str, prompt_tokens: int) -> router.Route:
        route = production_rule(kind, prompt_tokens)
        return router.Route(provider, route.fast, f"forced-{provider}",
                            f"evaluation run, every call on {provider} (production rule {route.rule} picks {route.provider})")

    router.rule_for = forced


async def ask(graph, question: str, mode: str) -> dict:
    recorder = ToolRecorder()
    session = f"eval-{mode}-{uuid.uuid4().hex[:12]}"
    done = None
    async for frame in chat_events(graph, question, session, callbacks=[recorder]):
        if frame.startswith(":"):
            continue  # heartbeat
        event, data = frame.split("\n")[:2]
        if event == "event: done":
            done = json.loads(data.removeprefix("data: "))
    state = (await graph.aget_state({"configurable": {"thread_id": session}})).values
    calls = [{k: c.get(k) for k in CALL_FIELDS} for c in state.get("llm_calls", [])]

    def latency_of(node: str) -> float:
        return round(sum(c["latency_s"] or 0 for c in calls if c["node"] == node), 2)

    return {
        "answer": done["answer"],
        "plan": [step["agent"] for step in done["plan"] or []],
        "contexts": contexts_for(recorder.results),
        "tool_calls": [name for name, _ in recorder.results],
        "ttft_s": done["timing"]["ttft_s"],
        "total_s": done["timing"]["total_s"],
        "timing": done["timing"],
        "stages": {"plan_s": latency_of("supervisor"), "merge_s": latency_of("finalize"),
                   "agents": [{k: o.get(k) for k in ("agent", "ok", "latency_s", "tools_used")} for o in state.get("agent_outputs", [])]},
        "providers": done["providers"],
        "llm_calls": calls,
        "fallbacks": sum(1 for c in calls if c["fallback"] or str(c["rule"]).startswith("fallback")),
        "cost_usd": done["cost_usd"],
        "citations": len(state.get("citations", [])),
        "verified_citations": sum(1 for c in state.get("citations", []) if c.get("verified")),
        "errors": done["errors"],
    }


def write_records(path: Path, records: dict, order: list[str]) -> None:
    lines = [redact(json.dumps(records[i], ensure_ascii=False)) for i in order if i in records]
    path.write_text("\n".join(lines) + "\n")


async def main_async(args) -> None:
    testset = json.loads((EVAL_DIR / "testset.json").read_text())
    only = set(filter(None, args.only.split(",")))
    items = [q for q in testset if not only or q["id"] in only]
    if not items:
        raise SystemExit(f"No test set questions match --only {args.only}")
    if args.provider != "routed":
        force_provider(args.provider)
    mode = run_mode(args.provider)

    tools, web_problem = await load_tools()
    print(f"mode {mode}, {len(items)} questions, fast paths {'on' if fast_paths_enabled() else 'off'}, "
          f"web search {'available' if not web_problem else 'UNAVAILABLE: ' + web_problem}")
    graph = build_graph(tools, InMemorySaver())
    gold_texts = load_chunk_texts({c for q in items for c in q["gold_chunks"]})

    RUNS_DIR.mkdir(exist_ok=True)
    out = RUNS_DIR / f"{mode}.jsonl"
    records = {}
    if only and out.exists():  # re-running a few questions: keep the other results
        records = {r["id"]: r for r in (json.loads(line) for line in out.read_text().splitlines() if line.strip())}
    order = [q["id"] for q in testset]

    if not args.no_warmup:
        router.reset_health()
        await ask(graph, WARMUP_QUESTION, mode)

    print(f"{'id':4} {'plan':15} {'TTFT':>6} {'total':>6} {'cost':>8} {'ctx':>3} {'gold':>5} {'fb':>2}  providers / errors")
    for item in items:
        router.reset_health()  # a provider failure in one question must not reroute the next one
        base = {"id": item["id"], "kind": item["kind"], "topic": item["topic"], "mode": mode, "provider": args.provider,
                "question": item["question"], "expected_plan": item["expected_plan"],
                "fast_paths": fast_paths_enabled(), "at": time.strftime("%Y-%m-%dT%H:%M:%S")}
        try:
            result = await ask(graph, item["question"], mode)
        except Exception as error:  # a crash in one question is recorded, and the run goes on
            records[item["id"]] = {**base, "error": redact(f"{type(error).__name__}: {error}")[:500]}
            write_records(out, records, order)
            print(f"{item['id']:4} CRASHED: {records[item['id']]['error'][:150]}")
            continue
        gold = {c: gold_texts[c] for c in item["gold_chunks"] if c in gold_texts}
        result["gold_found"] = gold_found(gold, result["contexts"])
        result["plan_ok"] = result["plan"] == item["expected_plan"]
        records[item["id"]] = {**base, **result}
        write_records(out, records, order)  # after every question, so an interrupted run keeps its results

        hits = sum(result["gold_found"].values())
        print(f"{item['id']:4} {'+'.join(result['plan']) + ('' if result['plan_ok'] else ' (!)'):15} "
              f"{result['ttft_s'] or 0:6.2f} {result['total_s']:6.2f} {result['cost_usd']:8.5f} {len(result['contexts']):3d} "
              f"{f'{hits}/{len(gold)}' if gold else '-':>5} {result['fallbacks']:2d}  {','.join(result['providers'])}"
              f"{'  ERRORS: ' + json.dumps(result['errors'])[:200] if result['errors'] else ''}")

    done = [r for r in records.values() if "error" not in r]
    if done:
        gold_total = sum(len(r["gold_found"]) for r in done)
        print(f"\n{len(done)} answered, {len(records) - len(done)} crashed | median TTFT "
              f"{statistics.median(r['ttft_s'] or 0 for r in done):.2f}s, median total {statistics.median(r['total_s'] for r in done):.2f}s | "
              f"cost {sum(r['cost_usd'] for r in done):.4f} USD ({sum(r['cost_usd'] for r in done) / len(done):.5f}/question) | "
              f"plans as expected {sum(r['plan_ok'] for r in done)}/{len(done)} | "
              f"reference chunks retrieved {sum(sum(r['gold_found'].values()) for r in done)}/{gold_total} | "
              f"fallbacks {sum(r['fallbacks'] for r in done)}")
    print(f"Saved {out.relative_to(ROOT)}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--provider", choices=("routed", "openai", "anthropic"), default="routed")
    parser.add_argument("--only", default="", help="comma-separated question ids, e.g. R01,D02")
    parser.add_argument("--no-warmup", action="store_true", help="skip the untimed warm-up question")
    args = parser.parse_args()
    os.chdir(ROOT)  # the tools find data/ and chroma_index/ relative to the project root
    load_dotenv(ROOT / ".env")
    logging.basicConfig(level=logging.WARNING)
    for noisy in ("httpx", "httpx2"):  # request lines would include the key-bearing Tavily MCP URL
        logging.getLogger(noisy).setLevel(logging.WARNING)
    asyncio.run(main_async(args))


if __name__ == "__main__":
    main()
