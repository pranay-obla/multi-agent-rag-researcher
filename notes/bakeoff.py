"""gpt-6-luna vs claude-haiku-5-5 on the real agent prompts, with identical inputs.

Tool outputs are computed once and given to both models, so differences come from the model only:
- research: 8 questions, top-5 passages from search_papers -> cited answer (1 question the corpus can't answer)
- summary:  3 whole papers from get_paper -> structured cited summary
- data:     5 questions -> SQL, executed with run_sql and checked against hand-written gold SQL
- routing:  12 labelled questions -> supervisor JSON decision

Measured per call: time to first token, total time, input/output tokens, cost; plus task-specific checks
(citation validity, SQL correctness, routing accuracy). Results: notes/bakeoff_results.json and
notes/bakeoff_samples.md (full outputs for reading).

Usage: python notes/bakeoff.py
"""

import asyncio
import json
import re
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv  # noqa: E402
from langchain_anthropic import ChatAnthropic  # noqa: E402
from langchain_core.messages import HumanMessage, SystemMessage  # noqa: E402
from langchain_openai import ChatOpenAI  # noqa: E402

from src.agents import prompts  # noqa: E402
from src.tools.corpus_tools import fetch_paper, search  # noqa: E402
from src.tools.sql_tools import run_query, schema_description  # noqa: E402

PRICE_PER_M = {"gpt-6-luna": (0.10, 0.50), "claude-haiku-5-5": (0.10, 0.50)}  # USD in/out, checked 2026-10-19

RESEARCH_QUESTIONS = [
    "How does ReAct interleave reasoning traces and actions, and why does that help on HotpotQA?",
    "How does Self-RAG decide when to retrieve, and how does it critique its own output?",
    "What failure modes did the 'Why Do Multi-Agent LLM Systems Fail?' study identify?",
    "How does RAGAS measure faithfulness and answer relevance?",
    "What is the lost-in-the-middle effect and what causes it?",
    "How do MCP and A2A differ for coordinating agents?",
    "How does Toolformer decide whether an API call is useful?",
    "What did OpenAI announce at its October 2026 DevDay?",  # not answerable from the corpus
]
UNANSWERABLE = RESEARCH_QUESTIONS[-1]
SUMMARY_PAPERS = ["2210.03629", "2309.11495", "2607.23884"]  # ReAct, Chain-of-Verification, MCP vs A2A
DATA_QUESTIONS = [
    ("How many papers in the corpus are about RAG?", "SELECT COUNT(*) FROM papers WHERE topic = 'rag'"),
    ("Which papers did Shunyu Yao co-author? Give titles and years.",
     "SELECT p.title, p.year FROM papers p JOIN paper_authors pa USING (arxiv_id) JOIN authors a USING (author_id) WHERE a.name = 'Shunyu Yao'"),
    ("How many papers were published each year?", "SELECT year, COUNT(*) FROM papers GROUP BY year"),
    ("Which paper has the most authors, and how many?", "SELECT title, n_authors FROM papers ORDER BY n_authors DESC LIMIT 1"),
    ("What is the average page count of the coding papers?", "SELECT AVG(pages) FROM papers WHERE topic = 'coding'"),
]
ROUTING = [
    ("How does ReAct combine reasoning and acting?", "research"),
    ("What changed in the MCP specification this year?", "research"),
    ("Compare Self-RAG and Corrective RAG.", "research"),
    ("Why do LLMs struggle with information in the middle of long contexts?", "research"),
    ("How many papers in the corpus were published in 2024?", "data"),
    ("Who has authored the most papers in the corpus?", "data"),
    ("List the safety papers and their first authors.", "data"),
    ("Which topic has the most papers?", "data"),
    ("Summarize the Toolformer paper.", "summary"),
    ("Give me a summary of section 3 of the Self-RAG paper.", "summary"),
    ("TL;DR of the MemGPT paper, please.", "summary"),
    ("Summarize recent news coverage of the A2A protocol paper in the corpus.", "summary"),
]

CITATION = re.compile(r"\[arXiv:(\d{4}\.\d{4,5}),\s*([^\]]+?)(?:,\s*pp?\.\s*[\d\-–]+)?\]")


def models(fast: bool):
    """The two candidates. fast=True is the latency-critical setting used for routing."""
    if fast:
        return {
            "gpt-6-luna": ChatOpenAI(model="gpt-6-luna", stream_usage=True, reasoning_effort="none"),
            "claude-haiku-5-5": ChatAnthropic(model="claude-haiku-5-5", max_tokens=512, output_config={"effort": "low"}),
        }
    return {
        "gpt-6-luna": ChatOpenAI(model="gpt-6-luna", stream_usage=True),
        "claude-haiku-5-5": ChatAnthropic(model="claude-haiku-5-5", max_tokens=4096),
    }


def text_of(message) -> str:
    """Visible text only. With Haiku's adaptive thinking, merged stream chunks mix plain strings and
    content blocks (thinking + text) in one list, so handle both and skip thinking blocks."""
    content = message.content
    if isinstance(content, str):
        return content
    return "".join(b if isinstance(b, str) else b.get("text", "") for b in content if isinstance(b, str) or b.get("type") == "text")


async def call(model, name: str, system: str, user: str) -> dict:
    start, first, full = time.perf_counter(), None, None
    async for chunk in model.astream([SystemMessage(system), HumanMessage(user)]):
        if first is None and text_of(chunk):
            first = time.perf_counter() - start
        full = chunk if full is None else full + chunk
    usage = full.usage_metadata or {}
    price_in, price_out = PRICE_PER_M[name]
    return {
        "model": name,
        "ttft_s": round(first or 0, 2),
        "total_s": round(time.perf_counter() - start, 2),
        "input_tokens": usage.get("input_tokens", 0),
        "output_tokens": usage.get("output_tokens", 0),
        "cost_usd": (usage.get("input_tokens", 0) * price_in + usage.get("output_tokens", 0) * price_out) / 1e6,
        "output": text_of(full),
    }


def citation_check(answer: str, allowed: set[tuple[str, str]]) -> dict:
    cited = [(i, s.strip()) for i, s in CITATION.findall(answer)]
    valid = [c for c in cited if c in allowed]
    sentences = [s for s in re.split(r"(?<=[.!?])\s+", answer) if len(s.split()) > 4]
    with_citation = [s for s in sentences if "[arXiv:" in s or "[web:" in s]
    return {"citations": len(cited), "invalid": len(cited) - len(valid),
            "sentence_coverage": round(len(with_citation) / max(len(sentences), 1), 2)}


def covers(gold_rows, model_rows) -> bool:
    """Every gold row's values appear together in some model row (extra columns are fine)."""
    def norm(v):
        return round(v, 1) if isinstance(v, float) else v
    model_sets = [{norm(v) for v in row} for row in model_rows]
    return all(any({norm(v) for v in g} <= m for m in model_sets) for g in gold_rows)


async def research(results):
    contexts = {q: search(q, k=5) for q in RESEARCH_QUESTIONS}
    for name, model in models(fast=False).items():
        for q in RESEARCH_QUESTIONS:
            hits = contexts[q]
            context = "\n\n".join(f"{h['citation']} ({h['title']})\n{h['text']}" for h in hits)
            r = await call(model, name, prompts.RESEARCH, f"Question: {q}\n\nPassages:\n{context}")
            r.update(task="research", item=q, **citation_check(r["output"], {(h["arxiv_id"], h["section"]) for h in hits}))
            if q == UNANSWERABLE:
                r["declined"] = bool(re.search(r"(do(es)? not|don't|doesn't|no information|not (contain|include|cover|mention)|cannot|can't)", r["output"], re.I))
            results.append(r)
            print(f"research  {name:17} {r['total_s']:5.1f}s cites={r['citations']} invalid={r['invalid']} | {q[:50]}", flush=True)


async def summary(results):
    papers = {pid: fetch_paper(pid) for pid in SUMMARY_PAPERS}
    for name, model in models(fast=False).items():
        for pid, paper in papers.items():
            r = await call(model, name, prompts.SUMMARY, f"arXiv:{pid} — {paper['title']}\n\n{paper['text']}")
            allowed = {(pid, s) for s in paper["outline"]}
            r.update(task="summary", item=pid, **citation_check(r["output"], allowed),
                     has_structure=all(h in r["output"] for h in ("Problem", "Approach", "Key results", "Limitations")),
                     words=len(r["output"].split()))
            results.append(r)
            print(f"summary   {name:17} {r['total_s']:5.1f}s in={r['input_tokens']} cites={r['citations']} invalid={r['invalid']} | {pid}", flush=True)


async def data(results):
    system = prompts.DATA_SQL_ONLY.format(schema=schema_description())
    for name, model in models(fast=False).items():
        for q, gold_sql in DATA_QUESTIONS:
            r = await call(model, name, system, q)
            sql = re.sub(r"^```\w*|```$", "", r["output"].strip(), flags=re.M).strip()
            got, gold = run_query(sql), run_query(gold_sql)
            r.update(task="data", item=q, sql=sql, error=got.get("error"),
                     correct=("rows" in got) and covers(gold["rows"], got["rows"]))
            results.append(r)
            print(f"data      {name:17} {r['total_s']:5.1f}s correct={r['correct']} | {q[:50]}", flush=True)


async def routing(results):
    for name, model in models(fast=True).items():
        for q, label in ROUTING:
            r = await call(model, name, prompts.SUPERVISOR, q)
            match = re.search(r"\{.*\}", r["output"], re.S)
            try:
                decision = json.loads(match.group(0))["agent"] if match else None
            except (json.JSONDecodeError, KeyError):
                decision = None
            r.update(task="routing", item=q, expected=label, decision=decision, correct=decision == label)
            results.append(r)
            print(f"routing   {name:17} {r['ttft_s']:5.2f}s {decision} (want {label})", flush=True)


def summarize(results) -> dict:
    table = {}
    for task in ("research", "summary", "data", "routing"):
        for name in PRICE_PER_M:
            rows = [r for r in results if r["task"] == task and r["model"] == name]
            entry = {
                "n": len(rows),
                "median_ttft_s": statistics.median(r["ttft_s"] for r in rows),
                "median_total_s": statistics.median(r["total_s"] for r in rows),
                "avg_output_tokens": round(statistics.mean(r["output_tokens"] for r in rows)),
                "cost_per_call_usd": round(statistics.mean(r["cost_usd"] for r in rows), 5),
            }
            if task in ("research", "summary"):
                entry["citations"] = sum(r["citations"] for r in rows)
                entry["invalid_citations"] = sum(r["invalid"] for r in rows)
                entry["sentence_coverage"] = round(statistics.mean(r["sentence_coverage"] for r in rows), 2)
            if task == "research":
                entry["declined_unanswerable"] = next(r["declined"] for r in rows if r["item"] == UNANSWERABLE)
            if task == "summary":
                entry["structured"] = sum(r["has_structure"] for r in rows)
            if task in ("data", "routing"):
                entry["correct"] = sum(r["correct"] for r in rows)
            table[f"{task}/{name}"] = entry
    return table


async def main():
    load_dotenv(ROOT / ".env")
    results = []
    for task in (routing, data, research, summary):
        await task(results)
    table = summarize(results)
    (ROOT / "notes" / "bakeoff_results.json").write_text(json.dumps({"summary": table, "calls": results}, indent=1))
    with (ROOT / "notes" / "bakeoff_samples.md").open("w") as f:
        f.write("# Bake-off outputs (gpt-6-luna vs claude-haiku-5-5)\n")
        for r in results:
            if r["task"] in ("research", "summary"):
                f.write(f"\n## {r['task']} | {r['model']} | {r['item']}\n\n{r['output']}\n")
    print("\n" + json.dumps(table, indent=1))


if __name__ == "__main__":
    asyncio.run(main())
