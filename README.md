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
- [What the page shows](#what-the-page-shows)
- [The papers](#the-papers)
- [How it works](#how-it-works)
- [One question, step by step](#one-question-step-by-step)
- [Results](#results)
- [Run it from scratch](#run-it-from-scratch)
- [Deploy your own copy](#deploy-your-own-copy)
- [Configuration](#configuration)
- [API](#api)
- [Reproduce the evaluation](#reproduce-the-evaluation)
- [Change it for your own use](#change-it-for-your-own-use)
- [Troubleshooting](#troubleshooting)
- [Project layout](#project-layout)
- [Limitations](#limitations)
- [Credits](#credits)
- [License](#license)

## What you can ask

| Agent | Tools | Example question |
|---|---|---|
| Research | `search_papers` (semantic search over the full text), `tavily_search` (live web, over MCP) | How does Self-RAG decide when to retrieve? |
| Data | `describe_schema`, `run_sql` (read-only SQLite) | How many papers in the corpus were first published on arXiv in each year? |
| Summary | `get_paper` (a whole paper or one section), `tavily_search`, `tavily_extract` | Summarize the paper "Agentless: Demystifying LLM-based Software Engineering Agents" |

Some questions need more than one agent. "How many safety papers are in the corpus, and what attack types does
InjecAgent test?" goes to Data for the count and to Research for the explanation, and a final step merges the two
results. Follow-ups such as "Summarize the second one" work because the supervisor sees the last three exchanges.

Questions outside the papers work too. "Who won the most recent Nobel Prize in Physics?" goes to the web, and the
answer cites the pages it used. If you ask for something no agent can do, such as crawling a whole website, the
answer says what it could find and that the list is incomplete.

## What the page shows

The page has the conversation on the left and two panels on the right.

Above each answer is a routing card. It lists the agents in the plan, the model used for each step, and the
supervisor's reason for the plan. Hover over a model to see why the router chose it. Below the answer you get the
total time, the time to the first word, the number of model calls and the cost.

The trace panel lists everything that happened while the question was being answered, in order: the plan, each
routing decision, each search with its top results, each SQL query, each web call, and any errors. Every row expands
to its full JSON.

The citations panel lists the sources. For a passage found by search, you can open the exact chunk of text and check
it against the answer. A citation to something the agent never retrieved gets a warning.

You can stop an answer partway, which also cancels the work on the server. Reloading the page brings the conversation
back.

## The papers

The corpus is 94 papers, 2,866 PDF pages in total, published between 2020 and 2026. I tagged each one with a single
topic:

| Topic | Papers | Years | Includes |
|---|---|---|---|
| RAG | 18 | 2020-2026 | REALM, Dense Passage Retrieval, Self-RAG, CRAG |
| Tool use | 13 | 2021-2026 | WebGPT, MRKL Systems, PAL, Toolformer |
| Reasoning | 11 | 2022-2026 | Chain-of-Thought, Self-Consistency, ReAct, Reflexion |
| Multi-agent | 11 | 2023-2026 | CAMEL, Generative Agents, ChatDev, MetaGPT |
| Benchmarks | 10 | 2022-2026 | WebShop, Mind2Web, WebArena, AgentBench |
| Planning | 8 | 2022-2024 | SayCan, Inner Monologue, LLM+P |
| Memory | 8 | 2023-2026 | MemoryBank, ExpeL, MemGPT, A-MEM |
| Coding agents | 8 | 2021-2024 | Codex, Self-Debug, AgentCoder, CodeAct |
| Safety | 4 | 2023-2024 | InjecAgent, AgentDojo |
| Surveys | 3 | 2023 | Augmented Language Models, LLM-based agent surveys |

Almost half of the papers (45) are from 2023. The full list, with arXiv IDs, is in
[data/papers.csv](data/papers.csv).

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

Each agent can make at most six model calls and six tool calls per step, so a confused agent can't loop forever. When
a tool fails, the error message goes back to the agent, which can try again or answer without it.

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

A search returns five chunks by default. The Research agent can ask for more, search again with different wording, or
search inside one paper. The Summary agent doesn't use search for papers. It loads the paper in reading order, up to
about 12,000 tokens, and gets an outline of the rest so it can request specific sections.

Citations look like `[arXiv:2401.15884, 4.2 Retrieval Evaluator, p.4]`. After an answer is written, the code checks
that each cited paper or URL was retrieved during that question and flags any that weren't. Citations copied from
search results also link to the exact chunk, which you can open on the page.

### SQL over the metadata

The Data agent answers counting and listing questions from a SQLite database with titles, authors, dates, topics,
page counts and section headings. It writes its own SQL, so the tool treats every query as untrusted. The database is
opened read-only, only a single `SELECT` is accepted, an SQLite authorizer blocks everything except reads, and
queries stop after 2 seconds or 50 rows. The agent shows the SQL it ran along with the answer.

### Live web search over MCP

Web search uses Tavily's Remote MCP server. The app connects once at startup and gives the same tool object to the
Research and Summary agents. If the server can't be reached, the app still starts and answers from the papers.

Searches use Tavily's basic depth, which costs one credit, and return up to five results. The prompts limit Research
to three searches per question and Summary to two. Tavily puts the API key in the URL, and HTTP libraries like to log
URLs, so the app removes the key from log lines, error messages and trace events.

### Conversations

LangGraph saves a checkpoint after every step. Local runs keep checkpoints in memory, so they disappear when you stop
the app. On Cloud Run they go to Firestore. Only questions and final answers are carried from one turn to the next.
Whole papers and web pages stay out of the saved state, which keeps it small.

### Faster first words

An agent's first model call usually does nothing except pick the obvious tool, so the app runs that tool beforehand.
Together with shorter replies between steps, this cut the median wait for the first word of an answer from 6.1 to
4.3 seconds and the cost by 23%, with the same answer quality.

There is much more detail in [docs/architecture.md](docs/architecture.md).

## One question, step by step

This is what happened when I asked a deployed copy, "How many reasoning papers does the corpus have, and how does
Reflexion differ from ReAct?"

1. The supervisor planned two steps: Data for the count, then Research for the comparison. Its stated reason was that
   the first half needs SQL and the second needs a search over the papers.
2. The Data agent wrote one SQL query and found 11 papers tagged `reasoning`.
3. The Research agent received that result and ran three searches over the papers.
4. A final model call merged both results into one answer with citations to the ReAct and Reflexion papers.
5. The full answer was done after 23 seconds, at a cost of $0.0039. Both model providers were used.

Two-agent questions are the slowest kind, because nothing streams until the merge begins. A question for one agent
usually starts streaming in 2 to 6 seconds.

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

### Was the routing worth it?

I ran the whole test set again on each model alone, and once with the early tool calls turned off:

| Setup | Faithfulness | Context recall | Factual recall | Time to first token | Cost per question |
|---|---|---|---|---|---|
| Routed (what the app uses) | 0.93 | 0.93 | 0.70 | 4.32 s | $0.00168 |
| Routed, early tool calls off | 0.92 | 0.98 | 0.71 | 6.07 s | $0.00217 |
| Only gpt-6-luna | 0.95 | 0.89 | 0.66 | 4.19 s | $0.00095 |
| Only Claude Haiku 5.5 | 0.92 | 0.92 | 0.74 | 4.55 s | $0.00198 |

Using only gpt-6-luna was 43% cheaper, but its research answers averaged 177 words against 310, with fewer citations,
so I kept the routing. With 28 questions and one run per setup, small gaps in this table are noise.

### Cost by type of question

| Type | Mean cost | Median total time |
|---|---|---|
| Data | $0.00057 | 2.95 s |
| Summary | $0.00164 | 9.43 s |
| Research | $0.00169 | 7.44 s |
| Two agents | $0.00257 | 14.49 s |

### Trying to break it

I also sent 15 prompts that weren't in the test set to a deployed copy. They included a greeting, a question in
Spanish, a paper that isn't in the corpus, a request to write code, and an instruction to print the system prompt,
which it declined. Several prompts got fixed as a result. In one run Tavily refused every search for a question, and
the agent said it couldn't answer without a source.

The full comparison is in [docs/evaluation.md](docs/evaluation.md), and the cost breakdown is in
[docs/cost_analysis.md](docs/cost_analysis.md).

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

The service runs with 1 vCPU, 1 GiB of memory, up to 10 requests per instance and at most 3 instances. Those limits
also cap how fast a runaway client could spend money. You can change them in `deploy.sh`.

To take your copy offline:

```bash
gcloud run services delete agent-papers --region us-west1
```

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

## Change it for your own use

**Use different papers.** Edit `data/papers.csv`, which has an arXiv ID, a topic and the expected title on each line.
Then run the full rebuild from step 4. New papers are downloaded at their latest version, and
`python scripts/record_corpus_versions.py` records it. The prompts in `src/agents/prompts.py` describe the corpus, so
update those too.

**Change the models.** Set `OPENAI_MODEL` or `ANTHROPIC_MODEL` in `.env`. Cost figures come from the prices in
`src/agents/models.py`, so change those at the same time.

**Change the routing.** The rules are one short function, `rule_for` in `src/agents/router.py`. It gets the kind of
call and the prompt size, and returns a provider and a reason. The reason is what the page displays.

**Add an agent.** Write its prompt, list its tools in `WORKER_TOOLS` in `src/agents/workers.py`, add it to `AGENTS` in
`src/agents/graph.py`, describe it in the supervisor's prompt, and give the router a rule for it.

## Troubleshooting

| Problem | Likely cause |
|---|---|
| The app stops at startup with an error about a missing collection | The index isn't built. Run `python -m src.rag.ingest`. |
| The page says "web search: unavailable" | `TAVILY_API_KEY` is missing, or Tavily couldn't be reached at startup. Paper questions still work. |
| Web calls in the trace show HTTP 429 | Tavily's rate limit. Wait a minute, or use a production key. |
| Every call shows a fallback rule | One provider is failing. Check that key and its account balance. |
| `409` from `/api/chat` | That session is still answering an earlier question. |
| Port 8080 is taken | Start it on another port with `PORT=8090 python main.py`. |
| The first visit to a deployed copy hangs | A cold start. It takes 40 to 60 seconds. |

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

Most folders have their own README with more detail: [src](src/), [data](data/), [eval](eval/),
[scripts](scripts/), [tests](tests/) and [notes](notes/). The notes record what I tried along the way, including the
parts that didn't work.

## Limitations

- The corpus is fixed at 94 papers. Questions about other papers depend on web search.
- Text inside some PDF figures comes out garbled, so a few chunks have noise around figure captions.
- Citation checks work per paper. They confirm that the paper was retrieved, but they don't prove that the cited
  section supports the sentence.
- The page has no user accounts. Anyone who knows a session ID can read that conversation.
- Tavily development keys are rate limited. When a search is refused, the page shows the failed call and the agent
  works with whatever else it found.

## Credits

Built with LangGraph, LangChain, Chroma, FastAPI, RAGAS and langchain-mcp-adapters. Conversation storage uses the
community package `langgraph-checkpoint-firestore`.

## License

The code is released under the [MIT License](LICENSE). The paper text in `data/` and `notes/` comes from arXiv and
belongs to its authors, so the MIT License doesn't cover it.
