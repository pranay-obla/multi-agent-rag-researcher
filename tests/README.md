# Tests

```bash
python -m pytest -m "not network"   # 73 tests, no API calls
python -m pytest                    # all 79; the other 6 call OpenAI and Tavily
```

The offline tests use a scripted model from `fakes.py`. It returns prepared replies in order, and it can also raise
errors or stall. That makes failures easy to reproduce: a provider that is down, a tool that throws, an agent that
never stops calling tools.

| File | What it covers |
|---|---|
| `test_graph.py` | Planning, routing, fallback, early tool calls, citations, follow-ups, and what happens when each part fails |
| `test_api.py` | The event stream, invalid requests, busy sessions, history and reset |
| `test_corpus_tools.py` | Paper search, finding papers by name, section selection |
| `test_sql_tools.py` | Allowed queries, blocked queries, row and time limits |
| `test_tavily_mcp.py` | Result trimming, error detection, hiding the API key |
| `test_logging.py` | The API key never reaches the logs |
| `test_concurrency.py` | Opening the index from several threads at once |
| `test_eval_collect.py` | The evaluation helpers |

Several of these exist because of a real bug. `test_concurrency.py` starts a fresh Python process because Chroma
crashed when several searches opened the index at the same moment after a cold start.

Some offline tests read `chroma_index/` and `data/papers.db`, so build the index before running them.
