"""HTTP/SSE behaviour of the API with scripted models (no network). The app's startup (real tools) is
skipped; each test puts a graph built from fake tools into app.state."""

import json

import httpx
import pytest
from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import InMemorySaver

from src.agents import graph as graph_module
from src.agents import models, router
from src.api.app import app
from tests.fakes import ScriptedModel, Sleep, fake_tools, plan, tool_call

ANSWER = "ReAct interleaves reasoning and acting [arXiv:2210.03629, 3.1 Setup, p.4]."


@pytest.fixture
def providers(monkeypatch):
    fakes = {"openai": ScriptedModel(), "anthropic": ScriptedModel()}
    monkeypatch.setattr(models, "chat_model", lambda provider, fast=False: fakes[provider])
    router.reset_health()
    app.state.checkpointer = InMemorySaver()
    app.state.graph = graph_module.build_graph(fake_tools(), app.state.checkpointer)
    app.state.busy = set()
    app.state.web_problem = None
    yield fakes
    router.reset_health()


@pytest.fixture
async def client():
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        yield c


async def chat(client, query: str, session_id: str = "s1") -> list[tuple[str, dict]]:
    """POST /api/chat and parse the SSE frames into (event, data) pairs."""
    frames = []
    async with client.stream("POST", "/api/chat", json={"query": query, "session_id": session_id}) as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        body = "".join([part async for part in response.aiter_text()])
    for block in body.strip().split("\n\n"):
        lines = [line for line in block.splitlines() if not line.startswith(":")]
        if lines:
            event = lines[0].removeprefix("event: ")
            frames.append((event, json.loads(lines[1].removeprefix("data: "))))
    return frames


def answer_text(frames) -> str:
    retracted = {d["segment"] for e, d in frames if e == "trace" and d.get("type") == "retract"}
    return "".join(d["text"] for e, d in frames if e == "token" and d["segment"] not in retracted)


async def test_streams_answer_tokens_trace_citations_and_done(providers, client):
    providers["anthropic"].script = [plan(("research", "Explain ReAct")),
                                     tool_call("search_papers", {"query": "ReAct"}), AIMessage(ANSWER)]
    frames = await chat(client, "How does ReAct work?")
    events = [e for e, _ in frames]
    assert events[-1] == "done" and events.count("done") == 1
    assert answer_text(frames) == ANSWER  # only the answer: no plan JSON, no tool-call turn
    assert not any('"steps"' in d["text"] for e, d in frames if e == "token")
    trace_types = {d["type"] for e, d in frames if e == "trace"}
    assert {"plan", "agent_route", "llm_route", "rag_retrieval", "final"} <= trace_types
    citations = [d for e, d in frames if e == "citation"]
    assert citations[0]["arxiv_id"] == "2210.03629" and citations[0]["url"].endswith("2210.03629")
    done = frames[-1][1]
    assert done["answer"] == ANSWER and done["providers"] == ["anthropic"]
    assert done["timing"]["ttft_s"] is not None and done["timing"]["total_s"] >= done["timing"]["ttft_s"]


async def test_text_before_a_tool_call_is_retracted(providers, client):
    providers["anthropic"].script = [plan(("research", "Explain ReAct")),
                                     AIMessage("Let me search the papers first.", tool_calls=[
                                         {"name": "search_papers", "args": {"query": "ReAct"}, "id": "c1", "type": "tool_call"}]),
                                     Sleep(0.3), AIMessage(ANSWER)]
    frames = await chat(client, "How does ReAct work?")
    assert any(e == "trace" and d.get("type") == "retract" for e, d in frames)
    assert answer_text(frames) == ANSWER
    # Time to first token counts from the real answer, not from the retracted text 0.3 s earlier.
    assert frames[-1][1]["timing"]["ttft_s"] >= 0.3


async def test_multi_step_streams_only_the_synthesis(providers, client):
    providers["anthropic"].script = [
        plan(("data", "Count RAG papers"), ("research", "Explain them")),
        tool_call("run_sql", {"sql": "SELECT 1"}), AIMessage("There are 18 RAG papers."),
        tool_call("search_papers", {"query": "RAG"}), AIMessage(ANSWER),
        AIMessage("Merged answer: 18 RAG papers; ReAct-style retrieval [arXiv:2210.03629, 3.1 Setup, p.4]."),
    ]
    frames = await chat(client, "How many RAG papers are there and what do they do?")
    assert answer_text(frames).startswith("Merged answer")
    assert "There are 18 RAG papers." not in answer_text(frames)


async def test_worker_failure_sends_error_frame_then_done(providers, client):
    providers["anthropic"].script = [plan(("data", "Count RAG papers")), ValueError("database file missing")]
    frames = await chat(client, "How many RAG papers?")
    errors = [d for e, d in frames if e == "error"]
    assert errors and errors[0]["fatal"] is False and errors[0]["agent"] == "data"
    assert frames[-1][0] == "done" and frames[-1][1]["answer"].startswith("I couldn't answer")


async def test_graph_crash_sends_fatal_error_then_done(providers, client, monkeypatch):
    async def broken_stream(*args, **kwargs):
        raise RuntimeError("checkpointer unavailable")
        yield  # makes this an async generator

    monkeypatch.setattr(app.state.graph, "astream", broken_stream)
    frames = await chat(client, "Hello?")
    assert frames[0] == ("error", {"message": "RuntimeError: checkpointer unavailable", "fatal": True})
    assert frames[-1][0] == "done"


@pytest.mark.parametrize("body", [{"query": "", "session_id": "s1"}, {"query": "hi", "session_id": "bad id!"},
                                  {"query": "x" * 2001, "session_id": "s1"}, {"session_id": "s1"},
                                  {"query": "hi", "session_id": "abc_x"}])  # "_" would break per-session deletes
async def test_invalid_requests_are_rejected(providers, client, body):
    assert (await client.post("/api/chat", json=body)).status_code == 422


async def test_busy_session_is_rejected(providers, client):
    app.state.busy.add("s1")
    response = await client.post("/api/chat", json={"query": "hi", "session_id": "s1"})
    assert response.status_code == 409


async def test_history_and_reset(providers, client):
    providers["anthropic"].script = [plan(("research", "Explain ReAct")),
                                     tool_call("search_papers", {"query": "ReAct"}), AIMessage(ANSWER)]
    await chat(client, "How does ReAct work?", session_id="keep-me")
    history = (await client.get("/api/history", params={"session_id": "keep-me"})).json()["messages"]
    assert history == [{"role": "user", "text": "How does ReAct work?"}, {"role": "assistant", "text": ANSWER}]
    assert (await client.post("/api/reset", json={"session_id": "keep-me"})).json()["ok"]
    assert (await client.get("/api/history", params={"session_id": "keep-me"})).json()["messages"] == []


async def test_chat_page_is_served(providers, client):
    response = await client.get("/")
    assert response.status_code == 200 and "text/html" in response.headers["content-type"]
