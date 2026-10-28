# Step 8: FastAPI SSE backend and chat page (2026-10-20)

Contract (see `docs/frontend.md`): (POST `/api/chat` `{query, session_id}` → `text/event-stream` with
`token`, `trace`, `citation`, `error`, `done`; fetch + ReadableStream; distinct badges for `agent_route`,
`llm_route`, `rag_retrieval`, `mcp_tool_call`; citations panel; submit disabled while streaming; Reset).

## Files

- `main.py`: entry point (`uvicorn main:app`, or `python main.py` with `$PORT`).
- `src/api/app.py`: routes: `POST /api/chat` (SSE), `POST /api/reset`, `GET /api/history`, `GET /api/health`,
  `/` + `/static/*`; startup loads tools (falls back to "web search unavailable" stubs if Tavily is down) and
  compiles the graph; per-session busy guard (409); log redaction.
- `src/api/streaming.py`: graph run → SSE frames; heartbeat comment every 15 s; client disconnect cancels the run.
- `static/index.html`, `static/styles.css`, `static/app.js`: vanilla page, no build step.

## Streaming only the answer

LangGraph `stream_mode=["messages", "custom"]`, `subgraphs=True`. A token is forwarded only if it is an
`AIMessageChunk` from the node that produces the answer: the single planned worker (namespace `research:…`,
`data:…`, `summary:…`), or `finalize` when the plan has several steps. The supervisor's JSON plan, tool
messages and the final state write are never streamed. If a model turn that already streamed text turns out to
be a tool call, a `trace {"type": "retract", "segment"}` frame removes that text in the page. `done.answer` is
authoritative and replaces the streamed text at the end.

## Beyond the contract

- Routing card on every answer: plan (agent chips), each model used with its rule (hover = reason), why.
- Progress line while tools run ("Searching the papers…", "Searching the web through Tavily MCP…").
- Citation chips inside the answer link to the citations panel (arXiv abs page / web URL); unverified ones flagged.
- Metrics per answer: total time, first-answer-token time, model calls, cost, providers (hover: LLM/retrieval/web/SQL time).
- Page reload restores the conversation from `/api/history` (server-side state), which also shows Firestore durability.
- Stop button (AbortController): the server cancels the graph run.
- Safe rendering: all model/web text is HTML-escaped before the small markdown renderer runs; links are http(s) only.

## Tested

- `tests/test_api.py` (12): frames and order, no plan JSON in tokens, retract, multi-step streams only the
  synthesis, worker failure → non-fatal `error` + `done`, graph crash → fatal `error` + `done`, 422 validation,
  409 busy session, history + reset, page served. `tests/test_logging.py` (2). Whole suite: 62 passed.
- In the browser pane (desktop + 375 px mobile): streaming, routing card, trace badges, citations panel, two-agent
  question, reload restores history, Stop, Reset (server history deleted, new session ID).

## Found and fixed

1. **Tavily key in logs.** httpx logs every request URL at INFO, and the MCP URL carries the key, so the key
   was printed at startup. Fix: httpx/httpx2 at WARNING + a redaction filter on all handlers (messages, args,
   tracebacks). The first filter version flattened `record.args`, which broke uvicorn's access-log formatter;
   it now redacts arguments in place. Tests cover both.
2. Restored history did not scroll to the latest answer (scroll ran before layout).
3. `HEAD /` returned 405 (preview health checks); `/favicon.ico` 404 on every load.

## Latency (local server, warm, `notes/measure_latency.py`, one run each)

| Question type | First answer token | Total | Model calls | Cost |
|---|---|---|---|---|
| Data (SQL) | 2.94 s | 3.34 s | 3 | $0.00056 |
| Research, corpus | 5.53-7.76 s | 9.20-12.33 s | 4 | $0.0026-0.0029 |
| Research, web | 8.17 s | 9.74 s | 5 | $0.0017 |
| Summary | 6.96 s | 13.80 s | 3 | $0.0020 |
| Multi-step (data → research → synthesis) | 13.48 s | 16.05 s | 6 | $0.0032 |

LLM time dominates (retrieval 0.2-1.3 s, web search ~2.5 s). TTFT is the planning call (~1.1-1.5 s) plus the
agent's tool-selection rounds before the answer call starts.

## Later changes

- **Latency:** pre-fetching the first tool call and terse middle steps (`notes/step9_ttft.md`) cut the median time
  to the first answer token to 4.3 s over the 28 evaluation questions. The table above is from before that.
- **Citations panel:** for citations copied from search results, it now shows the source chunk(s) (ID and text).
  A bracket holding several citations becomes one chip and one panel entry per citation.
- **History restore:** messages are paired by role, so a question that was stopped before answering shows as
  unanswered instead of shifting every later pair.
- **Time to first token:** text that is later retracted as a tool-call preamble no longer counts.
- **Tests:** the suite now has 79 tests (73 run without network access).
