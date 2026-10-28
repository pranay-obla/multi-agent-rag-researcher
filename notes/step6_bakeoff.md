# Step 6: Tools and model bake-off (2026-10-19)

## Tools (all tested alone: `python -m pytest`, 35 tests; `-m "not network"` runs the 30 offline ones)

| Tool | Module | Used by | Notes |
|---|---|---|---|
| `describe_schema`, `run_sql` | `src/tools/sql_tools.py` | Data | `data/papers.db` (built by `src/data/build_db.py`: 94 papers, 791 authors, 927 paper-author links, 1,503 sections). Read-only connection + `PRAGMA query_only`, single SELECT/WITH, SQLite authorizer (reads only), 2 s limit, 50-row cap. |
| `search_papers` | `src/tools/corpus_tools.py` | Research | Top-k over the header Chroma collection; optional `arxiv_id` filter; citation strings. |
| `get_paper` | `src/tools/corpus_tools.py` | Summary | ID or name ("ReAct", "swe bench", "tau-bench"); section filter; chunk overlap removed; cut at 12K tokens with outline; suggestions for ambiguous names. |
| `tavily_search`, `tavily_extract` | `src/tools/tavily_mcp.py` | Research + Summary (shared) | One Remote MCP client (Streamable HTTP, key as `?tavilyApiKey=`); results compacted (5 results max, 1.5K chars per snippet, 8K per page); errors redacted. |

Bugs found by testing the tools alone:
1. Tavily returns failures such as a bad key (HTTP 401) inside a normal tool result (`{"error": ...}`), not as an MCP
   error; the first version reported them as "no results". Now raised as a tool error.
2. Tavily's `tools/list` succeeds with an invalid key, so a bad key only shows up on the first tool call.
3. `redact()` missed the URL-encoded (`quote_plus`) form of the key that `urlencode` puts in the endpoint URL.
4. `get_paper` name lookup went through `run_query`'s 50-row cap and only saw 50 of 94 titles.
5. LangChain streaming: with Haiku's adaptive thinking, merged chunks mix plain strings and content blocks.

## Bake-off: gpt-6-luna vs claude-haiku-5-5 (`notes/bakeoff.py`)

Same prompts (`src/agents/prompts.py`) and identical tool outputs for both models; 56 calls, $0.022 total.
Settings: research/summary/data at each model's default effort; routing at the fast setting
(luna `reasoning_effort=none`, Haiku `effort=low`).

| Task | Model | Median TTFT | Median total | Avg output tokens | Cost / call | Quality |
|---|---|---|---|---|---|---|
| Routing (12) | gpt-6-luna | 0.83 s | 1.06 s | 25 | $0.00003 | 12/12 correct |
| | claude-haiku-5-5 | **0.57 s** | **0.80 s** | 52 | $0.00005 | 12/12 correct |
| SQL (5) | gpt-6-luna | 1.05 s | 1.42 s | 69 | $0.00009 | 5/5 correct |
| | claude-haiku-5-5 | **0.64 s** | **0.86 s** | 55 | $0.00013 | 5/5 correct |
| Research (8) | gpt-6-luna | 2.89 s | **4.54 s** | 418 | **$0.00040** | 28 citations, 0 invalid; avg 121 words |
| | claude-haiku-5-5 | 2.61 s | 5.28 s | 1,068 | $0.00083 | 51 citations, 0 invalid; avg 236 words |
| Summary (3) | gpt-6-luna | 3.15 s | 8.25 s | 752 | **$0.00125** | 26/26 section refs exact headings |
| | claude-haiku-5-5 | **2.41 s** | **6.44 s** | 1,443 | $0.00204 | 7/39 exact headings ("Section 3.3", "Introduction"); 38/39 refer to a real section |

Other findings:
- **Neither model fabricated sources.** Every research citation pointed to a passage it was given; in summaries
  every reference but one named a real section. (The first scoring flagged 29 Haiku and 3 luna summary citations
  as invalid; reading them showed format deviations ("Section 3.3", several sections in one bracket), not invented sections.)
- **Both declined the unanswerable question** (OpenAI DevDay 2026) and said what source was missing.
- **Tokenizer gap:** for identical prompts Haiku counts 1.45-1.83× more input tokens (median 1.57× on research
  context, 1.50× on whole papers). At the same $/token, Haiku costs about 2× per call, and its price doubles past
  100K prompt tokens.
- **Answer style:** Haiku cites per claim and adds detail (named the ISREL/ISSUP/ISUSE critique tokens and an
  ablation result for Self-RAG; went 31 words over the ~250-word limit); luna is accurate and tighter, citing at
  paragraph ends.

## Proposed routing rules (to confirm)

| Call | Route to | Dimension | Evidence |
|---|---|---|---|
| Supervisor routing | claude-haiku-5-5, effort low | latency | 0.57 s vs 0.83 s TTFT, both 12/12 |
| Data agent SQL | claude-haiku-5-5 | latency | 0.64 s vs 1.05 s TTFT, both 5/5 |
| Research answer, context ≤ 8K tokens | claude-haiku-5-5 | capability | per-claim citations, more detail, 0 invalid citations |
| Research answer, context > 8K tokens (many passages / web pages) | gpt-6-luna | cost | ~1.6× fewer tokens for the same text |
| Summary of a paper or section | gpt-6-luna | capability + cost | copies section headings exactly (26/26 vs 7/39); 1.5× fewer input tokens |
| Any call whose provider just failed or timed out | the other provider | availability | keeps the graph answering |

The router reads task type, context size (tokens) and provider health from state and records
`{provider, model, rule, reason}` for every call in the trace.

## Later changes

- **Approval:** the proposed rules were approved on 2026-10-19.
- **Merge call:** the call that combines a multi-step answer follows the same split (`synthesis-detail` for prompts
  up to 8K tokens on Haiku, `synthesis-long-context` above on gpt-6-luna).
- **Fallback rules:** named `fallback-error` and `fallback-unhealthy`.
- **Evaluation re-check** (28 questions, every call forced onto one provider; `docs/evaluation.md` §7): Haiku stays
  for planning (27/28 plans as expected vs 23/28) and for SQL (1.95 s vs 3.46 s). gpt-6-luna would answer research
  steps faster and at half the cost, but with about half the words, 30% fewer citations and slightly lower factual
  recall, so research stays on Haiku.
- **Reason text:** the reason shown for short research or merge calls now also says when gpt-6-luna takes over.
