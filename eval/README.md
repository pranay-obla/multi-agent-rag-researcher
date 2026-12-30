# Evaluation

The scripts, questions and raw results behind the numbers in the main README. My reading of the results is in
[docs/evaluation.md](../docs/evaluation.md).

## The questions

`testset.json` has 28 questions, each with a reference answer and the agents I expected the supervisor to pick. For 22
of them it also lists the chunks the reference answer came from, 34 in total. That makes it possible to check
retrieval without relying on a model as judge.

| IDs | Kind | Example |
|---|---|---|
| R01-R18 | One paper or idea | In ReAct, how is the agent's action space extended, and what does a "thought" do? |
| S01-S02 | Summaries | Summarize the paper "GAIA: a benchmark for General AI Assistants". |
| D01-D03 | Metadata | How many papers in the corpus are tagged with the rag topic? |
| M01-M02 | Two agents | A count from the database plus facts from one paper |
| U01-U03 | No answer in the papers | What success rate does the ReAct paper report on the GAIA benchmark? |

## The scripts

| Script | What it does | What it needs |
|---|---|---|
| `collect.py` | Runs the questions through the app and saves answers, retrieved text, timing and cost | API keys and the index |
| `score.py` | Scores saved runs with RAGAS and writes the summary | Its own virtual environment |
| `smoke.py` | Sends 15 varied prompts to a running copy | A running or deployed app |
| `cold_warm.py` | Measures cold and warm response times | A Cloud Run copy, and about 45 minutes |

Run them from the project root:

```bash
python -m eval.collect --provider routed                 # the app as it normally runs
python -m eval.collect --provider openai                 # everything on gpt-6-luna
FAST_PATHS=0 python -m eval.collect --provider routed    # without the early tool calls
python -m eval.collect --provider routed --only R01,D02  # just these questions

python eval/smoke.py http://localhost:8080
python eval/smoke.py http://localhost:8080 --only greeting,RAG
python eval/cold_warm.py https://YOUR-SERVICE-URL --rounds 3
```

One full collection run costs $0.03 to $0.06 in model calls. Scoring costs extra, and I didn't measure how much.

## Scoring

```bash
python3.13 -m venv .venv-eval
.venv-eval/bin/pip install -r eval/requirements-eval.txt
.venv-eval/bin/python eval/score.py
```

RAGAS needs older package versions than the app, so it gets a separate environment. `requirements-eval.lock` lists
every version I used. The scorer keeps earlier scores and only computes missing ones.

| Metric | Question it answers |
|---|---|
| Faithfulness | Does the retrieved text support what the answer says? |
| Answer relevancy | Does the answer address the question? |
| Context precision | Did the useful passages come first? |
| Context recall | Did retrieval find what the reference answer needs? |
| Factual recall | How many of the reference answer's facts made it into the answer? |

The three unanswerable questions are scored only on whether the system declined.

## The results

| Path | Contents |
|---|---|
| `runs/*.jsonl` | Raw runs, one line per question, for all four setups |
| `results/summary.md` | All scores, latency and cost in tables |
| `results/*_scores.jsonl` | Scores for each question |
| `results/smoke_runs.jsonl` | Every live check, with full answers |
| `latency/cloud_run.jsonl` | Cold and warm timings from Cloud Run |

RAGAS scores table-style answers badly. A correct count shown as a table with its SQL got a faithfulness score of
0.11, and I checked by hand that its numbers matched the database.
