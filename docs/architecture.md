# Architecture

A question goes from the chat page to a FastAPI service on Cloud Run. There a LangGraph supervisor plans it, one or
more specialised agents answer it with their tools, and the answer streams back as Server-Sent Events. Each model
call is routed between two providers. Conversation state is checkpointed in Firestore.

```mermaid
flowchart LR
    browser["Chat page<br/>(static/, vanilla JS)"] -- "POST /api/chat, answer streamed back as SSE" --> api
    subgraph run ["Cloud Run service (one container)"]
        api["FastAPI<br/>src/api"] --> orch["LangGraph supervisor graph<br/>src/agents"]
        orch --> tools
        subgraph tools ["Tools (src/tools)"]
            chroma[("Chroma index<br/>2,701 chunks")]
            sqlite[("SQLite<br/>paper metadata")]
            mcp["Tavily MCP client<br/>(shared)"]
        end
    end
    orch -- "routed model calls" --> openai["OpenAI<br/>gpt-6-luna"]
    orch -- "routed model calls" --> anthropic["Anthropic<br/>Claude Haiku 5.5"]
    chroma -. "query embeddings" .-> emb["OpenAI<br/>text-embedding-3-small"]
    mcp -- "Streamable HTTP, ?tavilyApiKey=" --> tavily["Tavily Remote MCP"]
    orch -- "checkpoints (read and write)" --> firestore[("Firestore")]
    secrets["Secret Manager"] -. "API keys at startup" .-> run
```

## 1. One question, end to end

1. The page sends `POST /api/chat {query, session_id}`. A session that is already answering gets HTTP 409.
2. `chat_events` (`src/api/streaming.py`) starts the graph with `stream_mode=["messages", "custom"]` and
   `subgraphs=True`, using the session ID as LangGraph's `thread_id`.
3. **Supervisor**: one planning call returns 1-3 ordered steps (`{agent, task}`) and a reason. The plan and the
   chosen agent are written into state, and an `agent_route` trace event is emitted.
4. **Workers**: each step runs one agent's tool loop. A pre-fetch may run the agent's first tool call for it (section 9).
   Every model call is routed (section 4) and every tool call is traced. The worker always returns to the
   supervisor, which moves on to the next step.
5. **Finalize**: with one successful step its answer is used as is; with several, one merge call combines them.
   It collects the citations each worker extracted and checked (section 3).
6. The stream sends answer tokens as they are generated, a trace event for every orchestration step, one `citation`
   frame per source, and finally `done` with the authoritative answer, plan, providers, cost and timing.
7. LangGraph writes a checkpoint after each step, to memory locally and to Firestore on Cloud Run. So a reload,
   a follow-up question or a new instance sees the conversation.

## 2. Orchestration: a plan-once supervisor

```mermaid
flowchart LR
    START(("start")) --> supervisor
    supervisor -- "next_agent = research" --> research
    supervisor -- "next_agent = data" --> data
    supervisor -- "next_agent = summary" --> summary
    supervisor -- "next_agent = finalize" --> finalize
    research -- "agent_outputs, step + 1" --> supervisor
    data -- "agent_outputs, step + 1" --> supervisor
    summary -- "agent_outputs, step + 1" --> supervisor
    finalize -- "answer, citations" --> STOP(("end"))

    research -.-> search_papers[["search_papers<br/>(Chroma)"]]
    research -.-> tavily_search[["tavily_search<br/>(Tavily MCP, shared)"]]
    summary -.-> tavily_search
    summary -.-> get_paper[["get_paper<br/>(Chroma)"]]
    summary -.-> tavily_extract[["tavily_extract<br/>(Tavily MCP)"]]
    data -.-> run_sql[["describe_schema, run_sql<br/>(SQLite)"]]
```

Solid arrows are graph edges, labelled with what they carry in state; dotted arrows are each agent's tools. The
supervisor-to-worker edges are one conditional edge that follows `next_agent`.

- **Pattern:** LangGraph `StateGraph` with the supervisor pattern. The supervisor writes `next_agent` and
  `route_reason`, and a conditional edge follows `next_agent`, so every routing decision is visible in state and in
  the trace rather than hidden inside a model call.
- **Plan once:** the supervisor makes a single planning call per question (`SUPERVISOR_PLAN` in
  `src/agents/prompts.py`), sees the last 3 question/answer pairs for follow-ups, and returns JSON with at most 3
  steps. On later visits it only advances `step`. One call instead of one per hop keeps planning at about 1.4 s.
  For a two-step plan the second agent receives the first agent's result, so
  "which 2024 papers… and what do they propose" works as data → research.
- **Paper titles in quotes:** the planner puts exact paper titles in double quotes in its tasks, which the summary
  pre-fetch uses to fetch the right paper.
- **Questions about the assistant:** greetings and questions such as "What can you do?" become one research step
  whose task is to say briefly what the assistant can do, without searching.
- **Fallback plan:** if both providers fail the planning call, a keyword rule picks one agent (summary / data /
  research), so the question is still attempted.

### State (`ChatState` in `src/agents/graph.py`)

| Field | Scope | Contents |
|---|---|---|
| `messages` | conversation | questions and final answers only (no tool chatter), for follow-ups |
| `question` | turn | the current question |
| `plan`, `plan_reason`, `step` | turn | the supervisor's steps, its reason, the index of the next step |
| `next_agent`, `route_reason` | turn | drives the conditional edge; shown on the page |
| `agent_outputs` | turn | per step: agent, task, answer, citations, tools used, ok, latency |
| `citations` | turn | marker, paper or URL, section, pages, verified flag, source chunks (ID and text) |
| `llm_calls` | turn | per model call: node, kind, provider, model, rule, reason, tokens, latency, cost, fallback |
| `errors` | turn | failed steps (redacted): worker exception, timeout, step limit, or both providers failing |
| `trace` | turn | every event the page shows, in order |
| `answer` | turn | the final answer |

A new question resets the turn fields (`new_turn`). Raw tool output (whole papers, web pages) never enters this
state: the worker agents are compiled with `checkpointer=False`. That keeps each checkpoint far below Firestore's
1 MiB document limit.

## 3. The agents

| Agent | Tools | Prompt focus | Model (section 4) |
|---|---|---|---|
| **Research** | `search_papers`, `tavily_search` | answer only from retrieved passages or web results; cite every claim `[arXiv:ID, section, p.N]` or `[web: URL]`; at most 3 web searches | Haiku 5.5 (≤ 8K-token prompt), gpt-6-luna above |
| **Data** | `describe_schema`, `run_sql` | write SQL for the given schema, show the query, never guess numbers | Haiku 5.5 |
| **Summary** | `get_paper`, `tavily_search`, `tavily_extract` | structured summary (problem, approach, key results, limitations) with section and page citations; web text cited as `[web: URL]`; at most 2 web searches | gpt-6-luna |

Each worker is a LangChain `create_agent` tool loop (`src/agents/workers.py`) with the same middleware stack:

1. `RouterMiddleware` (`awrap_model_call`): picks the provider for each model call and falls back on failure.
2. `ToolTraceMiddleware` (`awrap_tool_call`): emits a trace event for each tool call (agent, tool, arguments,
   result summary, latency, `mcp_server: tavily` for MCP tools). It turns any tool exception into an error message
   the agent can read, so one broken tool cannot crash the worker.
3. `ModelCallLimitMiddleware(6, exit_behavior="error")` and `ToolCallLimitMiddleware(6)`: stop runaway loops. "error",
   not "end": the "end" behaviour appends a "limit reached" message that would look like an answer.

`run_worker` wraps every step: a 90 s timeout, exceptions caught and recorded in `errors`, citations extracted and
verified, and control always returned to the supervisor.

**Citation checking:** `run_worker` extracts every `[arXiv:…]` and `[web: …]` marker from the worker's answer, and
finalize collects them for the turn.
- **Verified flag:** each citation is marked verified if that paper or URL was actually retrieved in the turn (URLs
  compared without `www.` or a trailing slash). The page shows unverified citations differently.
- **Source chunks:** a citation copied from a search result also carries the IDs and text of the retrieved chunks
  it labels (for example `2401.15884#009`). The citations panel shows them, so each claim links back to the passage
  it came from. Citations into a whole paper fetched for a summary carry the section and page instead. In the
  routed evaluation run, 83 of the 92 citations to searched passages copied the label exactly. The other 9 changed
  the section or page, so they keep only the per-paper check.
- **Several citations in one bracket:** models sometimes write `[arXiv:A, 2 Method, p.3; 4 Results, p.6]` or
  `[web: url1; web: url2]` (34 of 167 saved answers). `split_citations` turns each part into its own citation, so
  it is checked and linked on its own, and the page shows one chip per part.

## 4. LLM routing between two providers

**Routing dimension: hybrid.** Both models cost the same per token ($0.10 / $0.50 per 1M input / output tokens), so
most rules are capability-based (what kind of call it is, how long the prompt is), with latency deciding where both
models did equally well. Cost enters through the tokenizer: Haiku 5.5 counts 1.5-1.6x more tokens for the same text
(bake-off medians: 1.57x on research passages, 1.50x on whole papers), so long prompts are cheaper on gpt-6-luna.
The rules come from a bake-off on real agent tasks (`notes/step6_bakeoff.md`) and were re-checked by the evaluation
(`docs/evaluation.md`, section 7).

| Rule | When | Model | Dimension | Evidence |
|---|---|---|---|---|
| `supervisor-latency` | planning | Haiku 5.5, effort low | latency (equal capability) | both models 12/12 in the bake-off, Haiku faster (0.57 vs 0.83 s to first token); in the evaluation Haiku planned 27/28 as expected, gpt-6-luna 23/28 |
| `data-latency` | Data agent | Haiku 5.5 | latency (equal capability) | both 5/5 correct SQL; Haiku's data step 1.95 s vs 3.46 s |
| `research-detail`, `synthesis-detail` | research or merge, prompt ≤ 8K tokens | Haiku 5.5 | capability | more citations and detail at equal grounding (4.5 vs 3.2 citations per answer) |
| `research-long-context`, `synthesis-long-context` | prompt > 8K tokens | gpt-6-luna | cost and capability (long context) | Haiku's tokenizer counts ~1.6x more tokens for the same research text |
| `summary-headings` | Summary agent | gpt-6-luna | capability | copied section headings exactly (26/26 vs 7/39) |
| `fallback-error` | the chosen provider's call failed | the other provider | reliability | same call retried once |
| `fallback-unhealthy` | the chosen provider failed in the last 60 s | the other provider | reliability | avoids a known-bad provider |

In normal use both providers answer: research, data and planning calls go to Haiku 5.5, and paper summaries (and any
prompt over 8K tokens) go to gpt-6-luna. In the evaluation's routed run, 72 of 77 calls went to Haiku and 5 to
gpt-6-luna. Asking for a paper summary shows gpt-6-luna on the routing card. The reason shown for a short research
or merge call also says when gpt-6-luna would take over ("prompts over 8K and paper summaries go to gpt-6-luna").

- **Where it lives:** `src/agents/router.py`. Prompt size is counted with `cl100k_base` before the call.
- **Fallback:** `call_with_fallback` catches provider errors (OpenAI/Anthropic API errors, HTTP errors, timeouts),
  marks the provider unhealthy for 60 s and retries the same call on the other one. A live test forced Haiku to fail
  in the middle of a tool loop, and gpt-6-luna continued the same loop.
- **Recorded for every call:** each routing decision is emitted as an `llm_route` trace event (the rule and its
  reason) and recorded in `llm_calls` with tokens, latency and cost. The page shows it on the routing card.
- **Model settings** (`src/agents/models.py`):
  - Both providers: 45 s timeout and one SDK retry.
  - Planning: gpt-6-luna with `reasoning_effort="none"`, or Haiku with `effort: low`.
  - Haiku gets no temperature, top_p or top_k, because Haiku 5.5 rejects non-default sampling parameters.

## 5. Retrieval-augmented generation

**Corpus:**
- 94 arXiv papers across 10 topics (`data/papers.csv`), every ID and title checked against the arXiv API
  (`scripts/verify_papers.py`).
- PDFs from export.arxiv.org (`scripts/download_pdfs.py`), downloaded on 2026-10-20 UTC. The exact version of each
  (for example `2210.03629v3`) and its checksum are in `data/pdf_versions.csv`, and the download script fetches
  those versions, so a rebuild reproduces the same chunks.

**Extraction and chunking** (`src/rag/chunking.py`):
- Text comes from PyMuPDF, with NFKC normalisation (ligatures) and rejoined line-end hyphenation.
- Only the main text is kept: the text is cut at the references, or at the first appendix heading where an
  appendix comes before the references.
- **Section detection** uses font size and weight, numbered headings, IEEE Roman numerals and standard unnumbered
  names. Headings were found in all 94 papers. Ten detection problems were found and fixed while iterating
  (`notes/step3_corpus.md`).
- **Chunks** are split within sections with LangChain's `RecursiveCharacterTextSplitter`: about 512 tokens with
  75 tokens of overlap. Each chunk keeps its paper, section and pages for citations, which gives 2,701 chunks.

**Index** (`src/rag/ingest.py`, `src/rag/retriever.py`):
- An embedded Chroma collection (`papers_header`) of `text-embedding-3-small` vectors, searched by cosine
  similarity.
- What gets embedded is `"Paper: <title>\nSection: <section>\n\n<chunk>"`, which retrieved the right paper first
  in 12/12 spot checks against 10/12 for the plain chunk text.
- The index (about 60 MB) is built before deployment and copied into the image, so there is no vector database service
  to run.

**Tools** (`src/tools/corpus_tools.py`):
- **`search_papers(query, k=5, arxiv_id=None)`** returns passages with ready-made citations like
  `[arXiv:2401.15884, 4.2 Retrieval Evaluator, p.4]`. It can be restricted to one paper.
- **`get_paper(paper, section=None)`** resolves an arXiv ID, a title or a short name ("Self-RAG", "tau-bench"),
  then returns the paper in reading order with section headings and pages and the overlap between chunks removed.
  Text is capped at 12K tokens; past that, the outline is returned so the agent can ask for specific sections.
- **Shared retriever:** the Chroma client is created once, under a lock, and warmed up at startup. Creating it
  from several threads at once on a cold start crashed inside chromadb; a regression test covers this.

**Retrieval k:** `search_papers` returns the top 5 chunks by default (the agent may ask for more), and the pre-fetch
for a research step retrieves 6.

**Augmentation prompt.** The retrieved chunks are injected into the Research agent's first message, and further
searches come back as tool results (JSON objects with `citation`, `chunk_id`, `arxiv_id`, `title`, `section`,
`pages`, `score` and `text`). The citation rules are in the system prompt (`RESEARCH_AGENT` in `src/agents/prompts.py`):

```text
[system]
You are the Research agent for a corpus of AI-agent research papers.

Answer the question using only the passages and web results provided. Rules:
- Cite every factual claim right after it, copying the passage's citation exactly, e.g.
  [arXiv:2210.03629, 3.1 Setup, p.4]. Cite web results as [web: <url>].
- Never cite a passage you were not given, and never invent page or section numbers.
- If the provided material does not answer the question, say so plainly and say what is missing
  instead of answering from memory.
...  (tool instructions: search the papers first, the web for anything newer or missing)

[user]
Task: {task from the supervisor's plan}

The user's original question: {question}

Passages already retrieved for this task with search_papers (cite them exactly as given):

[arXiv:{arxiv_id}, {section}, p.{page}] ({paper title})
{chunk text}

[arXiv:...]   (6 passages in total)
```

For a summary of a named paper, the user message carries the fetched paper instead: `Paper text already fetched with
get_paper(...): arXiv:{id} - {title}`, followed by the text with `## {section} (p.{page})` headings, which the
Summary prompt tells the agent to cite. Because the model copies citations from these labels, every citation can be
checked against what was retrieved and linked to its source chunk (section 3).

**Framework.** The pipeline is built from LangChain components:
- `RecursiveCharacterTextSplitter` at ingest, and `OpenAIEmbeddings` for chunk and query vectors.
- LangChain tools inside the `create_agent` loops for retrieve → augment → generate.

Retrieval is a tool the agent calls (agentic RAG) rather than a fixed LCEL chain, so the agent can search again with
different wording or inside one paper when the first passages fall short. The pre-fetch keeps the first retrieval
as fast as a fixed chain would be.

## 6. Data agent database

`src/data/build_db.py` builds `data/papers.db` from the paper list, cached arXiv API metadata, the PDFs (page counts)
and the chunks:
- `papers`: ID, title, topic, dates, categories, number of authors, pages, comment, abstract, chunk and section counts
- `authors` and `paper_authors`: author order
- `sections`: per paper, each heading with its first page and number of chunks

Model-written SQL is untrusted, so `run_sql` (`src/tools/sql_tools.py`) has these guards:
- the database is opened read-only (`mode=ro`, `PRAGMA query_only`)
- only a single `SELECT`/`WITH` statement is accepted
- an SQLite authorizer allows reads only (no `ATTACH`, `PRAGMA`, writes or schema changes)
- a 2 s time limit and a 50-row cap

Errors come back as text, so the agent can fix its query.

## 7. MCP integration: shared Tavily web search

- **Connection** (`src/tools/tavily_mcp.py`): `langchain-mcp-adapters` connects to Tavily's remote MCP server over
  HTTP, with the API key in the URL query (`?tavilyApiKey=`). The tools come from the server's `tools/list` at
  startup.
- **Shared tools:** one client and one set of tool objects. The same `tavily_search` object is given to both the
  Research and the Summary agent, and Summary also gets `tavily_extract`.
- **Why share one MCP tool:** the two agents need live web access for different jobs.
  - Research uses `tavily_search` for facts that are newer than the papers or missing from them, for example
    "What are the latest developments around the Model Context Protocol?".
  - Summary uses it to find recent coverage of a paper or topic and then reads the best pages with
    `tavily_extract`, for example "Summarize recent news coverage of the Model Context Protocol".
  - One shared connection means one place to cap credits and result sizes and to redact the key, instead of
    two copies to keep in sync.
  - Each call shows in the trace as an `mcp_tool_call` event naming the calling agent and `mcp_server: tavily`.
- **Curated arguments:** only the useful arguments are exposed (query, result count, topic, dates and domains for
  search; URLs and query for extract). Search depth is forced to "basic" (1 credit). Results are capped at 5 per
  search, 1,500 characters per snippet and 8,000 characters per extracted page. The prompts allow at most 3 web
  searches per question for Research and 2 for Summary, and web text is always cited as `[web: <url>]`.
- **Errors:** Tavily reports failures such as a bad key or a rate limit inside a normal-looking result, so these are
  detected and raised as tool errors instead of looking like "no results". If the server can't be reached at
  startup, stand-in tools return a clear "web search unavailable" error and the app still answers from the corpus.
- **Secret handling:** the key travels in the URL, and HTTP libraries log URLs, so it is redacted everywhere:
  - in error messages and trace events
  - in every log record, including arguments and tracebacks
  - httpx request logging is set to WARNING

## 8. Streaming API and chat page

**Endpoints** (`src/api/app.py`):
- `POST /api/chat`: the SSE stream.
- `POST /api/reset`: deletes the session's checkpoints.
- `GET /api/history`: earlier turns, so a reload or a new instance restores the conversation.
- `GET /api/health`: index size, web search status, models, state backend, fast paths, start time.
- `/` and `/static/*`: the page.

**SSE frames** (the page's side is in `docs/frontend.md`):

| Frame | Data |
|---|---|
| `token` | `{text, segment}`: answer text only |
| `trace` | `plan`, `agent_route`, `agent_start`/`agent_end`, `llm_route`/`llm_done`, `rag_retrieval`, `paper_fetch`, `sql_schema`, `sql_query`, `mcp_tool_call`, `error`, `final`, and `retract` |
| `citation` | one per source the answer cites, with its verified flag and, for search hits, the source chunks |
| `error` | `{message, fatal}`: a failed step (non-fatal) or a crashed run (fatal) |
| `done` | answer, plan, route reason, providers, number of model calls, cost, timing (`total_s`, `ttft_s`, LLM / retrieval / web / SQL time), errors |

**What gets streamed:**
- Only answer tokens are forwarded: tokens from the single planned agent, or from finalize when the plan has
  several steps. The supervisor's JSON plan and tool-calling turns are filtered out. If a model turn that already
  streamed text turns out to be a tool call, a `retract` event removes that text from the page.
- A heartbeat comment goes out every 15 s, and a client disconnect (the Stop button) cancels the graph run.
- The stream always ends with `done`, even after a crash.

**The page** (`static/`) shows:
- the routing card: plan, models with their rules, and why
- a badge for each trace event, including the MCP calls
- a progress line while tools run
- citation chips linked to a citations panel, which shows each source's paper, section and page, plus the
  retrieved chunk(s) behind it
- time, first-token time, model calls and cost per answer

Model and web text is HTML-escaped before the small markdown renderer runs, and links must be http(s).

## 9. Latency design

- **Pre-fetch** (`prefetch` in `workers.py`): the agent's obvious first tool call is made before its first model
  call, which would otherwise only pick that tool.
  - For a research step, `search_papers(task, k=6)`.
  - For a summary of a named paper (an arXiv ID or a quoted title), `get_paper`.
  - Skipped for web or "latest" tasks, and for research steps after the first: their task was written before the
    earlier step found anything.
- **Terse middle steps:** in a multi-step plan, every step except the last is told its result goes to the next step,
  so it returns only the needed facts.
- **Measured effect:** together these cut the median time to the first answer token from 6.1 s to 4.3 s and the
  cost by 23%, with the same answer quality (`docs/evaluation.md`, section 5.3). `FAST_PATHS=0` turns both off.
- **Startup work done in advance:** the tokenizer file is downloaded into the image, and the Chroma client is
  opened at startup rather than on the first question.

## 10. State and persistence

- **Checkpointer:** `STATE_BACKEND=memory` uses LangGraph's `InMemorySaver` (local runs and tests).
  `STATE_BACKEND=firestore` uses `FirestoreSaver` from the community package `langgraph-checkpoint-firestore` 0.4.0,
  which was read in full before use (`notes/step10_deploy.md`). Its storage layout is one document per session,
  with a sub-collection of checkpoints, one per graph step.
- **Restarts:** conversations survive Cloud Run restarts and new revisions. This was verified by deploying a new
  revision and reading an earlier session back through `/api/history`.
- **Session IDs** must match `^[A-Za-z0-9-]{1,64}$`. The package deletes a session by document-name prefix
  (`"<id>_"`), so allowing `_` would let resetting `abc` also delete `abc_x`.
- **Cost:** a turn is a few dozen document writes, within Firestore's free tier (20,000 writes a day).

## 11. Failure handling

| Failure | Caught in | Result |
|---|---|---|
| Provider error, timeout or rate limit | router | same call retried on the other provider; that provider avoided for 60 s |
| Tool error (bad SQL, unknown paper, Tavily refusal) | tool / `ToolTraceMiddleware` | the error text goes back to the agent, which can try again or answer without it |
| Pre-fetch fails | `prefetch` | ignored; the agent still has the tool |
| Worker exception, step limit, or more than 90 s | `run_worker` | recorded in `errors`, the step marked failed, control back to the supervisor |
| Planning fails on both providers | supervisor | keyword plan |
| Some steps fail | finalize | answer from the steps that worked, plus a note on what failed |
| Every step fails | finalize | an answer that says what failed and why |
| Graph crashes | `chat_events` | fatal `error` frame, then `done` |
| User presses Stop | `chat_events` | the graph run is cancelled; if the question was already saved, a reload shows it as unanswered |
| Tavily unreachable at startup | `load_tools` | stand-in tools; the app starts and answers from the corpus |

The provider, tool, pre-fetch, worker, planning, finalize and graph-crash rows each have a test that injects the
failure with a scripted model (`tests/test_graph.py`, `tests/test_api.py`).

## 12. Deployment

- **Image** (`Dockerfile`):
  - Two stages on `python:3.13-slim`: dependencies in a virtualenv, a non-root user.
  - Contains only `main.py`, `src/`, `static/`, `data/papers.db` and the prebuilt `chroma_index/`; PDFs, notes,
    tests and secrets stay out.
  - Exact dependency versions are pinned in `requirements.txt`. `requirements.lock` pins every transitive package at
    the version in the deployed image and is passed to pip as constraints, so a rebuild cannot drift.
- **Google Cloud:**
  - `scripts/gcp_setup.sh`: one-time and re-runnable. It enables the APIs, creates the Artifact Registry
    repository and the Firestore database (Native mode, us-west1), creates a runtime service account with only
    `roles/datastore.user`, and stores the three API keys in Secret Manager, readable by that account. In new
    projects it also grants the build account the Cloud Build role.
  - `deploy.sh`: builds with Cloud Build and deploys to Cloud Run (us-west1, 1 vCPU, 1 GiB, CPU boost,
    concurrency 10, 300 s timeout, 0-3 instances). Keys come in with `--set-secrets` and never appear in the
    image or the plain configuration.
- **Scaling and cold starts:** with `min-instances 0` an idle service costs nothing, but the first request after an
  idle period waits 40 s or more for a new instance (38.5-56.1 s in three measured cold starts). The README warns
  visitors (`docs/evaluation.md`, section 5.4).

## 13. Alternatives considered

| Part | Used here | Alternative | Why this option |
|---|---|---|---|
| Vector store | Chroma, embedded, index baked into the image | Pinecone | no external service or extra API key; the same retrieval code runs locally and on Cloud Run |
| Durable conversation state | Firestore checkpoints | Cloud Storage with FUSE, or Cloud SQL | a LangGraph checkpointer exists for it; the free tier covers the load; nothing to mount or provision |
| Live web knowledge | Tavily Remote MCP | Vertex AI Search | the questions need the open web (news, releases), and Vertex AI Search covers one organisation's datastore |
| Sharing between agents | one MCP tool used by two agents | A2A protocol | both agents already need the same web tool; A2A would add agent discovery and task messages this design doesn't need |
| Evaluation | RAGAS, plus factual recall | DeepEval | RAGAS covers retrieval and grounding, so a second framework would mostly repeat it |
| Frontend | vanilla HTML, CSS and JavaScript | HTMX | reading a POST stream takes little code with `fetch`, so a library wasn't needed |

## 14. Code map

| Path | Contents |
|---|---|
| `main.py` | entry point (uvicorn on `$PORT`) |
| `src/agents/graph.py` | state, supervisor, finalize, graph assembly, tool loading |
| `src/agents/workers.py` | worker agents, middleware, pre-fetch, citation extraction, `run_worker` |
| `src/agents/router.py` | routing rules, fallback, provider health |
| `src/agents/models.py` | model clients, prices, text extraction from mixed content blocks |
| `src/agents/prompts.py` | all prompts |
| `src/agents/tracing.py` | `RunLog`: trace events and model-call records from inside agents |
| `src/api/app.py`, `src/api/streaming.py` | HTTP routes, checkpointer choice, log redaction; graph run → SSE |
| `src/tools/` | corpus search and fetch, read-only SQL, Tavily MCP client |
| `src/rag/` | chunking, embedding, retrieval |
| `src/data/build_db.py` | metadata database |
| `static/` | the chat page |
| `eval/` | test set, evaluation runs, RAGAS scoring, cold/warm timing, live smoke checks (`smoke.py`) |
| `tests/` | unit, failure-injection, API, logging and concurrency tests (scripted models; tests marked `network` call the live APIs) |
