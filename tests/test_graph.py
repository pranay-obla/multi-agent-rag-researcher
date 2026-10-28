"""Graph behaviour with scripted models: routing, provider fallback, and every failure type the design
promises to survive (notes/step7_graph_design.md). No network calls."""

import pytest
from langchain_core.messages import AIMessage, ToolMessage
from langgraph.checkpoint.memory import InMemorySaver

from src.agents import graph as graph_module
from src.agents import models, router, workers
from tests.fakes import HIT, ScriptedModel, Sleep, fake_tools, plan, provider_down, tool_call

ANSWER = "ReAct interleaves reasoning and acting [arXiv:2210.03629, 3.1 Setup, p.4]."


@pytest.fixture
def providers(monkeypatch):
    """One scripted model per provider; every call is routed to one of them."""
    fakes = {"openai": ScriptedModel(), "anthropic": ScriptedModel()}
    monkeypatch.setattr(models, "chat_model", lambda provider, fast=False: fakes[provider])
    router.reset_health()
    yield fakes
    router.reset_health()


async def run(question: str, tools=None, thread: str = "t1", checkpointer=None):
    graph = graph_module.build_graph(tools or fake_tools(), checkpointer or InMemorySaver())
    config = {"configurable": {"thread_id": thread}}
    await graph.ainvoke(graph_module.new_turn(question), config)
    return (await graph.aget_state(config)).values


def rules(state) -> list[tuple[str, str, bool]]:
    return [(c["rule"], c["provider"], c["ok"]) for c in state["llm_calls"]]


async def test_single_agent_turn_routes_and_cites(providers):
    providers["anthropic"].script = [plan(("research", "Explain ReAct")),
                                     tool_call("search_papers", {"query": "ReAct"}), AIMessage(ANSWER)]
    state = await run("How does ReAct work?")
    assert state["answer"] == ANSWER
    assert rules(state) == [("supervisor-latency", "anthropic", True), ("research-detail", "anthropic", True),
                            ("research-detail", "anthropic", True)]
    assert state["citations"][0]["arxiv_id"] == "2210.03629" and state["citations"][0]["verified"]
    # The citation points back to the chunk the search returned under that marker.
    assert [c["chunk_id"] for c in state["citations"][0]["chunks"]] == ["2210.03629#015"]
    assert any(e["type"] == "rag_retrieval" and e["ok"] for e in state["trace"])
    assert [e["next_agent"] for e in state["trace"] if e["type"] == "agent_route"] == ["research", "finalize"]


def test_combined_citation_brackets_are_split_and_linked():
    second = {**HIT, "citation": "[arXiv:2210.03629, 4 Results, p.6]", "chunk_id": "2210.03629#030", "section": "4 Results"}
    sources = {"papers": {"2210.03629": HIT["title"]}, "chunks": workers.add_hit_chunks({}, [HIT, second]),
               "urls": {"https://news.example/a", "https://news.example/b"}}
    answer = ("ReAct works [arXiv:2210.03629, 3.1 Setup, p.4; 4 Results, p.6] and is popular "
              "[web: https://news.example/a; web: https://news.example/b]. Not a citation: [web: see above].")
    citations = workers.extract_citations(answer, sources)
    assert [c["marker"] for c in citations] == [
        "[arXiv:2210.03629, 3.1 Setup, p.4]", "[arXiv:2210.03629, 4 Results, p.6]",
        "[web: https://news.example/a]", "[web: https://news.example/b]"]
    # Each part links to its own source chunk, as if it had been cited on its own.
    assert [c["chunks"][0]["chunk_id"] for c in citations[:2]] == ["2210.03629#015", "2210.03629#030"]
    assert (citations[1]["section"], citations[1]["pages"]) == ("4 Results", "6")
    assert all(c["verified"] for c in citations)


async def test_summary_routes_to_openai(providers):
    providers["anthropic"].script = [plan(("summary", "Summarize ReAct"))]
    providers["openai"].script = [tool_call("get_paper", {"paper": "ReAct"}),
                                  AIMessage("**Problem** ... [arXiv:2210.03629, 1 Introduction, p.1]")]
    state = await run("Summarize ReAct")
    assert [r for r, _, _ in rules(state)] == ["supervisor-latency", "summary-headings", "summary-headings"]
    assert {p for _, p, _ in rules(state)} == {"anthropic", "openai"}  # both providers exercised


async def test_provider_error_falls_back_to_other_provider(providers):
    providers["anthropic"].script = [provider_down()]
    providers["openai"].script = [plan(("research", "Explain ReAct")),
                                  tool_call("search_papers", {"query": "ReAct"}), AIMessage(ANSWER)]
    state = await run("How does ReAct work?")
    assert state["answer"] == ANSWER
    calls = state["llm_calls"]
    assert (calls[0]["provider"], calls[0]["ok"]) == ("anthropic", False)
    assert (calls[1]["provider"], calls[1]["rule"], calls[1]["fallback"]) == ("openai", "fallback-error", True)
    # Anthropic is now marked unhealthy, so the research calls go straight to OpenAI.
    assert {c["rule"] for c in calls[2:]} == {"fallback-unhealthy"}


async def test_tool_exception_reaches_the_agent_as_text(providers):
    def broken_search(query: str, k: int = 5, arxiv_id: str | None = None) -> str:
        raise RuntimeError("vector index unavailable")

    providers["anthropic"].script = [plan(("research", "Explain ReAct")),
                                     tool_call("search_papers", {"query": "ReAct"}),
                                     AIMessage("The paper search is unavailable right now, so I can't cite the corpus.")]
    state = await run("How does ReAct work?", tools=fake_tools(search_papers=broken_search))
    tool_event = next(e for e in state["trace"] if e["type"] == "rag_retrieval")
    assert tool_event["ok"] is False and "vector index unavailable" in tool_event["error"]
    seen_by_model = providers["anthropic"].prompts[-1]
    assert any(isinstance(m, ToolMessage) and m.content.startswith("Tool error") for m in seen_by_model)
    assert state["agent_outputs"][0]["ok"] and "unavailable" in state["answer"]


async def test_worker_crash_is_recorded_and_graph_finishes(providers):
    providers["anthropic"].script = [plan(("data", "Count RAG papers")), ValueError("unexpected bug in worker")]
    state = await run("How many RAG papers are there?")
    assert state["errors"] == [{"agent": "data", "kind": "ValueError", "message": "unexpected bug in worker"}]
    assert state["answer"].startswith("I couldn't answer this question")
    assert state["trace"][-1]["type"] == "final"


async def test_worker_timeout(providers, monkeypatch):
    monkeypatch.setattr(workers, "WORKER_TIMEOUT_S", 0.2)
    providers["anthropic"].script = [plan(("research", "Explain ReAct")), Sleep(2), AIMessage(ANSWER)]
    state = await run("How does ReAct work?")
    assert state["errors"][0]["kind"] == "timeout"
    assert "failed" in state["answer"]


async def test_step_limit_is_a_failure_not_an_answer(providers):
    loop = [tool_call("search_papers", {"query": f"q{i}"}, call_id=f"c{i}") for i in range(workers.MAX_MODEL_CALLS + 2)]
    providers["anthropic"].script = [plan(("research", "Explain ReAct")), *loop]
    state = await run("How does ReAct work?")
    assert state["errors"][0]["agent"] == "research"
    assert "limit" in state["errors"][0]["message"].lower()
    assert not state["agent_outputs"][0]["ok"]


async def test_both_providers_fail_planning_uses_keyword_plan(providers):
    providers["anthropic"].script = [provider_down(), tool_call("get_paper", {"paper": "ReAct"}),
                                     AIMessage("**Problem** ReAct ... [arXiv:2210.03629, 1 Introduction, p.1]")]
    providers["openai"].script = [provider_down()]
    state = await run("Summarize the ReAct paper")
    assert state["plan"] == [{"agent": "summary", "task": "Summarize the ReAct paper"}]
    assert state["plan_reason"].startswith("keyword fallback")
    assert state["agent_outputs"][0]["ok"]


async def test_two_step_plan_is_synthesized(providers):
    providers["anthropic"].script = [
        plan(("data", "List 2024 RAG papers"), ("research", "Explain what they propose")),
        tool_call("run_sql", {"sql": "SELECT title FROM papers"}), AIMessage("There are 3 RAG papers from 2024."),
        tool_call("search_papers", {"query": "RAG 2024"}), AIMessage(ANSWER),
        AIMessage("Three 2024 RAG papers; e.g. ReAct-style retrieval [arXiv:2210.03629, 3.1 Setup, p.4]."),
    ]
    state = await run("Which 2024 RAG papers are there and what do they propose?")
    assert [o["agent"] for o in state["agent_outputs"]] == ["data", "research"]
    assert rules(state)[-1][0] == "synthesis-detail"
    research_prompt = providers["anthropic"].prompts[3][-1].content
    assert "There are 3 RAG papers from 2024." in research_prompt  # step 2 sees step 1's result
    assert state["answer"].startswith("Three 2024 RAG papers")


async def test_one_failed_step_gives_partial_answer(providers):
    providers["anthropic"].script = [
        plan(("data", "List 2024 RAG papers"), ("research", "Explain what they propose")),
        ValueError("database file missing"),
        tool_call("search_papers", {"query": "RAG"}), AIMessage(ANSWER),
        AIMessage("Partial answer: ReAct ... [arXiv:2210.03629, 3.1 Setup, p.4]. The paper list is missing."),
    ]
    state = await run("Which 2024 RAG papers are there and what do they propose?")
    assert [o["ok"] for o in state["agent_outputs"]] == [False, True]
    synthesis_prompt = providers["anthropic"].prompts[-1][-1].content
    assert "data step failed" in synthesis_prompt
    assert "Partial answer" in state["answer"]


async def test_research_prefetch_lets_the_agent_answer_in_one_call(providers):
    providers["anthropic"].script = [plan(("research", "Explain how ReAct interleaves reasoning and acting")),
                                     AIMessage(ANSWER)]
    state = await run("How does ReAct work?")
    assert state["answer"] == ANSWER
    assert [r for r, _, _ in rules(state)] == ["supervisor-latency", "research-detail"]  # no tool-choosing call
    first_prompt = providers["anthropic"].prompts[1][-1].content
    assert "Passages already retrieved" in first_prompt and "[arXiv:2210.03629, 3.1 Setup, p.4]" in first_prompt
    prefetch = next(e for e in state["trace"] if e["type"] == "rag_retrieval")
    assert prefetch["prefetch"] and prefetch["ok"]
    assert state["citations"][0]["verified"]  # a pre-fetched passage counts as retrieved
    assert state["citations"][0]["chunks"][0]["chunk_id"] == "2210.03629#015"  # ...and is linked as its source
    assert state["agent_outputs"][0]["tools_used"] == ["search_papers (prefetch)"]


async def test_web_tasks_are_not_prefetched(providers):
    providers["anthropic"].script = [plan(("research", "Use live web search for the latest MCP release")),
                                     tool_call("tavily_search", {"query": "MCP release"}),
                                     AIMessage("The latest release ... [web: https://news.example/a2a]")]
    state = await run("What changed in the latest MCP release?")
    assert not any(e.get("prefetch") for e in state["trace"])
    assert "Passages already retrieved" not in providers["anthropic"].prompts[1][-1].content
    assert state["citations"][0]["verified"]


async def test_summary_prefetches_the_quoted_paper(providers):
    providers["anthropic"].script = [plan(("summary", 'Summarize "ReAct: Synergizing Reasoning and Acting in Language Models"'))]
    providers["openai"].script = [AIMessage("**Problem** ... [arXiv:2210.03629, 1 Introduction, p.1]")]
    state = await run("Summarize ReAct")
    assert [r for r, _, _ in rules(state)] == ["supervisor-latency", "summary-headings"]  # one summary call
    assert "Paper text already fetched with get_paper" in providers["openai"].prompts[0][-1].content
    fetch = next(e for e in state["trace"] if e["type"] == "paper_fetch")
    assert fetch["prefetch"] and fetch["args"] == {"paper": "ReAct: Synergizing Reasoning and Acting in Language Models"}
    assert state["citations"][0]["verified"]
    assert state["citations"][0]["chunks"] == []  # cites a section of a fetched paper, not a search hit


async def test_summary_of_web_coverage_is_not_prefetched(providers):
    providers["anthropic"].script = [plan(("summary", 'Summarize recent news coverage of "A2A"'))]
    providers["openai"].script = [tool_call("tavily_search", {"query": "A2A news"}),
                                  AIMessage("Coverage ... [web: https://news.example/a2a]")]
    state = await run("Summarize recent news about A2A")
    assert not any(e.get("prefetch") for e in state["trace"])


async def test_failed_prefetch_leaves_the_agent_its_tools(providers):
    calls = {"n": 0}

    def flaky_search(query: str, k: int = 5, arxiv_id: str | None = None) -> str:
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("embedding service timeout")
        return '[{"citation": "[arXiv:2210.03629, 3.1 Setup, p.4]", "arxiv_id": "2210.03629", "title": "ReAct", ' \
               '"section": "3.1 Setup", "pages": [4, 4], "score": 0.7, "text": "..."}]'

    providers["anthropic"].script = [plan(("research", "Explain ReAct")),
                                     tool_call("search_papers", {"query": "ReAct"}), AIMessage(ANSWER)]
    state = await run("How does ReAct work?", tools=fake_tools(search_papers=flaky_search))
    prefetch = next(e for e in state["trace"] if e.get("prefetch"))
    assert prefetch["ok"] is False and "embedding service timeout" in prefetch["error"]
    assert state["answer"] == ANSWER and not state["errors"]


async def test_only_middle_steps_are_told_to_be_terse(providers):
    providers["anthropic"].script = [
        plan(("data", "List 2024 RAG papers"), ("research", "Explain what they propose")),
        tool_call("run_sql", {"sql": "SELECT title FROM papers"}), AIMessage("- 3 RAG papers from 2024"),
        AIMessage(ANSWER), AIMessage("Merged ... [arXiv:2210.03629, 3.1 Setup, p.4]"),
    ]
    await run("Which 2024 RAG papers are there and what do they propose?")
    data_prompt = providers["anthropic"].prompts[1][-1].content
    research_prompt = providers["anthropic"].prompts[3][-1].content
    assert "goes to the next step, not to the user" in data_prompt
    assert "goes to the next step" not in research_prompt


async def test_research_after_another_step_is_not_prefetched(providers):
    providers["anthropic"].script = [
        plan(("data", "List 2024 RAG papers"), ("research", "Explain what they propose")),
        tool_call("run_sql", {"sql": "SELECT title FROM papers"}), AIMessage("- 3 RAG papers from 2024"),
        tool_call("search_papers", {"query": "CRAG"}), AIMessage(ANSWER),
        AIMessage("Merged ... [arXiv:2210.03629, 3.1 Setup, p.4]"),
    ]
    state = await run("Which 2024 RAG papers are there and what do they propose?")
    assert not any(e.get("prefetch") for e in state["trace"])
    assert "Passages already retrieved" not in providers["anthropic"].prompts[3][-1].content


async def test_fast_paths_can_be_switched_off(providers, monkeypatch):
    monkeypatch.setenv("FAST_PATHS", "0")
    providers["anthropic"].script = [plan(("research", "Explain ReAct")),
                                     tool_call("search_papers", {"query": "ReAct"}), AIMessage(ANSWER)]
    state = await run("How does ReAct work?")
    assert not any(e.get("prefetch") for e in state["trace"])
    assert state["answer"] == ANSWER


async def test_conversation_is_remembered_across_turns(providers):
    saver = InMemorySaver()
    providers["anthropic"].script = [plan(("research", "Explain ReAct")),
                                     tool_call("search_papers", {"query": "ReAct"}), AIMessage(ANSWER)]
    await run("How does ReAct work?", checkpointer=saver, thread="chat-7")
    providers["anthropic"].script = [plan(("summary", "Summarize ReAct (the paper discussed above)"))]
    providers["openai"].script = [tool_call("get_paper", {"paper": "ReAct"}), AIMessage("**Problem** ...")]
    state = await run("Summarize that paper", checkpointer=saver, thread="chat-7")
    supervisor_prompt = providers["anthropic"].prompts[-1][-1].content
    assert "How does ReAct work?" in supervisor_prompt and ANSWER[:30] in supervisor_prompt
    assert len(state["messages"]) == 4  # two questions + two answers; no tool chatter persisted
    assert len(state["agent_outputs"]) == 1  # per-turn fields were reset
