# Multi-Agent RAG Researcher

Ask a question about LLM agent research and get an answer that cites the paper, section and page it came from.

The system covers 94 arXiv papers on reasoning, tool use, RAG, multi-agent systems, memory, planning, benchmarks,
coding agents, surveys and safety. A LangGraph supervisor reads each question, writes a short plan, and sends each
step to one of three agents. One searches the full text of the papers, one queries their metadata with SQL, and one
reads and summarizes whole papers. Two of them can also search the live web, for anything newer than the papers.

Answers stream to a plain HTML and JavaScript page. Next to each answer you can see the plan, which model handled
each step and why, every tool call, and the passages behind the citations.

![Python 3.13](https://img.shields.io/badge/python-3.13-blue)
![LangGraph](https://img.shields.io/badge/orchestration-LangGraph-1c3c3c)
![FastAPI](https://img.shields.io/badge/API-FastAPI-009688)
![Chroma](https://img.shields.io/badge/vector%20store-Chroma-orange)
![Cloud Run](https://img.shields.io/badge/deploy-Cloud%20Run-4285F4)

## Contents

- [What you can ask](#what-you-can-ask)
- [How it works](#how-it-works)
- [Results](#results)
- [Run it from scratch](#run-it-from-scratch)
- [Deploy your own copy](#deploy-your-own-copy)
- [Configuration](#configuration)
- [API](#api)
- [Reproduce the evaluation](#reproduce-the-evaluation)
- [Project layout](#project-layout)
- [Limitations](#limitations)

## What you can ask

| Agent | Tools | Example question |
|---|---|---|
| Research | `search_papers` (semantic search over the full text), `tavily_search` (live web, over MCP) | How does Self-RAG decide when to retrieve? |
| Data | `describe_schema`, `run_sql` (read-only SQLite) | How many papers in the corpus were first published on arXiv in each year? |
| Summary | `get_paper` (a whole paper or one section), `tavily_search`, `tavily_extract` | Summarize the paper "Agentless: Demystifying LLM-based Software Engineering Agents" |

Some questions need more than one agent. "How many safety papers are in the corpus, and what attack types does
InjecAgent test?" goes to Data for the count and to Research for the explanation, and a final step merges the two
results. Follow-ups such as "Summarize the second one" work because the supervisor sees the last three exchanges.

## How it works

```mermaid
flowchart LR
    browser["Chat page<br/>(vanilla JS)"] -- "POST /api/chat, answer streamed back as SSE" --> api["FastAPI"]
    api --> sup["LangGraph supervisor<br/>(plans 1-3 steps)"]
    sup --> research["Research agent"]
    sup --> data["Data agent"]
    sup --> summary["Summary agent"]
    research --> sup
    data --> sup
    summary --> sup
    sup --> fin["finalize<br/>(merge, citations)"]
    research -.-> chroma[("Chroma index<br/>2,701 chunks")]
    summary -.-> chroma
    data -.-> sqlite[("SQLite<br/>paper metadata")]
    research -.-> tavily["Tavily Remote MCP<br/>(one shared tool)"]
    summary -.-> tavily
    sup -. "routed model calls" .-> llms["OpenAI gpt-6-luna /<br/>Anthropic Claude Haiku 5.5"]
```

### Planning and failure handling

The supervisor makes one planning call per question and gets back one to three steps. Each step runs one agent, and
every agent returns to the supervisor when it finishes, including when it fails. If an agent crashes, hits its step
limit or runs past 90 seconds, that step is marked as failed and the answer says which part is missing. If both model
providers are down during planning, a keyword rule picks an agent so the question still gets an attempt.

### Routing between two model providers

Every model call goes through a small rule-based router. The rules came from running both models on the same agent
tasks and comparing the results.

| Call | Model | Reason |
|---|---|---|
| Planning, writing SQL | Claude Haiku 5.5 | Both models were equally accurate, and Haiku was faster to the first token |
| Research answers and merging, prompts up to 8K tokens | Claude Haiku 5.5 | More detail and more citations at the same level of grounding |
| Research answers and merging, longer prompts | gpt-6-luna | Haiku counts about 1.6 times as many tokens for the same text |
| Paper summaries | gpt-6-luna | It copied section headings exactly in 26 of 26 references; Haiku did in 7 of 39 |

When a call fails, the router retries it once on the other provider and avoids the failed one for 60 seconds. The
page shows the rule and the reason for each call.

### Retrieval

PDFs are parsed with PyMuPDF. Font sizes and numbering are used to find section headings, and everything after the
references is dropped. The text is split inside sections into chunks of about 512 tokens with 75 tokens of overlap,
and each chunk keeps its paper, section and page numbers.

The text that gets embedded starts with the paper title and section name. In 12 spot checks, that put the right paper
first every time, compared with 10 of 12 for the chunk text alone. Embeddings come from OpenAI
`text-embedding-3-small` and live in an embedded Chroma index, so there is no database server to run.

Citations look like `[arXiv:2401.15884, 4.2 Retrieval Evaluator, p.4]`. After an answer is written, the code checks
that each cited paper or URL was retrieved during that question and flags any that weren't. Citations copied from
search results also link to the exact chunk, which you can open on the page.

### Live web search over MCP

Web search uses Tavily's Remote MCP server. The app connects once at startup and gives the same tool object to the
Research and Summary agents. If the server can't be reached, the app still starts and answers from the papers.

### Faster first words

An agent's first model call usually does nothing except pick the obvious tool, so the app runs that tool beforehand.
Together with shorter replies between steps, this cut the median wait for the first word of an answer from 6.1 to
4.3 seconds and the cost by 23%, with the same answer quality.

There is much more detail in [docs/architecture.md](docs/architecture.md).

## Results

I wrote 28 test questions, reviewed them by hand, and scored the answers with RAGAS 0.4.3 using Claude Haiku 5.5 as
the judge. The corpus can answer 25 of them. The other three have no answer in the papers, and the system declined
all three.

| Faithfulness | Answer relevancy | Context precision | Context recall | Factual recall |
|---|---|---|---|---|
| 0.93 | 0.81 | 0.88 | 0.93 | 0.70 |

Factual recall is the weak spot: answers are well grounded, but they contain about 70% of the facts in the reference
answers. Haiku is also one of the models being tested, so some judge bias is possible.

| Measurement | Value |
|---|---|
| Model cost per question | about $0.0017 |
| Median time to first token, local | 4.3 s |
| Median time to first token, Cloud Run, warm | 6.4 s |
| Median time to first token, Cloud Run, cold start | 51.5 s |

I also ran the whole test set on each model alone. Using only gpt-6-luna was 43% cheaper, but its research answers
were about half as long, with fewer citations, so I kept the routing. The full comparison is in
[docs/evaluation.md](docs/evaluation.md), and the cost breakdown is in [docs/cost_analysis.md](docs/cost_analysis.md).

## Run it from scratch

There is no hosted demo. You run it with your own API keys, and a question costs well under a cent.

### 1. Get the prerequisites

You need Python 3.13 and three API keys:

| Service | Used for | Where to get a key |
|---|---|---|
| OpenAI | gpt-6-luna and the embeddings | [platform.openai.com](https://platform.openai.com) |
| Anthropic | Claude Haiku 5.5 | [console.anthropic.com](https://console.anthropic.com) |
| Tavily | live web search (free plan: 1,000 credits a month) | [tavily.com](https://tavily.com) |

Both models were priced at $0.10 per million input tokens and $0.50 per million output tokens when I checked on
2026-10-19. Check the current prices before running anything large.

### 2. Install

```bash
git clone https://github.com/pranay-obla/multi-agent-rag-researcher.git
cd multi-agent-rag-researcher
python3.13 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
```

### 3. Add your keys

```bash
cp .env.example .env
```

Open `.env` and fill in `OPENAI_API_KEY`, `ANTHROPIC_API_KEY` and `TAVILY_API_KEY`. The other defaults work for a
local run. Git ignores `.env`, so your keys stay on your machine.

### 4. Build the search index

The repository includes the processed chunks (`data/chunks.jsonl`) and the metadata database (`data/papers.db`). You
only need to embed the chunks, which takes under a minute and costs about $0.02:

```bash
python -m src.rag.ingest
```

<details>
<summary>Rebuild the corpus from the original PDFs instead (about 25 minutes)</summary>

```bash
python scripts/verify_papers.py     # check every arXiv ID and title
python scripts/download_pdfs.py     # 357 MB, with 3 s between requests as arXiv asks
python -m src.rag.chunking          # writes data/chunks.jsonl
python -m src.rag.ingest            # writes chroma_index/
python -m src.data.build_db         # writes data/papers.db
```

`data/pdf_versions.csv` records the arXiv version and SHA-256 of every PDF. The download script fetches those exact
versions and reports any file whose checksum differs.

</details>

### 5. Start the app

```bash
python main.py
```

Open http://localhost:8080 and ask something. The first question in the table above is a good start.

### 6. Run the tests

```bash
python -m pytest -m "not network"   # offline, no API calls
python -m pytest                    # also calls OpenAI and Tavily
```

The offline tests replace the models with scripted ones and inject provider outages, broken tools, agent crashes and
timeouts.

## Deploy your own copy

You need a Google Cloud project with billing enabled and the `gcloud` CLI. Build the index first, because it ships
inside the container. Then log in, set `GCP_PROJECT_ID` in `.env`, and run:

```bash
gcloud auth login
./scripts/gcp_setup.sh      # once: APIs, image repository, Firestore, service account, secrets
./deploy.sh                 # builds the image, deploys it, prints the URL
```

Your keys go into Secret Manager and never into the image. Conversations are stored in Firestore, so they survive
restarts and new versions. The service scales to zero when nobody is using it, so an idle copy costs next to nothing,
but the first visit after a quiet period takes 40 to 60 seconds.

> [!WARNING]
> `deploy.sh` makes the service public, and anyone with the URL can spend your API credit. To require a Google
> sign-in, replace `--allow-unauthenticated` with `--no-allow-unauthenticated` in `deploy.sh`.

## Configuration

These are the settings you are most likely to change. `.env.example` lists all of them.

| Variable | Default | What it does |
|---|---|---|
| `OPENAI_MODEL` | `gpt-6-luna` | OpenAI model |
| `ANTHROPIC_MODEL` | `claude-haiku-5-5` | Anthropic model |
| `STATE_BACKEND` | `memory` | Where conversations are kept: `memory` or `firestore` |
| `FAST_PATHS` | `1` | Set to `0` to turn off the early tool calls and short replies between steps |
| `CHROMA_PERSIST_DIR` | `chroma_index` | Location of the search index |
| `CLOUD_RUN_SERVICE` | `agent-papers` | Service name used by the deploy scripts |

## API

| Endpoint | Purpose |
|---|---|
| `POST /api/chat` | Takes `{"query": "...", "session_id": "..."}` and streams the answer as Server-Sent Events |
| `GET /api/history?session_id=...` | Earlier messages in a conversation |
| `POST /api/reset` | Deletes a conversation |
| `GET /api/health` | Index size, model names, web search status |

The stream has five event types: `token`, `trace`, `citation`, `error` and `done`. To watch one from a terminal:

```bash
curl -N -X POST http://localhost:8080/api/chat \
  -H "Content-Type: application/json" \
  -d '{"query": "How does Self-RAG decide when to retrieve?", "session_id": "demo"}'
```

## Reproduce the evaluation

```bash
python -m eval.collect --provider routed      # also: --provider openai, --provider anthropic
python3.13 -m venv .venv-eval
.venv-eval/bin/pip install -r eval/requirements-eval.txt
.venv-eval/bin/python eval/score.py
```

Scoring has its own virtual environment because RAGAS needs older versions of some packages. My runs and scores are
already in `eval/runs/` and `eval/results/`, and the scorer only fills in what is missing.

## Project layout

```
main.py          entry point
src/agents/      supervisor graph, agents, model router, prompts
src/api/         FastAPI app and the event stream
src/tools/       paper search, read-only SQL, Tavily MCP client
src/rag/         PDF chunking, embedding, retrieval
src/data/        builds the metadata database
static/          the chat page
data/            paper list, PDF versions, chunks, metadata database
eval/            test questions, runs, scores, latency and live checks
scripts/         paper checks, PDF download, Google Cloud setup
tests/           unit and failure tests
docs/            architecture, evaluation, costs, frontend
notes/           dated notes from each stage of the build
```

The [notes](notes/) record what I tried along the way, including the parts that didn't work.

## Limitations

- The corpus is fixed at 94 papers. Questions about other papers depend on web search.
- Text inside some PDF figures comes out garbled, so a few chunks have noise around figure captions.
- Citation checks work per paper. They confirm that the paper was retrieved, but they don't prove that the cited
  section supports the sentence.
- Tavily development keys are rate limited. When a search is refused, the page shows the failed call and the agent
  works with whatever else it found.

## Credits

Built with LangGraph, LangChain, Chroma, FastAPI, RAGAS and langchain-mcp-adapters. Conversation storage uses the
community package `langgraph-checkpoint-firestore`.

## License

The code is released under the [MIT License](LICENSE). The paper text in `data/` and `notes/` comes from arXiv and
belongs to its authors, so the MIT License doesn't cover it.
