# Step 7: LangGraph state, supervisor graph and failure handling (2026-10-19)

Versions checked: langgraph 1.2.16, langchain 1.4.6 (`create_agent` + middleware), langgraph-checkpoint 4.3.0.

## Decisions

| Choice | Decision |
|---|---|
| Supervisor control | Plan once per turn (one Haiku call, ≤ 3 ordered steps), then follow `plan`/`step` in state |
| Workers | LangChain `create_agent` per worker; router, limits and tool-error handling as middleware |
| Durable state | Option A: `langgraph-checkpoint-firestore` 0.4.0 (`FirestoreSaver`), in-memory saver locally; option B is the fallback if it fails the restart test |
| Multi-worker turns | `finalize` makes one routed synthesis call that merges worker results into one cited answer |

## Implementation results (2026-10-20)

Code: `src/agents/{models,router,tracing,workers,graph}.py`. Tests: 48 passing (`tests/test_graph.py` has 11
failure-injection tests using a scripted model; `tests/test_concurrency.py` is a cold-start regression test).

End-to-end run with real models, tools and Tavily (`notes/run_questions.py`; traces in `notes/e2e_run.md`
and `notes/e2e_run_after_fixes.md`):

| Turn | Plan | Providers | Total | Cost | Citations verified |
|---|---|---|---|---|---|
| How does Self-RAG decide when to retrieve…? | research | Haiku | 9.0 s (17.3 s before fix 1) | $0.0032 | 4/4 |
| What changed in the latest MCP spec release? | research (web) | Haiku | 12.7 s | $0.0027 | 6/7 (fix 3) |
| Summarize the Chain-of-Verification paper | summary | Haiku plan, luna | 10.8 s | $0.0015 | 6/6 |
| Which multi-agent papers are from 2025+, and what do they find? | data → research → synthesis | Haiku | 20.6 s | $0.0042 | 7/7 |
| (follow-up) Summarize the first one you listed | summary ("Why Do Multi-Agent LLM Systems Fail?") | Haiku plan, luna | 11.9 s | $0.0017 | 5/5 |
| Summarize recent news coverage of A2A | summary (shared tavily_search) | Haiku plan, luna | 33.1 s (43.1 s before fix 2) | $0.0023 | 4/4 |

Problems found in these runs and fixed:
1. Parallel `search_papers` calls on a cold start crashed inside chromadb (client created from several
   threads at once). Lock around client creation + warm-up at startup; regression test runs in a fresh process.
2. The Summary agent ran 4 web searches + 2 extracts at "advanced" depth (2 credits each). Tool schemas now
   expose only the useful arguments (no depth/images), depth is forced to basic, and the prompt allows ≤ 2 searches.
3. A web citation counted as unverified because the model wrote `www.` in front of the retrieved URL; URLs are
   normalized before comparison.
4. (Found while writing tests) `ModelCallLimitMiddleware(exit_behavior="end")` appends an AI message saying the
   limit was hit, which would have been shown as the answer; switched to `"error"`.
Live check: Haiku forced to fail (401) after its first tool call → gpt-6-luna continued the same tool loop,
including Haiku's thinking/tool-use blocks in the history, and later calls skipped Anthropic (marked unhealthy).

Not yet measured: time to the first *answer* token. "First streamed token" in the run log is the supervisor's
plan output; the answer starts after the agent's tool calls. The API layer must stream only answer tokens and
show trace events meanwhile.

## Graph

```mermaid
flowchart LR
    START((start)) --> supervisor
    supervisor -- "next_agent = research" --> research
    supervisor -- "next_agent = data" --> data
    supervisor -- "next_agent = summary" --> summary
    supervisor -- "next_agent = finalize" --> finalize
    research --> supervisor
    data --> supervisor
    summary --> supervisor
    finalize --> END((end))

    subgraph research [Research agent]
        r_llm[LLM via router] <--> r_tools["search_papers · tavily_search (MCP)"]
    end
    subgraph data [Data agent]
        d_llm[LLM via router] <--> d_tools["describe_schema · run_sql"]
    end
    subgraph summary [Summary agent]
        s_llm[LLM via router] <--> s_tools["get_paper · tavily_search · tavily_extract (MCP)"]
    end
```

- The supervisor writes `next_agent` and `route_reason`; a conditional edge follows `next_agent`.
  Routing is visible in state, not hidden inside an LLM call.
- Each worker is a `create_agent` tool loop with its own prompt and tools, run inside a wrapper node
  (timeout + error capture) that always returns to the supervisor.
- `finalize` produces the turn's answer: the worker's answer as-is when one worker ran, a short
  synthesis when several did, or an explanation of what failed when none succeeded.

## State (persisted per `thread_id` = chat session)

| Field | Type | Scope | Purpose |
|---|---|---|---|
| `messages` | `list[AnyMessage]` (add_messages) | conversation | user questions + final answers only (no tool chatter), so follow-ups like "summarize the second one" work |
| `question` | `str` | turn | the current question |
| `plan` | `list[{agent, task}]` | turn | the supervisor's ordered steps (max 3) |
| `step` | `int` | turn | index of the next plan step |
| `next_agent` | `research \| data \| summary \| finalize` | turn | drives the conditional edge |
| `route_reason` | `str` | turn | why the supervisor chose it (shown in the UI) |
| `agent_outputs` | `list[{agent, task, answer, citations, tools_used, ok}]` | turn | what each worker produced |
| `citations` | `list[{id, arxiv_id or url, section, pages}]` | turn | for the citation panel |
| `llm_calls` | `list[{node, provider, model, rule, reason, input_tokens, output_tokens, ttft_s, latency_s, fallback}]` | turn | routing decisions + cost/latency for the trace and evaluation |
| `errors` | `list[{agent, kind, message}]` | turn | captured worker/tool/provider failures (redacted) |

Turn-scoped fields are reset by the supervisor at the start of every turn. Raw tool outputs (whole papers,
web pages) stay inside the worker and are not written to the persisted state, which keeps each checkpoint
far below Firestore's 1 MiB document limit.

## LLM router (one `wrap_model_call` middleware shared by all agents)

| Rule | Condition | Provider/model |
|---|---|---|
| `supervisor-latency` | supervisor planning call | claude-haiku-5-5, effort low |
| `data-latency` | Data agent call | claude-haiku-5-5 |
| `research-detail` | Research call, prompt ≤ 8K tokens | claude-haiku-5-5 |
| `research-long-context` | Research call, prompt > 8K tokens | gpt-6-luna |
| `summary-headings` | Summary agent call | gpt-6-luna |
| `fallback` | chosen provider errored/timed out on this call, or failed in the last 60 s | the other provider |

Each call appends to `llm_calls` and emits a `trace` event: e.g.
`research → claude-haiku-5-5 (rule research-detail: 3.1K-token prompt ≤ 8K; per-claim citations in bake-off)`.

## Failure handling (a failing worker must not crash the graph)

| Failure | Where it is caught | What happens |
|---|---|---|
| Provider error / timeout / rate limit | router middleware | same call retried once on the other provider; `fallback=true` in `llm_calls`; provider marked unhealthy for 60 s |
| Tool error (Tavily 401/timeout, bad SQL, unknown paper) | tool (`handle_tool_error`) | error text returned to the agent, which can adapt (e.g. answer from the corpus and say web search was unavailable) |
| Worker exception, step limit, or > 60 s | worker wrapper node | entry in `errors`, `ok=false` output, control returns to the supervisor |
| Supervisor planning fails | supervisor node | falls back to a keyword rule (e.g. "summarize" → summary, "how many/list/who" → data, else research) |
| Everything fails | finalize | answer says which parts failed and why; HTTP stream still ends with `done` |
| Runaway loops | limits | ≤ 3 worker steps per turn; ≤ 6 model calls and ≤ 6 tool calls per worker |

Each row gets a test that injects that failure and asserts the graph still returns an answer.

## Durable state options (Firestore)

| Option | What is stored | Work | Pros | Cons |
|---|---|---|---|---|
| A. `langgraph-checkpoint-firestore` 0.4.0 | full LangGraph checkpoints per thread | ~5 lines | canonical checkpointer path; graph state resumes automatically | single-maintainer package (589 lines, read in full before use); sync client run in a thread pool; a checkpoint per graph step (~10-20 writes per turn) |
| B. Own conversation store | one Firestore doc per session: list of turns (question, answer, citations, route) | ~60 lines | 1 read + 1 write per turn; tiny docs; fully understood and tested | not a LangGraph checkpointer (no mid-graph resume); graph runs with an in-memory saver per turn |
| C. Own Firestore `BaseCheckpointSaver` | full checkpoints | ~200 lines | checkpointer semantics with our own code | rebuilds option A; most testing |
| D. Cloud SQL + official `langgraph-checkpoint-postgres` | full checkpoints | config + infra | official, robust saver | Cloud SQL instance costs money even when idle; VPC/connector setup |

Firestore free tier (checked 2026-10-19, docs.cloud.google.com/firestore/docs/quotas): 50,000 reads,
20,000 writes, 20,000 deletes per day, 1 GiB stored; maximum document size 1 MiB.
Local development and tests use LangGraph's in-memory saver in every option.

## Later changes (final design: `docs/architecture.md`)

- **Timeout:** the worker timeout is 90 s, not 60 s.
- **Router:** it also routes the merge call (`synthesis-detail` / `synthesis-long-context`), and the fallback rules
  are named `fallback-error` and `fallback-unhealthy`.
- **State:**
  - `citations` entries carry the marker, kind (paper or web), verified flag and, for search hits, the source chunks.
  - `llm_calls` records tokens, latency and cost, but not a per-call time to first token.
  - The state also has `trace` and `answer` fields.
  - `errors` holds failed steps only. Tool errors and provider failures that the fallback recovered from show up in
    `trace` and `llm_calls` instead.
- **Tool errors:** turned into messages the agent can read by `ToolTraceMiddleware`; the Tavily tools also set
  `handle_tool_error`.
- **Durable state:** option A was used. The Firestore saver's prefix-delete bug is handled by disallowing `_` in
  session IDs (`notes/step10_deploy.md`).
- **Time to first answer token:** measured from step 8 on (`notes/step8_api_ui.md`, `notes/step9_ttft.md`,
  `docs/evaluation.md` §5).
