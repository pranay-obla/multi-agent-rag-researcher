"""The three specialized worker agents and the wrapper node that runs them safely.

Each worker is a LangChain `create_agent` tool loop with its own system prompt and tools. Middleware
(shared by all three) routes every model call (RouterMiddleware), traces every tool call and turns tool
exceptions into error messages the agent can react to (ToolTraceMiddleware), and caps model/tool calls.
"""

import asyncio
import json
import os
import re
import time
from dataclasses import dataclass, field

from langchain.agents import create_agent
from langchain.agents.middleware import AgentMiddleware, ModelCallLimitMiddleware, ToolCallLimitMiddleware
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.tools import BaseTool

from src.agents import models, prompts
from src.agents.router import RouterMiddleware
from src.agents.tracing import RunLog
from src.tools.sql_tools import paper_titles, schema_description
from src.tools.tavily_mcp import redact

WORKER_TIMEOUT_S = 90
MAX_MODEL_CALLS = 6
MAX_TOOL_CALLS = 6
TOOL_KIND = {"search_papers": "rag_retrieval", "get_paper": "paper_fetch", "run_sql": "sql_query",
             "describe_schema": "sql_schema", "tavily_search": "mcp_tool_call", "tavily_extract": "mcp_tool_call"}
WORKER_TOOLS = {
    "research": ("search_papers", "tavily_search"),
    "data": ("describe_schema", "run_sql"),
    "summary": ("get_paper", "tavily_search", "tavily_extract"),
}
# A citation bracket; models sometimes put several citations in one, separated by ";" (split_citations).
CITATION_GROUP = re.compile(r"\[(?=arXiv:|web:)([^\]]+)\]")
ARXIV_PART = re.compile(r"arXiv:(?P<id>\d{4}\.\d{4,5}),\s*(?P<where>.+)")
WEB_PART = re.compile(r"(?:web:\s*)?(?P<url>https?://\S+)")  # http(s) only: the page turns these into links
PREFETCH_K = 6


def fast_paths_enabled() -> bool:
    """FAST_PATHS=0 turns off pre-fetching and terse middle steps, for before/after latency measurements."""
    return os.environ.get("FAST_PATHS", "1") != "0"
# Tasks whose first step should be a web search, so the corpus is not pre-searched for them.
WEB_TASK = re.compile(r"\b(web|news|coverage|latest|recent(ly)?|current|today|this (year|month|week)|announce\w*|releases?)\b", re.I)
ARXIV_ID = re.compile(r"\b(\d{4}\.\d{4,5})\b")
QUOTED_TITLE = re.compile(r"[\"“]([^\"”]{4,250})[\"”]")  # the supervisor puts paper titles in double quotes
SECTION_REF = re.compile(r"\bsection\s+(\d+(?:\.\d+)*)", re.I)


@dataclass
class WorkerContext:
    agent: str
    log: RunLog


def _summarize_tool_result(name: str, content: str) -> dict:
    """Small, UI-friendly view of a tool result for the trace (never the full text)."""
    try:
        data = json.loads(content)
    except (json.JSONDecodeError, TypeError):
        return {"preview": str(content)[:200]}
    if name == "search_papers" and isinstance(data, list):
        return {"hits": [{"citation": h["citation"], "chunk_id": h.get("chunk_id"), "score": h["score"]} for h in data]}
    if name == "get_paper" and isinstance(data, dict):
        return {k: data.get(k) for k in ("arxiv_id", "title", "section_filter", "truncated", "error")}
    if name == "run_sql" and isinstance(data, dict):
        return {k: data.get(k) for k in ("sql", "row_count", "truncated", "error")}
    if name in ("tavily_search", "tavily_extract") and isinstance(data, dict):
        return {"urls": [r.get("url") for r in data.get("results", [])]}
    return {"preview": str(content)[:200]}


class ToolTraceMiddleware(AgentMiddleware):
    """Records each tool call (which agent, which tool, MCP or local, outcome, time) and converts any
    tool exception into an error ToolMessage so one broken tool can't crash the worker."""

    async def awrap_tool_call(self, request, handler):
        context, call = request.runtime.context, request.tool_call
        start = time.perf_counter()
        event = {"type": TOOL_KIND.get(call["name"], "tool_call"), "agent": context.agent, "tool": call["name"],
                 "args": {k: (v if len(str(v)) < 300 else str(v)[:300] + "...") for k, v in call["args"].items()}}
        if call["name"].startswith("tavily_"):
            event["mcp_server"] = "tavily"
        try:
            result = await handler(request)
        except Exception as error:  # a tool bug or outage becomes something the agent can read
            message = redact(f"{type(error).__name__}: {error}")[:300]
            context.log.emit({**event, "ok": False, "error": message, "latency_s": round(time.perf_counter() - start, 2)})
            return ToolMessage(content=f"Tool error: {message}", tool_call_id=call["id"], name=call["name"], status="error")
        content = result.content if isinstance(result, ToolMessage) else ""
        ok = not (isinstance(result, ToolMessage) and result.status == "error") and not str(content).startswith("Tavily ")
        context.log.emit({**event, "ok": ok, "latency_s": round(time.perf_counter() - start, 2),
                          "result": _summarize_tool_result(call["name"], content)})
        return result


def build_workers(tools: dict[str, BaseTool]) -> dict:
    """Compile the three worker agents. `tools` maps tool name -> tool; the same Tavily tool objects are
    given to Research and Summary (shared MCP tools)."""
    system_prompts = {
        "research": prompts.RESEARCH_AGENT,
        "data": prompts.DATA_AGENT.format(schema=schema_description()),
        "summary": prompts.SUMMARY_AGENT,
    }
    workers = {}
    for name, tool_names in WORKER_TOOLS.items():
        workers[name] = create_agent(
            # Default model only; RouterMiddleware chooses the provider for every call.
            model=models.chat_model("anthropic"),
            tools=[tools[t] for t in tool_names],
            system_prompt=system_prompts[name],
            middleware=[
                RouterMiddleware(),
                ToolTraceMiddleware(),
                # "error", not "end": "end" appends an AI message saying the limit was hit, which would
                # look like an answer; an exception is caught by run_worker and reported as a failure.
                ModelCallLimitMiddleware(run_limit=MAX_MODEL_CALLS, exit_behavior="error"),
                ToolCallLimitMiddleware(run_limit=MAX_TOOL_CALLS, exit_behavior="continue"),
            ],
            context_schema=WorkerContext,
            checkpointer=False,  # tool chatter (whole papers, web pages) stays out of the persisted state
            name=f"{name}_agent",
        )
    return workers


CHUNK_PREVIEW_CHARS = 300


def add_hit_chunks(chunks: dict, hits: list[dict]) -> dict:
    """Index search hits by their citation marker: marker -> the retrieved chunks it labels (several chunks
    can share a section and page), so each citation in an answer can point back to its source chunks."""
    for hit in hits:
        if not hit.get("chunk_id"):
            continue
        entries = chunks.setdefault(hit["citation"], [])
        if all(e["chunk_id"] != hit["chunk_id"] for e in entries):
            entries.append({"chunk_id": hit["chunk_id"], "text": hit["text"][:CHUNK_PREVIEW_CHARS]})
    return chunks


def _sources(messages) -> dict:
    """What the worker actually retrieved: arXiv IDs (with titles), the chunks behind each search citation,
    and URLs, from its tool results."""
    papers, chunks, urls = {}, {}, set()
    for message in messages:
        if not isinstance(message, ToolMessage):
            continue
        try:
            data = json.loads(message.content)
        except (json.JSONDecodeError, TypeError):
            continue
        if message.name == "search_papers" and isinstance(data, list):
            for hit in data:
                papers.setdefault(hit["arxiv_id"], hit["title"])
            add_hit_chunks(chunks, data)
        elif message.name == "get_paper" and isinstance(data, dict) and data.get("arxiv_id"):
            papers.setdefault(data["arxiv_id"], data["title"])
        elif message.name in ("tavily_search", "tavily_extract") and isinstance(data, dict):
            urls.update(r.get("url") for r in data.get("results", []) if r.get("url"))
    return {"papers": papers, "chunks": chunks, "urls": urls}


def normalize_url(url: str) -> str:
    """Compare URLs loosely: models sometimes add 'www.' or drop a trailing slash."""
    url = re.sub(r"^https?://(www\.)?", "", url.strip().lower())
    return url.split("#")[0].rstrip("/.,)")


def split_citations(answer: str) -> list[dict]:
    """Every citation in the answer, in order: {"marker", "url"} or {"marker", "arxiv_id", "where"}.

    One bracket can hold several citations: "[arXiv:A, 2 Method, p.3; arXiv:A, 4 Results, p.6]", the same
    paper with only the section repeated ("[arXiv:A, 2 Method, p.3; 4 Results, p.6]"), or "[web: u1; web: u2]".
    Each becomes its own citation, with the marker a single citation would have, so it can be checked and
    linked to its source chunk on its own. static/app.js splits brackets the same way for the citation chips.
    """
    found = []
    for group in CITATION_GROUP.finditer(answer):
        parts = [part.strip() for part in group.group(1).split(";") if part.strip()]
        single, paper, cites = len(parts) == 1, None, []
        for part in parts:
            if arxiv := ARXIV_PART.fullmatch(part):
                paper, where = arxiv.group("id"), arxiv.group("where").strip()
            elif web := WEB_PART.fullmatch(part):
                url = web.group("url")
                cites.append({"marker": group.group(0) if single else f"[web: {url}]", "url": url})
                continue
            elif paper:
                where = part
            else:  # not a citation after all; the page leaves this bracket as plain text too
                cites = []
                break
            cites.append({"marker": group.group(0) if single else f"[arXiv:{paper}, {where}]", "arxiv_id": paper, "where": where})
        found += cites
    return found


def extract_citations(answer: str, sources: dict) -> list[dict]:
    """Citations the answer actually makes, each marked verified if it points to something retrieved."""
    titles = None
    retrieved_urls = {normalize_url(u) for u in sources["urls"]}
    citations, seen = [], set()
    for found in split_citations(answer):
        marker = found["marker"]
        if marker in seen:
            continue
        seen.add(marker)
        if "url" in found:
            url = found["url"]
            citations.append({"marker": marker, "kind": "web", "url": url, "verified": normalize_url(url) in retrieved_urls})
            continue
        arxiv_id, where = found["arxiv_id"], found["where"]
        pages = re.search(r"pp?\.\s*([\d\-–]+)\s*$", where)
        if arxiv_id in sources["papers"]:
            title = sources["papers"][arxiv_id]
        else:
            titles = titles or {v: k for k, v in paper_titles().items()}
            title = titles.get(arxiv_id)
        citations.append({
            "marker": marker, "kind": "paper", "arxiv_id": arxiv_id, "title": title,
            "section": re.sub(r",?\s*pp?\.\s*[\d\-–]+\s*$", "", where).strip(),
            "pages": pages.group(1) if pages else None,
            "url": f"https://arxiv.org/abs/{arxiv_id}", "verified": arxiv_id in sources["papers"],
            # The search hits this marker was copied from; empty for citations into a fetched whole paper.
            "chunks": sources.get("chunks", {}).get(marker, []),
        })
    return citations


@dataclass
class Prefetch:
    context: str = ""
    papers: dict = field(default_factory=dict)  # arxiv_id -> title, so citations to these count as verified
    chunks: dict = field(default_factory=dict)  # citation marker -> pre-fetched chunks it labels
    tools_used: list = field(default_factory=list)


async def _prefetch_call(tool: BaseTool, args: dict, agent: str, log: RunLog) -> str | None:
    """Run one tool call on the agent's behalf and trace it like any other tool call (marked prefetch)."""
    event = {"type": TOOL_KIND[tool.name], "agent": agent, "tool": tool.name, "args": args, "prefetch": True}
    start = time.perf_counter()
    try:
        content = await tool.ainvoke(args)
    except Exception as error:  # the agent still has the tool and can try again itself
        log.emit({**event, "ok": False, "error": redact(f"{type(error).__name__}: {error}")[:300],
                  "latency_s": round(time.perf_counter() - start, 2)})
        return None
    summary = _summarize_tool_result(tool.name, content)
    ok = not summary.get("error") and summary.get("hits", True) != []
    log.emit({**event, "ok": ok, "latency_s": round(time.perf_counter() - start, 2), "result": summary})
    return content if ok else None


async def prefetch(name: str, task: str, tools: dict, log: RunLog, later_step: bool = False) -> Prefetch:
    """Make the agent's obvious first tool call before its first model call.

    Without this, the first model call only decides which tool to call (~1.1-1.7 s) and the answer starts
    a round later. The agent keeps all its tools and can search or fetch again if this isn't enough.
    Web/recent tasks are skipped: their first call should be a web search, not the corpus.
    Research steps that follow another step are skipped too: their task was written before the earlier step
    found anything, so the search was generic and the agent searched paper by paper anyway (A/B run,
    notes/step9_ttft.md: that step got slower).
    """
    found = Prefetch()
    if not fast_paths_enabled() or WEB_TASK.search(task):
        return found
    if name == "research" and not later_step and "search_papers" in tools:
        content = await _prefetch_call(tools["search_papers"], {"query": task, "k": PREFETCH_K}, name, log)
        if content:
            hits = json.loads(content)
            found.papers = {h["arxiv_id"]: h["title"] for h in hits}
            found.chunks = add_hit_chunks({}, hits)
            found.tools_used = ["search_papers"]
            found.context = ("Passages already retrieved for this task with search_papers (cite them exactly as given):\n\n"
                             + "\n\n".join(f"{h['citation']} ({h['title']})\n{h['text']}" for h in hits))
    elif name == "summary" and "get_paper" in tools:
        paper = ARXIV_ID.search(task) or QUOTED_TITLE.search(task)
        if paper:
            args = {"paper": paper.group(1)}
            if section := SECTION_REF.search(task):
                args["section"] = section.group(1)
            content = await _prefetch_call(tools["get_paper"], args, name, log)
            if content:
                data = json.loads(content)
                found.papers = {data["arxiv_id"]: data["title"]}
                found.tools_used = ["get_paper"]
                cut = (f" (cut at the token limit; full outline: {'; '.join(data['outline'])})"
                       if data.get("truncated") else "")
                found.context = (f"Paper text already fetched with get_paper({json.dumps(args)}): "
                                 f"arXiv:{data['arxiv_id']} - {data['title']}{cut}\n\n{data['text']}")
    return found


def worker_input(state: dict, prefetched: str = "") -> str:
    step = state["plan"][state["step"]]
    text = f"Task: {step['task']}\n\nThe user's original question: {state['question']}"
    earlier = [o for o in state["agent_outputs"] if o["ok"]]
    if earlier:
        text += "\n\nResults from earlier steps (use them; keep their citations):\n" + "\n\n".join(
            f"[{o['agent']}] {o['answer']}" for o in earlier)
    if fast_paths_enabled() and state["step"] < len(state["plan"]) - 1:
        # A middle step's answer is only read by the next step; prose and tables there just add seconds.
        text += ("\n\nThis result goes to the next step, not to the user: reply with only the facts that step "
                 "needs (short bullets with their citations, or the query result), with no introduction, "
                 "headings or tables.")
    if prefetched:
        text += "\n\n" + prefetched
    return text


async def run_worker(name: str, agent, state: dict, tools: dict | None = None) -> dict:
    """Run one plan step. Whatever happens inside the worker, return to the supervisor with a result."""
    log = RunLog(node=name)
    step = state["plan"][state["step"]]
    log.emit({"type": "agent_start", "agent": name, "task": step["task"], "step": state["step"] + 1,
              "of": len(state["plan"]), "tools": list(WORKER_TOOLS[name])})
    start = time.perf_counter()
    output = {"agent": name, "task": step["task"], "answer": "", "citations": [], "tools_used": [], "ok": False}
    errors = []

    async def work():
        pre = await prefetch(name, step["task"], tools or {}, log, later_step=state["step"] > 0)
        result = await agent.ainvoke({"messages": [HumanMessage(worker_input(state, pre.context))]},
                                     context=WorkerContext(name, log))
        return pre, result

    try:
        pre, result = await asyncio.wait_for(work(), timeout=WORKER_TIMEOUT_S)
        messages = result["messages"]
        final = messages[-1]
        output["tools_used"] = [f"{t} (prefetch)" for t in pre.tools_used] + [
            m.name for m in messages if isinstance(m, ToolMessage)]
        answer = models.text_of(final).strip() if isinstance(final, AIMessage) else ""
        if not answer or getattr(final, "tool_calls", None):
            raise RuntimeError(f"no final answer within {MAX_MODEL_CALLS} model calls")
        sources = _sources(messages)
        sources["papers"] = {**pre.papers, **sources["papers"]}
        for marker, entries in pre.chunks.items():  # pre-fetched passages count as retrieved too
            add_hit_chunks(sources["chunks"], [{"citation": marker, **e} for e in entries])
        output.update(answer=answer, ok=True, citations=extract_citations(answer, sources))
    except Exception as error:  # timeouts, both providers down, step limit, bugs: recorded, never raised
        kind = "timeout" if isinstance(error, TimeoutError) else type(error).__name__
        message = redact(str(error) or kind)[:300]
        errors.append({"agent": name, "kind": kind, "message": message})
        log.emit({"type": "error", "where": "worker", "agent": name, "kind": kind, "message": message})
    output["latency_s"] = round(time.perf_counter() - start, 2)
    log.emit({"type": "agent_end", "agent": name, "ok": output["ok"], "latency_s": output["latency_s"],
              "citations": len(output["citations"]), "tools_used": output["tools_used"]})
    return {
        "agent_outputs": state["agent_outputs"] + [output],
        "llm_calls": state["llm_calls"] + log.llm_calls,
        "errors": state["errors"] + errors,
        "trace": state["trace"] + log.events,
        "step": state["step"] + 1,
    }
