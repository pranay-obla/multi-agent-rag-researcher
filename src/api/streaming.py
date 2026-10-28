"""Turn one graph run into Server-Sent Events for the chat page.

Frames (how the page uses them: docs/frontend.md):
- token     {"text", "segment"}   answer text as it is generated
- trace     {...}                 every orchestration event (agent_route, llm_route, rag_retrieval,
                                  mcp_tool_call, sql_query, ...); also {"type": "retract", "segment"}
- citation  {...}                 one per source the final answer cites
- error     {"message", "fatal", ...}
- done      {"answer", "timing", "cost_usd", ...}   always the last frame; `answer` is authoritative

Only answer tokens are streamed: the supervisor's JSON plan and worker tool-call turns are not.
With a one-step plan the answering worker's tokens stream; with several steps, finalize's synthesis does.
"""

import asyncio
import json
import logging
import time
from collections.abc import AsyncIterator

from langchain_core.messages import AIMessageChunk

from src.agents import models
from src.agents.graph import new_turn

logger = logging.getLogger(__name__)
HEARTBEAT_S = 15  # keeps proxies from closing the connection during long tool calls


def sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"


def _origin(namespace: tuple, metadata: dict) -> str:
    """Which graph node produced a token: 'supervisor', 'finalize', or a worker name."""
    if namespace:
        return namespace[0].split(":")[0]
    return metadata.get("langgraph_node", "")


def timing_summary(state: dict, total_s: float, ttft_s: float | None) -> dict:
    tool_time = {}
    for event in state.get("trace", []):
        if "latency_s" in event and event["type"] in ("rag_retrieval", "mcp_tool_call", "sql_query", "paper_fetch"):
            tool_time[event["type"]] = tool_time.get(event["type"], 0) + event["latency_s"]
    calls = state.get("llm_calls", [])
    return {
        "total_s": round(total_s, 2),
        "ttft_s": round(ttft_s, 2) if ttft_s is not None else None,
        "llm_s": round(sum(c.get("latency_s", 0) for c in calls), 2),
        "retrieval_s": round(tool_time.get("rag_retrieval", 0) + tool_time.get("paper_fetch", 0), 2),
        "web_s": round(tool_time.get("mcp_tool_call", 0), 2),
        "sql_s": round(tool_time.get("sql_query", 0), 2),
    }


async def chat_events(graph, query: str, session_id: str, callbacks: list | None = None) -> AsyncIterator[str]:
    config = {"configurable": {"thread_id": session_id}}
    if callbacks:  # the evaluation harness records every tool result this way (eval/collect.py)
        config["callbacks"] = callbacks
    queue: asyncio.Queue = asyncio.Queue()
    start = time.perf_counter()

    async def produce():
        try:
            async for item in graph.astream(new_turn(query), config, stream_mode=["messages", "custom"], subgraphs=True):
                await queue.put(("item", item))
        except Exception as error:  # surfaced as an error frame; the stream still ends with done
            logger.exception("graph run failed for session %s", session_id)
            await queue.put(("error", error))
        finally:
            await queue.put(("end", None))

    producer = asyncio.create_task(produce())
    answer_source, first_token_s, first_segment, retracted, fatal = None, None, None, set(), None
    try:
        while True:
            try:
                kind, payload = await asyncio.wait_for(queue.get(), timeout=HEARTBEAT_S)
            except TimeoutError:
                yield ": heartbeat\n\n"
                continue
            if kind == "end":
                break
            if kind == "error":
                fatal = f"{type(payload).__name__}: {str(payload)[:300]}"
                yield sse("error", {"message": fatal, "fatal": True})
                continue

            namespace, mode, chunk = payload
            if mode == "custom":
                if chunk.get("type") == "plan":
                    answer_source = chunk["steps"][0]["agent"] if len(chunk["steps"]) == 1 else "finalize"
                yield sse("trace", chunk)
                if chunk.get("type") == "error" and chunk.get("where") == "worker":
                    yield sse("error", {"message": f"The {chunk['agent']} step failed: {chunk['message']}",
                                        "agent": chunk["agent"], "fatal": False})
                continue

            message, metadata = chunk
            if not isinstance(message, AIMessageChunk) or _origin(namespace, metadata) != answer_source:
                continue
            segment = message.id or "answer"
            if message.tool_call_chunks:  # this model turn is a tool call, not the answer
                if segment not in retracted:
                    retracted.add(segment)
                    if segment == first_segment:  # the "first token" was not answer text after all
                        first_token_s = first_segment = None
                    yield sse("trace", {"type": "retract", "segment": segment})
                continue
            text = models.text_of(message)
            if text and segment not in retracted:
                if first_token_s is None:
                    first_token_s, first_segment = time.perf_counter() - start, segment
                yield sse("token", {"text": text, "segment": segment})
    except (GeneratorExit, asyncio.CancelledError):
        producer.cancel()  # client went away: stop spending tokens on this turn, and send nothing more
        raise

    state = (await graph.aget_state(config)).values
    for citation in state.get("citations", []):
        yield sse("citation", citation)
    total_s = time.perf_counter() - start
    calls = state.get("llm_calls", [])
    done = {
        "session_id": session_id,
        "answer": state.get("answer") or ("Sorry, something went wrong while answering." if fatal else ""),
        "plan": state.get("plan"),
        "route_reason": state.get("route_reason"),
        "providers": sorted({c["provider"] for c in calls if c.get("ok")}),
        "llm_calls": len(calls),
        "cost_usd": round(sum(c.get("cost_usd", 0) for c in calls), 6),
        "timing": timing_summary(state, total_s, first_token_s),
        "errors": state.get("errors", []) + ([{"agent": "graph", "kind": "fatal", "message": fatal}] if fatal else []),
    }
    logger.info("turn session=%s total=%.2fs ttft=%s cost=$%.5f providers=%s errors=%d", session_id,
                total_s, done["timing"]["ttft_s"], done["cost_usd"], done["providers"], len(done["errors"]))
    yield sse("done", done)
