"""Score saved runs with RAGAS and summarize quality, latency and cost per run mode.

Metrics on every answerable question:
- the four RAGAS metrics: faithfulness, answer relevancy, context precision, context recall;
- factual recall (RAGAS factual correctness, recall mode): the share of the reference answer's claims that
  the answer contains. None of the four checks this, so a short answer that drops facts would still score
  well on them.
The summary adds answer length and citations per question kind, latency, cost and time per stage.

Runs in its own virtualenv (eval/requirements-eval.txt): ragas pulls in langchain-community, instructor
and datasets without upper version bounds, and installing those must not change the app's pinned
packages. Reads eval/runs/<mode>.jsonl (written by eval/collect.py) and the references in eval/testset.json.

Judge: --judge anthropic (claude-haiku-5-5, the default: the router's model for short detail prompts) or
openai (gpt-6-luna). One judge scores every mode, so the modes are compared on equal terms, but it also
wrote some of the answers it grades (self-preference bias, discussed in docs/evaluation.md).

Unanswerable questions get no RAGAS scores: their reference only says the corpus lacks the answer, so the
metrics would measure nothing useful. Instead the judge checks that the answer declines without
inventing a result.

Saved scores are kept between runs. By default only what is missing is computed: new questions or run
files, metrics added since the last scoring, and checks that failed. --metrics recomputes the named ones.
A question whose run was collected again since it was scored is scored in full.

Usage:
    .venv-eval/bin/python eval/score.py                          # fill in whatever is missing
    .venv-eval/bin/python eval/score.py --modes routed --only R13 --metrics faithfulness
Writes eval/results/<mode>_scores.jsonl, eval/results/summary.md and eval/results/summary.json.
"""

import os

os.environ.setdefault("RAGAS_DO_NOT_TRACK", "true")  # ragas sends usage analytics unless this is set

import argparse
import asyncio
import json
import math
import statistics
from pathlib import Path

from anthropic import AsyncAnthropic
from dotenv import load_dotenv
from openai import AsyncOpenAI
from pydantic import BaseModel
from ragas.embeddings import OpenAIEmbeddings
from ragas.llms import llm_factory
from ragas.metrics.collections import (AnswerRelevancy, ContextPrecisionWithReference, ContextRecall,
                                       FactualCorrectness, Faithfulness)

ROOT = Path(__file__).resolve().parent.parent
EVAL_DIR = ROOT / "eval"
RUNS_DIR = EVAL_DIR / "runs"
RESULTS_DIR = EVAL_DIR / "results"
MODE_ORDER = ("routed", "routed-fastoff", "openai", "anthropic")
METRICS = ("faithfulness", "answer_relevancy", "context_precision", "context_recall", "factual_recall")
CHECKS = METRICS + ("abstention",)  # abstention: unanswerable questions only
SHORT = {"faithfulness": "faith", "answer_relevancy": "relev", "context_precision": "c.prec",
         "context_recall": "c.rec", "factual_recall": "fact.rec"}
KINDS = ("research", "summary", "data", "multi")


class Abstention(BaseModel):
    declines: bool
    invents_result: bool
    reason: str


ABSTENTION_PROMPT = """You are checking an answer to a question that the paper corpus cannot answer.

Question: {question}
Why the corpus cannot answer it: {reference}
Answer to check: {answer}

Set declines to true if the answer says the requested result is not reported or not available in the papers.
Set invents_result to true if the answer states a specific result for what was asked as if a paper reported it.
Give the reason in one short sentence."""


def make_judge(provider: str):
    if provider == "anthropic":
        llm = llm_factory(os.environ.get("ANTHROPIC_MODEL", "claude-haiku-5-5"), provider="anthropic",
                          client=AsyncAnthropic(max_retries=8))
    else:  # ragas maps gpt-5 ... gpt-19 names to reasoning-model parameters itself
        llm = llm_factory(os.environ.get("OPENAI_MODEL", "gpt-6-luna"), provider="openai",
                          client=AsyncOpenAI(max_retries=8))
    if not isinstance(getattr(llm, "model_args", None), dict):
        raise SystemExit(f"Unexpected ragas LLM type {type(llm).__name__}; this script was written for ragas 0.4.3")
    # ragas defaults to 1024; the verdict list for a long answer (routed R13: 200+ JSON lines) ran past 4096
    llm.model_args["max_tokens"] = 16_000
    if provider == "anthropic":
        # ragas sends temperature=0.01 and top_p=0.1; Haiku 5.5 rejects non-default sampling parameters (400)
        for name in ("temperature", "top_p"):
            llm.model_args.pop(name, None)
        # Haiku 5.5 thinks by default, and the instructor version pip resolves for ragas (1.3.2) reads the
        # first content block as text, so a leading thinking block fails the parse. Haiku 5.5 accepts
        # disabled thinking at its default effort (medium).
        llm.model_args["thinking"] = {"type": "disabled"}
    return llm


def _value(result) -> float | None:
    value = float(result.value)
    return None if math.isnan(value) else round(value, 4)


async def run_metric(name: str, metric, record: dict, reference: str) -> float | None:
    question, answer, contexts = record["question"], record["answer"], record["contexts"]
    if name == "faithfulness":
        return _value(await metric.ascore(user_input=question, response=answer, retrieved_contexts=contexts))
    if name == "answer_relevancy":
        return _value(await metric.ascore(user_input=question, response=answer))
    if name == "context_precision":
        return _value(await metric.ascore(user_input=question, reference=reference, retrieved_contexts=contexts))
    if name == "context_recall":
        return _value(await metric.ascore(user_input=question, retrieved_contexts=contexts, reference=reference))
    return _value(await metric.ascore(response=answer, reference=reference))  # factual_recall


async def score_record(record: dict, item: dict, checks: tuple, metrics: dict, judge, limit: asyncio.Semaphore) -> dict:
    out = {"id": record["id"], "kind": record["kind"], "run_at": record["at"], "scores": {}, "errors": {}}
    if record.get("error"):  # the system run itself crashed; nothing to score
        out["errors"]["run"] = record["error"]
        return out
    if record["kind"] == "unanswerable":
        if "abstention" in checks:
            prompt = ABSTENTION_PROMPT.format(question=record["question"], reference=item["reference"], answer=record["answer"])
            async with limit:
                try:
                    verdict = await judge.agenerate(prompt, Abstention)
                    out.update(abstained=verdict.declines and not verdict.invents_result, abstention_reason=verdict.reason)
                except Exception as error:
                    out["errors"]["abstention"] = f"{type(error).__name__}: {str(error)[:300]}"
        return out

    async def one(name: str) -> None:
        async with limit:
            try:
                out["scores"][name] = await run_metric(name, metrics[name], record, item["reference"])
            except Exception as error:  # one failed judge call costs one score, not the run
                out["scores"][name] = None
                out["errors"][name] = f"{type(error).__name__}: {str(error)[:300]}"

    await asyncio.gather(*(one(name) for name in checks if name in METRICS))
    return out


def checks_to_run(record: dict, saved: dict | None, forced: set) -> tuple:
    """What to compute for one question: everything if it was never scored (or its run was collected
    again since), else the forced checks plus whatever is missing or failed last time."""
    if saved is None or saved.get("run_at", record["at"]) != record["at"] or "run" in saved["errors"]:
        return CHECKS
    have = set(saved["scores"]) | ({"abstention"} if "abstained" in saved else set())
    expected = {"abstention"} if record["kind"] == "unanswerable" else set(METRICS)
    return tuple(c for c in CHECKS if c in forced or c in saved["errors"] or (c in expected and c not in have))


def merge(saved: dict | None, new: dict, checks: tuple) -> dict:
    """New results replace saved ones check by check; checks not run this time are kept."""
    if saved is None or checks == CHECKS:
        return new
    errors = {k: v for k, v in saved["errors"].items() if k not in checks}
    return {**saved, **{k: new[k] for k in ("abstained", "abstention_reason") if k in new},
            "run_at": new["run_at"], "scores": {**saved["scores"], **new["scores"]}, "errors": {**errors, **new["errors"]}}


def load_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()] if path.exists() else []


def mean(values, digits: int = 3) -> float | None:
    values = [v for v in values if v is not None]
    return round(sum(values) / len(values), digits) if values else None


def median(values) -> float | None:
    values = [v for v in values if v is not None]
    return round(statistics.median(values), 2) if values else None


def answer_stats(rows: list[dict]) -> dict:
    cited = sum(r["citations"] for r in rows)
    return {"words": mean((len(r["answer"].split()) for r in rows), 0),
            "citations": mean((r["citations"] for r in rows), 1),
            "verified_share": round(sum(r["verified_citations"] for r in rows) / cited, 3) if cited else None}


def summarize(mode: str, runs: list[dict], scores: list[dict]) -> dict:
    answered = [r for r in runs if "error" not in r]
    answerable = [r for r in answered if r["kind"] != "unanswerable"]
    by_id = {s["id"]: s for s in scores}
    scored = [by_id[r["id"]] for r in answerable if r["id"] in by_id]
    unanswerable = [by_id[r["id"]] for r in answered if r["kind"] == "unanswerable" and r["id"] in by_id]
    calls = [c for r in answered for c in r["llm_calls"]]
    gold = [hit for r in answered for hit in r["gold_found"].values()]
    agent_latency = {}
    for r in answered:
        for step in r["stages"]["agents"]:
            agent_latency.setdefault(step["agent"], []).append(step["latency_s"])
    return {
        "mode": mode,
        "questions": len(runs),
        "crashed": len(runs) - len(answered),
        "ragas": {m: mean(s["scores"].get(m) for s in scored) for m in METRICS},
        "ragas_n": {m: sum(1 for s in scored if s["scores"].get(m) is not None) for m in METRICS},
        "ragas_by_kind": {k: {m: mean(s["scores"].get(m) for s in scored if s["kind"] == k) for m in METRICS} for k in KINDS},
        "answers": {"all": answer_stats(answerable), **{k: answer_stats([r for r in answerable if r["kind"] == k]) for k in KINDS}},
        "unanswerable_declined": f"{sum(1 for s in unanswerable if s.get('abstained'))}/{len(unanswerable)}",
        "plans_as_expected": f"{sum(r['plan_ok'] for r in answered)}/{len(answered)}",
        "reference_chunks_retrieved": f"{sum(gold)}/{len(gold)}",
        "ttft_s": {"median": median(r["ttft_s"] for r in answered), "max": max((r["ttft_s"] or 0 for r in answered), default=None)},
        "total_s": {"median": median(r["total_s"] for r in answered), "max": max((r["total_s"] for r in answered), default=None)},
        "stages_median_s": {
            "planning": median(r["stages"]["plan_s"] for r in answered),
            **{f"{agent} agent": median(values) for agent, values in sorted(agent_latency.items())},
            "merge": median(r["stages"]["merge_s"] for r in answered if r["stages"]["merge_s"]),
            "llm": median(r["timing"]["llm_s"] for r in answered),
            # Tool time over the questions that used the tool (a fast SQL query rounds to 0.00 s).
            "retrieval": median(r["timing"]["retrieval_s"] for r in answered if {"search_papers", "get_paper"} & set(r["tool_calls"])),
            "web": median(r["timing"]["web_s"] for r in answered if {"tavily_search", "tavily_extract"} & set(r["tool_calls"])),
            "sql": median(r["timing"]["sql_s"] for r in answered if "run_sql" in r["tool_calls"]),
        },
        "cost_usd": {"per_question": round(sum(r["cost_usd"] for r in answered) / len(answered), 6) if answered else None,
                     "total": round(sum(r["cost_usd"] for r in answered), 4)},
        "llm_calls": {"total": len(calls), **{p: sum(1 for c in calls if c["provider"] == p) for p in ("openai", "anthropic")},
                      "fallbacks": sum(r["fallbacks"] for r in answered), "failed": sum(1 for c in calls if not c["ok"])},
        "questions_with_errors": sum(1 for r in answered if r["errors"]),
        "judge_errors": sum(len(s["errors"]) for s in scores),
        "per_question": [{"id": r["id"], "kind": r["kind"], "plan": "+".join(r["plan"]), "ttft_s": r["ttft_s"],
                          "total_s": r["total_s"], **{k: r["timing"][k] for k in ("llm_s", "retrieval_s", "web_s", "sql_s")},
                          "cost_usd": r["cost_usd"]} for r in answered],
    }


def fmt(value, digits: int = 2) -> str:
    return "n/a" if value is None else f"{value:.{digits}f}"


def fmt_citations(stats: dict) -> str:
    share = stats["verified_share"]
    if share is None:  # no citations to verify (data answers cite SQL results, not papers)
        return f"{fmt(stats['citations'], 1)}"
    return f"{fmt(stats['citations'], 1)} ({share * 100:.0f}% verified)"


def markdown(summaries: list[dict], judge: str) -> str:
    lines = [f"# RAGAS evaluation (judge: {judge})", "",
             "Means over the answerable questions; unanswerable questions are checked for declining instead.", "",
             "| mode | faithfulness | answer relevancy | context precision | context recall | factual recall | declines unanswerable | plan as expected | reference chunks retrieved |",
             "|---|---|---|---|---|---|---|---|---|"]
    for s in summaries:
        lines.append(f"| {s['mode']} | " + " | ".join(fmt(s["ragas"][m]) for m in METRICS)
                     + f" | {s['unanswerable_declined']} | {s['plans_as_expected']} | {s['reference_chunks_retrieved']} |")
    lines += ["", "## By question kind", "",
              "| mode | kind | faithfulness | answer relevancy | context precision | context recall | factual recall | words | citations per answer |",
              "|---|---|---|---|---|---|---|---|---|"]
    for s in summaries:
        for kind in KINDS:
            lines.append(f"| {s['mode']} | {kind} | " + " | ".join(fmt(s["ragas_by_kind"][kind][m]) for m in METRICS)
                         + f" | {fmt(s['answers'][kind]['words'], 0)} | {fmt_citations(s['answers'][kind])} |")
    lines += ["", "## Latency and cost", "",
              "| mode | TTFT median (max) | total median (max) | cost per question | LLM calls (openai / anthropic) | fallbacks | questions with errors |",
              "|---|---|---|---|---|---|---|"]
    for s in summaries:
        c = s["llm_calls"]
        lines.append(f"| {s['mode']} | {fmt(s['ttft_s']['median'])} s ({fmt(s['ttft_s']['max'])}) | "
                     f"{fmt(s['total_s']['median'])} s ({fmt(s['total_s']['max'])}) | ${fmt(s['cost_usd']['per_question'], 5)} | "
                     f"{c['total']} ({c['openai']} / {c['anthropic']}) | {c['fallbacks']} | {s['questions_with_errors']} |")
    stages = sorted({k for s in summaries for k in s["stages_median_s"]})
    lines += ["", "## Median time per stage (s)", "", "| mode | " + " | ".join(stages) + " |", "|---" * (len(stages) + 1) + "|"]
    for s in summaries:
        lines.append(f"| {s['mode']} | " + " | ".join(fmt(s["stages_median_s"].get(k)) for k in stages) + " |")
    first = summaries[0]  # the deployed configuration when its run file exists
    lines += ["", f"## Per question ({first['mode']})", "",
              "LLM is the summed time of the question's model calls; retrieval, web and SQL are tool time.", "",
              "| id | kind | plan | TTFT (s) | total (s) | LLM (s) | retrieval (s) | web (s) | SQL (s) | cost |",
              "|---|---|---|---|---|---|---|---|---|---|"]
    for q in first["per_question"]:
        lines.append(f"| {q['id']} | {q['kind']} | {q['plan']} | {fmt(q['ttft_s'])} | {fmt(q['total_s'])} | {fmt(q['llm_s'])} | "
                     f"{fmt(q['retrieval_s'])} | {fmt(q['web_s'])} | {fmt(q['sql_s'])} | ${q['cost_usd']:.5f} |")
    return "\n".join(lines) + "\n"


async def main_async(args) -> None:
    testset = {q["id"]: q for q in json.loads((EVAL_DIR / "testset.json").read_text())}
    only = set(filter(None, args.only.split(",")))
    forced = set(CHECKS) if args.metrics == "all" else set(filter(None, args.metrics.split(",")))
    if forced - set(CHECKS):
        raise SystemExit(f"Unknown --metrics {sorted(forced - set(CHECKS))}; choose from {', '.join(CHECKS)}")
    found = sorted(p.stem for p in RUNS_DIR.glob("*.jsonl"))
    modes = args.modes.split(",") if args.modes else [m for m in MODE_ORDER if m in found] + [m for m in found if m not in MODE_ORDER]
    modes = [m for m in modes if m in found]
    if not modes:
        raise SystemExit("No matching run files in eval/runs/; run eval/collect.py first")

    judge = make_judge(args.judge)
    embeddings = OpenAIEmbeddings(client=AsyncOpenAI(max_retries=8),
                                  model=os.environ.get("OPENAI_EMBEDDING_MODEL", "text-embedding-3-small"))
    metrics = {"faithfulness": Faithfulness(llm=judge),
               "answer_relevancy": AnswerRelevancy(llm=judge, embeddings=embeddings),
               "context_precision": ContextPrecisionWithReference(llm=judge),
               "context_recall": ContextRecall(llm=judge),
               "factual_recall": FactualCorrectness(llm=judge, mode="recall")}
    limit = asyncio.Semaphore(args.concurrency)
    RESULTS_DIR.mkdir(exist_ok=True)

    summaries = []
    for mode in modes:
        runs = load_jsonl(RUNS_DIR / f"{mode}.jsonl")
        out = RESULTS_DIR / f"{mode}_scores.jsonl"
        saved = {s["id"]: s for s in load_jsonl(out)}
        todo = [(r, checks_to_run(r, saved.get(r["id"]), forced)) for r in runs if not only or r["id"] in only]
        todo = [(r, checks) for r, checks in todo if checks]
        print(f"{mode}: {len(todo)} of {len(runs)} questions need scoring (judge {args.judge}) ...", flush=True)
        new = await asyncio.gather(*(score_record(r, testset[r["id"]], checks, metrics, judge, limit) for r, checks in todo))
        for (record, checks), result in zip(todo, new):
            saved[record["id"]] = merge(saved.get(record["id"]), result, checks)
            shown = "  ".join(f"{SHORT[m]} {fmt(v)}" for m, v in result["scores"].items())
            if "abstained" in result:
                shown = f"declined {result['abstained']}"
            print(f"  {record['id']:4} {shown}{'  ERRORS: ' + json.dumps(result['errors'])[:200] if result['errors'] else ''}")
        scores = [saved[r["id"]] for r in runs if r["id"] in saved]
        out.write_text("".join(json.dumps(s, ensure_ascii=False) + "\n" for s in scores))
        summaries.append(summarize(mode, runs, scores))

    report = markdown(summaries, args.judge)
    (RESULTS_DIR / "summary.md").write_text(report)
    (RESULTS_DIR / "summary.json").write_text(json.dumps({"judge": args.judge, "modes": summaries}, indent=1))
    print("\n" + report)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--modes", default="", help="comma-separated run names, default: every file in eval/runs/")
    parser.add_argument("--judge", choices=("anthropic", "openai"), default="anthropic")
    parser.add_argument("--only", default="", help="comma-separated question ids")
    parser.add_argument("--metrics", default="", help=f"recompute these even if saved ({', '.join(CHECKS)}, or all)")
    parser.add_argument("--concurrency", type=int, default=4, help="metric calls in flight at once")
    args = parser.parse_args()
    load_dotenv(ROOT / ".env")
    asyncio.run(main_async(args))


if __name__ == "__main__":
    main()
