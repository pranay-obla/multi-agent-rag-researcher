"""FastAPI app: chat API (SSE), session reset/history, health, and the static chat page."""

import logging
import os
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from langchain_core.messages import HumanMessage
from langgraph.checkpoint.memory import InMemorySaver
from pydantic import BaseModel, Field

from src.agents import models
from src.agents.graph import build_graph, load_tools
from src.agents.workers import fast_paths_enabled
from src.api.streaming import chat_events
from src.tools.tavily_mcp import redact

logger = logging.getLogger(__name__)
STATIC_DIR = Path(__file__).resolve().parents[2] / "static"
# No underscores: the Firestore checkpointer stores a session under the document "<session>_" and deletes by
# that prefix, so allowing "_" would let resetting session "abc" also delete session "abc_x".
SESSION_ID = r"^[A-Za-z0-9-]{1,64}$"


def make_checkpointer():
    """Conversation state store.

    memory    - in-process, for local development and tests (lost on restart)
    firestore - LangGraph checkpoints in Firestore, so conversations survive Cloud Run instance restarts and
                scaling (community package langgraph-checkpoint-firestore; review in notes/step10_deploy.md)
    """
    backend = os.environ.get("STATE_BACKEND", "memory")
    if backend == "memory":
        return InMemorySaver()
    if backend == "firestore":
        from langgraph_checkpoint_firestore import FirestoreSaver

        return FirestoreSaver(project_id=os.environ["FIRESTORE_PROJECT_ID"],
                              checkpoints_collection=os.environ.get("FIRESTORE_COLLECTION", "checkpoints"))
    raise RuntimeError(f"Unknown STATE_BACKEND={backend!r}; use 'memory' or 'firestore'")


class RedactSecrets(logging.Filter):
    """The Tavily key travels in the MCP URL, and libraries log URLs (httpx logs every request at INFO),
    so every log record, including exception tracebacks, is scrubbed before it is written."""

    def filter(self, record: logging.LogRecord) -> bool:
        # Redact the message and each argument in place: formatters such as uvicorn's access log
        # unpack record.args positionally, so its shape must not change.
        if isinstance(record.msg, str):
            record.msg = redact(record.msg)
        if isinstance(record.args, tuple):
            record.args = tuple(redact(a) if isinstance(a, str) else a for a in record.args)
        elif isinstance(record.args, dict):
            record.args = {k: redact(v) if isinstance(v, str) else v for k, v in record.args.items()}
        if record.exc_info:
            record.exc_text = redact(logging.Formatter().formatException(record.exc_info))
            record.exc_info = None
        return True


def configure_logging() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    # Per-request lines would print the key-bearing MCP URL (httpx); the Anthropic SDK logs via httpx2.
    for noisy in ("httpx", "httpx2"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    for name in ("", "uvicorn", "uvicorn.error", "uvicorn.access"):
        for handler in logging.getLogger(name).handlers:
            handler.addFilter(RedactSecrets())


@asynccontextmanager
async def lifespan(app: FastAPI):
    configure_logging()
    tools, web_problem = await load_tools()
    if web_problem:
        logger.warning("Live web search disabled: %s", web_problem)
    app.state.checkpointer = make_checkpointer()
    app.state.graph = build_graph(tools, app.state.checkpointer)
    app.state.web_problem = web_problem
    app.state.busy = set()  # session IDs with a turn in progress
    app.state.started_at = time.strftime("%Y-%m-%dT%H:%M:%S")
    logger.info("Ready (pid %d): web search %s, fast paths %s", os.getpid(),
                "unavailable" if web_problem else "available", "on" if fast_paths_enabled() else "off")
    yield


app = FastAPI(title="Agent Papers Assistant", lifespan=lifespan)


class ChatRequest(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    session_id: str = Field(pattern=SESSION_ID)


class ResetRequest(BaseModel):
    session_id: str = Field(pattern=SESSION_ID)


@app.post("/api/chat")
async def chat(request: ChatRequest):
    query = request.query.strip()
    if not query:
        raise HTTPException(422, "query is empty")
    busy: set = app.state.busy
    if request.session_id in busy:  # the page disables submit while streaming; this guards other clients
        raise HTTPException(409, "This session is already answering a question.")
    busy.add(request.session_id)

    async def stream():
        try:
            async for frame in chat_events(app.state.graph, query, request.session_id):
                yield frame
        finally:
            busy.discard(request.session_id)

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.post("/api/reset")
async def reset(request: ResetRequest):
    await app.state.checkpointer.adelete_thread(request.session_id)
    return {"ok": True, "session_id": request.session_id}


@app.get("/api/history")
async def history(session_id: str = Query(pattern=SESSION_ID)):
    """Earlier turns of a session, so a reloaded page (or a new Cloud Run instance) can show them."""
    state = await app.state.graph.aget_state({"configurable": {"thread_id": session_id}})
    messages = (state.values or {}).get("messages", [])
    return {"session_id": session_id,
            "messages": [{"role": "user" if isinstance(m, HumanMessage) else "assistant", "text": models.text_of(m)}
                         for m in messages]}


@app.get("/api/health")
async def health():
    from src.tools.corpus_tools import retriever

    return {"status": "ok", "papers_index_chunks": retriever().collection.count(),
            "web_search": "unavailable" if app.state.web_problem else "available",
            "models": {p: models.model_id(p) for p in models.PROVIDERS},
            "state_backend": os.environ.get("STATE_BACKEND", "memory"),
            # Which server answered: lets measurements confirm they hit the intended configuration.
            "fast_paths": fast_paths_enabled(), "started_at": app.state.started_at, "pid": os.getpid()}


@app.get("/favicon.ico", include_in_schema=False)
async def favicon():
    return Response(status_code=204)  # the page sets an inline SVG icon; browsers still ask for this path


@app.api_route("/", methods=["GET", "HEAD"], include_in_schema=False)
async def index():
    return FileResponse(STATIC_DIR / "index.html")


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
