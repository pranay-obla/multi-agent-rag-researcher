# Source code

| Folder | What it does |
|---|---|
| [`agents/`](agents/) | The supervisor graph, the three agents, the model router and the prompts |
| [`api/`](api/) | The FastAPI app and the event stream |
| [`tools/`](tools/) | What the agents can call: paper search, SQL, web search |
| [`rag/`](rag/) | Turns PDFs into chunks, embeds them, and searches them |
| [`data/`](data/) | Builds the SQLite metadata database |

## Following a question through the code

1. `api/app.py` receives `POST /api/chat`. It rejects a second question for a session that is still answering.
2. `api/streaming.py` runs the graph and turns what happens into Server-Sent Events. It forwards only the text of the
   answer and holds back the supervisor's plan and other intermediate text.
3. `agents/graph.py` has the supervisor. It makes the plan, picks the next agent, and merges the results at the end.
4. `agents/workers.py` runs an agent. It makes the obvious first tool call early, applies the time and call limits,
   catches failures, and checks the citations in the answer.
5. `agents/router.py` picks a provider for every model call and retries on the other one if the call fails.
6. The files in `tools/` do the actual work and return JSON.

## agents

- `graph.py`: the graph, its state, and the final merge.
- `workers.py`: the agent loops, early tool calls, citation extraction and error handling.
- `router.py`: the routing rules, fallback, and a 60-second memory of which provider failed.
- `models.py`: model clients, prices and cost calculation.
- `prompts.py`: every prompt in the project.
- `tracing.py`: collects the events shown in the trace panel.

## api

- `app.py`: the HTTP routes, startup, the choice of conversation storage, and a log filter that hides the Tavily key.
- `streaming.py`: the event stream, timing and the final summary event. Closing the connection cancels the run.

## tools

- `corpus_tools.py`: `search_papers` and `get_paper`. It accepts arXiv IDs, full titles and short names such as
  "Self-RAG".
- `sql_tools.py`: `run_sql` and `describe_schema`, with the read-only guards.
- `tavily_mcp.py`: connects to Tavily's Remote MCP server, trims its results, and turns failures hidden inside normal
  results into real errors.

## rag

- `chunking.py`: PDF text extraction, heading detection and splitting. Most of the code deals with the many ways
  papers format their headings.
- `ingest.py`: embeds the chunks and writes the Chroma index.
- `retriever.py`: searches the index and builds the citation strings.
