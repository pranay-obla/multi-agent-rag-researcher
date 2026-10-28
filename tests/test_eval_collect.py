"""The evaluation harness must see every passage the agents retrieved, or the RAGAS context metrics
would be computed on the wrong evidence. No network calls."""

import json
from uuid import uuid4

import pytest
from langchain_core.messages import AIMessage
from langchain_core.tools import StructuredTool
from langgraph.checkpoint.memory import InMemorySaver

from eval import collect
from src.agents import graph as graph_module
from src.agents import models, router
from src.api.streaming import chat_events
from src.tools import tavily_mcp
from tests.fakes import HIT, ScriptedModel, fake_tools, plan, tool_call

ANSWER = "ReAct interleaves reasoning and acting [arXiv:2210.03629, 3.1 Setup, p.4]."


@pytest.fixture
def providers(monkeypatch):
    fakes = {"openai": ScriptedModel(), "anthropic": ScriptedModel()}
    monkeypatch.setattr(models, "chat_model", lambda provider, fast=False: fakes[provider])
    router.reset_health()
    yield fakes
    router.reset_health()


async def test_recorder_sees_prefetched_and_agent_tool_calls(providers):
    providers["anthropic"].script = [plan(("research", "Explain ReAct")),
                                     tool_call("search_papers", {"query": "ReAct agent"}), AIMessage(ANSWER)]
    graph = graph_module.build_graph(fake_tools(), InMemorySaver())
    recorder = collect.ToolRecorder()
    frames = [f async for f in chat_events(graph, "How does ReAct work?", "eval-t1", callbacks=[recorder])]
    assert frames[-1].startswith("event: done")
    # The pre-fetch (called by run_worker, not by the agent) and the agent's own search are both seen.
    assert [name for name, _ in recorder.results] == ["search_papers", "search_papers"]
    assert collect.contexts_for(recorder.results) == [f"{HIT['citation']} {HIT['title']}\n{HIT['text']}"]  # repeat dropped


async def test_nested_tool_call_is_recorded_once_as_the_outer_call():
    async def raw_mcp_search(**kwargs):  # what the Tavily MCP server returns: content blocks, uncapped
        return [{"type": "text", "text": json.dumps({"query": "q", "results": [
            {"url": "https://a.example", "title": "A", "content": "x" * 5000}]})}]

    raw = StructuredTool.from_function(coroutine=raw_mcp_search, name="tavily_search", description="fake",
                                       args_schema={"type": "object", "properties": {
                                           "query": {"type": "string"}, "max_results": {"type": "integer"},
                                           "search_depth": {"type": "string"}}})
    recorder = collect.ToolRecorder()
    await tavily_mcp._guarded(raw).ainvoke({"query": "q"}, config={"callbacks": [recorder]})
    assert len(recorder.results) == 1
    (context,) = collect.contexts_for(recorder.results)
    assert context.startswith("[web: https://a.example] A\n")
    assert len(context.split("\n", 1)[1]) == tavily_mcp.MAX_SNIPPET_CHARS  # what the agent saw, capped


async def test_recorder_ignores_nested_runs_by_parent_id():
    recorder = collect.ToolRecorder()
    outer, inner = uuid4(), uuid4()
    await recorder.on_tool_start({"name": "tavily_search"}, "q", run_id=outer)
    await recorder.on_tool_start({"name": "tavily_search"}, "q", run_id=inner, parent_run_id=outer)
    await recorder.on_tool_end([{"type": "text", "text": "raw"}], run_id=inner)
    await recorder.on_tool_end('{"results": []}', run_id=outer)
    assert recorder.results == [("tavily_search", '{"results": []}')]


def test_contexts_from_each_tool():
    paper = json.dumps({"arxiv_id": "2210.03629", "title": "ReAct", "text": "## 1 Introduction (p.1)\nReAct ..."})
    sql = json.dumps({"sql": "SELECT COUNT(*) FROM papers", "columns": ["n"], "rows": [[94]], "row_count": 1})
    assert collect.contexts_from("get_paper", paper) == ["[arXiv:2210.03629] ReAct\n## 1 Introduction (p.1)\nReAct ..."]
    assert collect.contexts_from("run_sql", sql) == ['[sql] SELECT COUNT(*) FROM papers\ncolumns: ["n"]\nrows: [[94]]']
    assert collect.contexts_from("run_sql", json.dumps({"error": "no such column", "sql": "x"})) == []
    assert collect.contexts_from("search_papers", "Tool error: index unavailable") == []
    assert collect.contexts_from("describe_schema", "CREATE TABLE papers (...)") == []


def test_gold_chunk_found_even_when_its_start_was_trimmed():
    chunk = "overlap from the previous chunk. " * 3 + "The retrieval evaluator is a fine-tuned T5-large. " * 6
    trimmed = chunk[90:]  # get_paper drops the overlap at the start of a chunk
    assert collect.gold_found({"c1": chunk, "c2": "something else entirely " * 20}, ["## 4.2\n" + trimmed]) == \
        {"c1": True, "c2": False}


def test_fast_paths_off_run_gets_its_own_file(monkeypatch):
    monkeypatch.delenv("FAST_PATHS", raising=False)
    assert collect.run_mode("routed") == "routed"
    monkeypatch.setenv("FAST_PATHS", "0")
    assert collect.run_mode("routed") == "routed-fastoff"  # never overwrites the fast-paths-on run


def test_forced_provider_keeps_the_fast_setting(monkeypatch):
    monkeypatch.setattr(router, "rule_for", router.rule_for)  # restored after the test
    router.reset_health()
    collect.force_provider("openai")
    route = router.choose("supervisor", 100)
    assert (route.provider, route.fast, route.rule) == ("openai", True, "forced-openai")
    assert router.choose("research", 20_000).provider == "openai"
