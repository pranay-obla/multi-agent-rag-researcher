"""Supervisor graph: plan once, run the planned workers in order, then finalize.

    START -> supervisor -> {research | data | summary} -> supervisor -> ... -> finalize -> END

The supervisor writes `next_agent` and `route_reason` into state and a conditional edge follows
`next_agent`, so every transition is visible in state. Workers always come back to the supervisor,
even when they fail (src/agents/workers.py), and finalize always produces an answer.
"""

import json
import re
from typing import Annotated, Literal, TypedDict

from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, SystemMessage
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages

from src.agents import models, prompts
from src.agents.router import call_with_fallback, count_tokens
from src.agents.tracing import RunLog
from src.agents.workers import build_workers, run_worker

AGENTS = ("research", "data", "summary")
MAX_STEPS = 3
HISTORY_TURNS = 3  # earlier question/answer pairs the supervisor sees, for follow-up questions


class ChatState(TypedDict):
    messages: Annotated[list[AnyMessage], add_messages]  # questions + final answers, kept across turns
    # Everything below is per turn; new_turn() resets it.
    question: str
    plan: list[dict] | None
    plan_reason: str
    step: int
    next_agent: Literal["research", "data", "summary", "finalize"]
    route_reason: str
    agent_outputs: list[dict]
    citations: list[dict]
    llm_calls: list[dict]
    errors: list[dict]
    trace: list[dict]
    answer: str


def new_turn(question: str) -> dict:
    """Graph input for one user turn."""
    return {"messages": [HumanMessage(question)], "question": question, "plan": None, "plan_reason": "",
            "step": 0, "next_agent": "finalize", "route_reason": "", "agent_outputs": [], "citations": [],
            "llm_calls": [], "errors": [], "trace": [], "answer": ""}


def _history(messages: list[AnyMessage]) -> str:
    earlier = messages[:-1][-2 * HISTORY_TURNS:]
    lines = []
    for message in earlier:
        who = "User" if isinstance(message, HumanMessage) else "Assistant"
        lines.append(f"{who}: {models.text_of(message)[:600]}")
    return "\n".join(lines)


def parse_plan(text: str) -> tuple[list[dict], str]:
    match = re.search(r"\{.*\}", text, re.S)
    data = json.loads(match.group(0))
    steps = [{"agent": s["agent"], "task": s["task"].strip()} for s in data["steps"]
             if s.get("agent") in AGENTS and s.get("task", "").strip()][:MAX_STEPS]
    if not steps:
        raise ValueError("plan has no valid steps")
    return steps, data.get("reason", "").strip()


def keyword_plan(question: str) -> tuple[list[dict], str]:
    """Used only when both providers fail the planning call, so the turn can still be attempted."""
    q = question.lower()
    if re.search(r"\b(summari[sz]e|summary|tl;?dr|overview of)\b", q):
        agent = "summary"
    elif re.search(r"\b(how many|count|list|which papers|who (wrote|authored)|authors?|published in|per year|average)\b", q):
        agent = "data"
    else:
        agent = "research"
    return [{"agent": agent, "task": question}], f"keyword fallback (planning call failed): matched '{agent}'"


async def supervisor(state: ChatState) -> dict:
    log = RunLog(node="supervisor")
    update: dict = {}
    if state["plan"] is None:  # first visit this turn: make the plan
        history = _history(state["messages"])
        user = (f"Conversation so far:\n{history}\n\n" if history else "") + f"Question: {state['question']}"
        system = prompts.SUPERVISOR_PLAN
        try:
            reply = await call_with_fallback(
                "supervisor", count_tokens([HumanMessage(user)], system),
                lambda model, route: model.ainvoke([SystemMessage(system), HumanMessage(user)]), log)
            plan, reason = parse_plan(models.text_of(reply))
        except Exception as error:
            plan, reason = keyword_plan(state["question"])
            log.emit({"type": "error", "where": "supervisor", "kind": type(error).__name__, "message": str(error)[:200]})
        update.update(plan=plan, plan_reason=reason, step=0)
        log.emit({"type": "plan", "steps": plan, "reason": reason})
        step, steps = 0, plan
    else:
        step, steps = state["step"], state["plan"]

    if step < len(steps):
        next_agent = steps[step]["agent"]
        route_reason = (update.get("plan_reason") or state["plan_reason"]) if step == 0 else \
            f"plan step {step + 1} of {len(steps)} (step {step} {'succeeded' if state['agent_outputs'][-1]['ok'] else 'failed'})"
    else:
        next_agent, route_reason = "finalize", f"all {len(steps)} plan step(s) done"
    log.emit({"type": "agent_route", "next_agent": next_agent, "reason": route_reason, "step": step + 1, "of": len(steps)})
    return {**update, "next_agent": next_agent, "route_reason": route_reason,
            "llm_calls": state["llm_calls"] + log.llm_calls, "trace": state["trace"] + log.events}


def _failure_note(errors: list[dict]) -> str:
    return "Not everything could be completed: " + "; ".join(f"the {e['agent']} step failed ({e['kind']}: {e['message'][:120]})" for e in errors)


async def finalize(state: ChatState) -> dict:
    log = RunLog(node="finalize")
    outputs = state["agent_outputs"]
    succeeded = [o for o in outputs if o["ok"]]
    worker_errors = [e for e in state["errors"] if e.get("agent") in AGENTS]
    citations = [c for o in succeeded for c in o["citations"]]

    if len(succeeded) == 1 and len(outputs) == 1:
        answer, mode = succeeded[0]["answer"], "single-agent answer passed through"
    elif len(succeeded) >= 2 or (succeeded and len(outputs) > 1):
        results = "\n\n".join(f"[{o['agent']} - task: {o['task']}]\n{o['answer']}" for o in succeeded)
        if worker_errors:
            results += "\n\n[failed steps]\n" + _failure_note(worker_errors)
        user = f"Question: {state['question']}\n\nSpecialist results:\n{results}"
        try:
            reply = await call_with_fallback(
                "synthesis", count_tokens([HumanMessage(user)], prompts.SYNTHESIS),
                lambda model, route: model.ainvoke([SystemMessage(prompts.SYNTHESIS), HumanMessage(user)]), log)
            answer, mode = models.text_of(reply).strip(), f"synthesis of {len(succeeded)} agent results"
        except Exception as error:
            answer = "\n\n".join(o["answer"] for o in succeeded)
            mode = "agent results joined (synthesis call failed)"
            log.emit({"type": "error", "where": "finalize", "kind": type(error).__name__, "message": str(error)[:200]})
    else:
        answer = "I couldn't answer this question. " + (_failure_note(worker_errors) if worker_errors else "No agent produced an answer.")
        mode = "all steps failed"

    if worker_errors and succeeded and len(outputs) == 1:
        answer += "\n\n" + _failure_note(worker_errors)
    unique = list({c["marker"]: c for c in citations}.values())
    log.emit({"type": "final", "mode": mode, "citations": len(unique), "failed_steps": len(worker_errors)})
    return {"answer": answer, "citations": unique, "messages": [AIMessage(answer)],
            "llm_calls": state["llm_calls"] + log.llm_calls, "trace": state["trace"] + log.events}


def build_graph(tools: dict, checkpointer=None):
    workers = build_workers(tools)
    builder = StateGraph(ChatState)
    builder.add_node("supervisor", supervisor)
    for name in AGENTS:
        async def node(state: ChatState, _name=name) -> dict:
            return await run_worker(_name, workers[_name], state, tools)
        builder.add_node(name, node)
        builder.add_edge(name, "supervisor")
    builder.add_node("finalize", finalize)
    builder.add_edge(START, "supervisor")
    builder.add_conditional_edges("supervisor", lambda state: state["next_agent"],
                                  {**{a: a for a in AGENTS}, "finalize": "finalize"})
    builder.add_edge("finalize", END)
    return builder.compile(checkpointer=checkpointer)


async def load_tools() -> tuple[dict, str | None]:
    """Production tool set: corpus + SQL tools, plus Tavily tools loaded once over MCP and shared.

    Returns (tools, web_problem). If Tavily can't be reached, web tools are replaced by stand-ins that
    return a clear error, so the app still starts and answers from the corpus.
    """
    from src.tools.corpus_tools import get_paper, retriever, search_papers
    from src.tools.sql_tools import describe_schema, run_sql
    from src.tools.tavily_mcp import load_tavily_tools, unavailable_tools

    retriever()  # open the Chroma index before the first question (cold-start latency, thread safety)
    try:
        web_tools, web_problem = await load_tavily_tools(), None
    except (RuntimeError, KeyError) as error:  # KeyError: TAVILY_API_KEY not set
        web_problem = str(error)
        web_tools = unavailable_tools(web_problem)
    return {"search_papers": search_papers, "get_paper": get_paper, "describe_schema": describe_schema,
            "run_sql": run_sql, **web_tools}, web_problem
