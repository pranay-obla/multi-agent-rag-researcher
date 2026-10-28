"""Run real questions through the full graph (real models, tools and Tavily) and print each turn's trace.

Questions in the same thread share conversation memory (in-memory saver), so follow-ups can be tested.
Full answers and traces are written to notes/e2e_run.md.

Usage: python notes/run_questions.py
"""

import asyncio
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv  # noqa: E402
from langgraph.checkpoint.memory import InMemorySaver  # noqa: E402

from src.agents.graph import build_graph, load_tools, new_turn  # noqa: E402

TURNS = [  # (thread, question)
    ("a", "How does Self-RAG decide when to retrieve, and how does it check its own output?"),
    ("b", "What changed in the most recent Model Context Protocol specification release?"),
    ("c", "Summarize the Chain-of-Verification paper."),
    ("d", "Which multi-agent papers in the corpus were published in 2025 or later, and what do they find?"),
    ("d", "Summarize the first one you listed."),
    ("e", "Summarize recent news coverage of the Agent2Agent (A2A) protocol."),
]


def describe(event: dict) -> str | None:
    kind = event["type"]
    if kind == "plan":
        steps = " -> ".join(f"{s['agent']}: {s['task'][:70]}" for s in event["steps"])
        return f"PLAN   {steps}\n         why: {event['reason']}"
    if kind == "agent_route":
        return f"ROUTE  -> {event['next_agent']} ({event['reason'][:110]})"
    if kind == "llm_route":
        return f"LLM    [{event['node']}] {event['model']} via {event['rule']} ({event['prompt_tokens']} tok){' RETRY' if event['attempt'] == 2 else ''}"
    if kind == "llm_done":
        return f"         {event['latency_s']:.2f}s, {event['input_tokens']} in / {event['output_tokens']} out, ${event['cost_usd']:.5f}"
    if kind in ("rag_retrieval", "mcp_tool_call", "sql_query", "paper_fetch", "sql_schema"):
        where = f" [MCP:{event['mcp_server']}]" if event.get("mcp_server") else ""
        args = ", ".join(f"{k}={str(v)[:60]!r}" for k, v in event["args"].items())
        status = "ok" if event["ok"] else f"ERROR {event.get('error', '')[:80]}"
        detail = event.get("result", {})
        if "hits" in detail:
            detail = "; ".join(h["citation"] for h in detail["hits"][:3])
        elif "urls" in detail:
            detail = ", ".join(u[:50] for u in detail["urls"][:3])
        return f"TOOL   [{event['agent']}] {event['tool']}{where}({args}) {status} {event['latency_s']}s | {str(detail)[:140]}"
    if kind == "error":
        return f"ERROR  {event.get('where')}: {event.get('message', '')[:140]}"
    if kind == "final":
        return f"FINAL  {event['mode']}; {event['citations']} citations; {event['failed_steps']} failed steps"
    return None


async def main() -> None:
    load_dotenv(ROOT / ".env")
    tools, _web_problem = await load_tools()
    graph = build_graph(tools, InMemorySaver())
    report = ["# End-to-end run\n"]
    for thread, question in TURNS:
        config = {"configurable": {"thread_id": thread}}
        start = time.perf_counter()
        first_token = None
        async for mode, chunk in graph.astream(new_turn(question), config, stream_mode=["messages", "custom"]):
            if mode == "messages" and first_token is None:
                message, _meta = chunk
                if isinstance(message.content, str) and message.content or isinstance(message.content, list) and any(
                        isinstance(b, dict) and b.get("type") == "text" and b.get("text") for b in message.content):
                    first_token = time.perf_counter() - start
        total = time.perf_counter() - start
        state = (await graph.aget_state(config)).values
        cost = sum(c.get("cost_usd", 0) for c in state["llm_calls"])
        providers = sorted({c["provider"] for c in state["llm_calls"] if c["ok"]})
        verified = sum(c["verified"] for c in state["citations"])
        header = (f"\n=== [{thread}] {question}\n    {total:.1f}s total, first streamed token {first_token or 0:.1f}s, "
                  f"{len(state['llm_calls'])} LLM calls ({', '.join(providers)}), ${cost:.4f}, "
                  f"{verified}/{len(state['citations'])} citations verified, {len(state['errors'])} errors")
        print(header)
        lines = [line for e in state["trace"] if (line := describe(e))]
        print("\n".join("    " + line for line in lines))
        print("    ANSWER: " + state["answer"][:500].replace("\n", " ") + ("..." if len(state["answer"]) > 500 else ""))
        report += [header, "\n```\n" + "\n".join(lines) + "\n```\n", state["answer"], "\n"]
    (ROOT / "notes" / "e2e_run.md").write_text("\n".join(report))


if __name__ == "__main__":
    asyncio.run(main())
