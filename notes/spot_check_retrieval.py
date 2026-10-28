"""Compare the 'plain' and 'header' Chroma collections on spot-check questions with a known source paper.

These are development checks only, kept separate from the RAGAS test set so retrieval isn't tuned on
the evaluation questions. "named" questions mention the paper or method by name; "described" ones only
describe the idea, so the header can't help by matching the title.

Usage: python notes/spot_check_retrieval.py
(The plain collection was deleted after the comparison; rebuild it first with
`python -m src.rag.ingest --variant plain` to re-run this.)
"""

import statistics
import sys
import time
from pathlib import Path

from dotenv import load_dotenv

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.rag.retriever import PaperRetriever  # noqa: E402

K = 5
# (question, expected arXiv IDs - any counts as a hit, kind)
QUESTIONS = [
    ("How does ReAct interleave reasoning traces with actions?", {"2210.03629"}, "named"),
    ("How does Self-RAG decide when to retrieve?", {"2310.11511"}, "named"),
    ("How does MemGPT manage memory like an operating system?", {"2310.08560"}, "named"),
    ("How does HyDE use hypothetical documents for zero-shot retrieval?", {"2212.10496"}, "named"),
    ("How does Toolformer decide where to insert API calls?", {"2302.04761"}, "named"),
    ("How do MCP and A2A compare for coordinating agents?", {"2607.23884", "2505.02279"}, "named"),
    ("Why do language models struggle to use information in the middle of a long context?", {"2307.03172"}, "described"),
    ("What are the common failure modes when several LLM agents collaborate?", {"2503.13657"}, "described"),
    ("Which metrics can evaluate a retrieval-augmented pipeline without human reference answers?", {"2309.15217"}, "described"),
    ("How can a model reduce hallucination by planning and answering its own verification questions?", {"2309.11495"}, "described"),
    ("Is there a benchmark where agents must resolve real GitHub issues?", {"2310.06770", "2405.15793", "2407.01489"}, "described"),
    ("How can attackers hijack an LLM application through content it retrieves?", {"2302.12173", "2403.02691", "2406.13352"}, "described"),
]


def rank_of(hits, expected) -> int | None:
    for position, hit in enumerate(hits, start=1):
        if hit.arxiv_id in expected:
            return position
    return None


def main() -> None:
    load_dotenv()
    results = {}
    for variant in ("plain", "header"):
        retriever = PaperRetriever(variant, k=K)
        rows = []
        for question, expected, kind in QUESTIONS:
            start = time.perf_counter()
            hits = retriever.search(question)
            rows.append((question, kind, rank_of(hits, expected), time.perf_counter() - start, hits))
        results[variant] = rows

    print(f"{'question':70} {'kind':9} plain header")
    for (question, kind, rank_p, _, _), (_, _, rank_h, _, _) in zip(results["plain"], results["header"]):
        print(f"{question[:70]:70} {kind:9} {str(rank_p or '-'):>5} {str(rank_h or '-'):>6}")

    print()
    for variant, rows in results.items():
        ranks = [r[2] for r in rows]
        mrr = statistics.mean(1 / r if r else 0 for r in ranks)
        latency = statistics.median(r[3] for r in rows)
        by_kind = {kind: sum(1 for r in rows if r[1] == kind and r[2] == 1) for kind in ("named", "described")}
        print(f"{variant:6}  hit@1 {sum(r == 1 for r in ranks)}/{len(rows)}  hit@{K} {sum(r is not None for r in ranks)}/{len(rows)}  "
              f"MRR {mrr:.2f}  hit@1 named {by_kind['named']}/6 described {by_kind['described']}/6  median latency {latency:.2f}s")

    print("\nTop 3 for two questions (header variant):")
    for question, _, _, _, hits in [results["header"][1], results["header"][7]]:
        print(f"  Q: {question}")
        for hit in hits[:3]:
            print(f"     {hit.score:.3f} {hit.citation} {hit.title[:45]}")


if __name__ == "__main__":
    main()
