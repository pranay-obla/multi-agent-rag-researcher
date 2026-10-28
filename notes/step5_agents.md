# Step 5: Agent design decisions (2026-10-19)

## Decisions

| Choice | Decision |
|---|---|
| Specialized agents | Research, Data, Summary (plus the supervisor) |
| Sharing between agents | MCP tool sharing: one Tavily Remote MCP connection; `tavily_search` used by Research and by Summary |
| LLM routing | Rule-based router reading state fields; logs provider, model and reason for every call |
| Data agent data | Normalized SQLite of arXiv metadata for the 94 papers |

## Draft design (to be refined while building)

### Agents and tools

| Agent | Job | Tools | Distinct prompt focus |
|---|---|---|---|
| Research | Grounded answers about methods and findings, plus current developments | `search_papers` (Chroma top-k), `tavily_search` (MCP) | Answer only from retrieved chunks / web results; cite every claim as `[arXiv:id, section, p.N]` or URL |
| Summary | Summarize a whole paper or section; summarize recent coverage of a paper | `get_paper` (all chunks of one paper or section, by ID or title), `tavily_search` + `tavily_extract` (MCP) | Structured summary (problem, method, results, limitations) that keeps citations to sections and pages |
| Data | Questions about the corpus as data: counts, authors, years, topics | `describe_schema`, `run_sql` (read-only connection, SELECT only, row limit) | Write SQL against the given schema; show the query; never guess numbers |

Shared MCP tool: `tavily_search`. Research calls it for "what's new on X" questions; Summary calls it to find
recent coverage of a specific paper before extracting and summarizing it. Same tool, two agents, two contexts.

### Data agent schema (planned)

- `papers(arxiv_id, title, year, month, published, topic, primary_category, pages, comment, n_chunks)`
- `authors(author_id, name)` and `paper_authors(arxiv_id, author_id, position)`
- `sections(arxiv_id, section, n_chunks)` from `data/chunk_report.json` / `chunks.jsonl`
- Built by a script from `data/papers_verified.csv` + one arXiv API call for the full author lists.

### Supervisor graph (LangGraph, supervisor pattern)

START → supervisor → one of {research, data, summary} → supervisor → … → finalize → END

- The supervisor writes `next_agent` and `route_reason` into state (structured output); edges follow that field.
- Step cap (e.g. 4 worker calls per question) so a confused plan can't loop.
- Each worker runs inside a wrapper that catches exceptions and timeouts, records them in `errors`, and returns
  to the supervisor; the supervisor can retry on the other provider or finish with what it has.

### State (draft)

`messages` (conversation, checkpointed to Firestore), `question`, `next_agent`, `route_reason`,
`agent_outputs` (agent, answer, citations), `citations`, `llm_calls` (node, provider, model, reason, tokens,
latency), `errors`, `steps`.

### Router (rules to be fixed by a bake-off)

Inputs from state: task type (route/classify vs synthesize vs summarize), context size in tokens, whether the
call is latency-critical (supervisor), and provider health (recent errors/timeouts).
Known so far: Haiku 5.5 reaches first token ~2× faster on short tasks (0.5-0.6 s vs 1.0-1.9 s);
both cost $0.10/$0.50 per 1M tokens. Still to measure: answer quality and citation discipline of both models
on real retrieved context, and behaviour on long (whole-paper) inputs.

## Later changes (final design: `docs/architecture.md`)

- **Planning:** the supervisor plans once per question (1-3 ordered steps) instead of choosing after every step.
  Limits: 3 plan steps per question, and 6 model calls and 6 tool calls per worker.
- **Provider fallback:** handled per model call in the router (the same call retried once on the other provider),
  not by the supervisor re-running a worker. A failed worker is recorded and the plan moves on.
- **Database:** the built schema has more columns than planned. `papers` also stores dates, categories, the
  abstract, and chunk and section counts; `sections` stores each heading's first page and chunk count.
- **Routing rules:** set by the bake-off in `notes/step6_bakeoff.md`.
