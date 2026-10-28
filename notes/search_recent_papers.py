"""Find candidate 2026 papers for the corpus: arXiv search, then rank by Hugging Face upvotes.

arXiv's API has no quality signal, so "strong" is approximated by community upvotes on
Hugging Face Papers (huggingface.co/api/papers/<arxiv id>). Papers never posted there get 0.
Semantic Scholar citation counts were the first choice, but its unauthenticated API returned
HTTP 429 on every attempt (2026-10-19); OpenAlex returned the wrong paper for an arXiv DOI.

Output: notes/recent_candidates.csv, sorted by upvotes.
Usage: python notes/search_recent_papers.py
"""

import csv
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXISTING_CSV = ROOT / "data" / "papers.csv"
OUT_CSV = ROOT / "notes" / "recent_candidates.csv"

DATE_RANGE = "submittedDate:[202601010000 TO 202610192359]"
# (topic tag, arXiv query) - each limited to DATE_RANGE
QUERIES = [
    ("multi-agent", 'ti:"multi-agent" AND (abs:LLM OR abs:"language model")'),
    ("rag", 'ti:"retrieval-augmented" OR ti:RAG'),
    ("tool-use", 'abs:"Model Context Protocol"'),
    ("tool-use", 'abs:"Agent2Agent" OR abs:"A2A protocol" OR abs:"agent-to-agent protocol"'),
    ("agents", 'ti:agentic AND (abs:LLM OR abs:"language model")'),
    ("agents", 'ti:"deep research"'),
    ("memory", 'ti:memory AND ti:agent'),
    ("benchmarks", 'ti:benchmark AND ti:agent'),
]
PER_QUERY = 100
NS = {"atom": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}


def arxiv_search(query: str) -> list[dict]:
    params = urllib.parse.urlencode(
        {"search_query": f"({query}) AND {DATE_RANGE}", "max_results": PER_QUERY, "sortBy": "relevance"}
    )
    request = urllib.request.Request(
        f"https://export.arxiv.org/api/query?{params}", headers={"User-Agent": "agent-papers-search/0.1"}
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        root = ET.fromstring(response.read())
    results = []
    for entry in root.findall("atom:entry", NS):
        abs_url = entry.findtext("atom:id", "", NS)
        if "/abs/" not in abs_url:
            continue
        results.append(
            {
                "arxiv_id": re.sub(r"v\d+$", "", abs_url.rsplit("/abs/", 1)[-1]),
                "title": " ".join(entry.findtext("atom:title", "", NS).split()),
                "published": entry.findtext("atom:published", "", NS)[:10],
                "primary_category": entry.find("arxiv:primary_category", NS).get("term"),
            }
        )
    return results


# Bulk Hugging Face Papers searches (one request each). Per-paper lookups for ~700 candidates hit HTTP 429.
HF_QUERIES = [
    ("multi-agent", "multi-agent LLM"),
    ("rag", "retrieval-augmented generation"),
    ("tool-use", "model context protocol"),
    ("tool-use", "agent-to-agent protocol"),
    ("agents", "agentic LLM"),
    ("agents", "deep research agent"),
    ("memory", "agent memory"),
    ("benchmarks", "agent benchmark"),
    ("agents", "LLM agents"),
    ("tool-use", "tool use agents"),
]


def hf_search(query: str) -> list[dict]:
    params = urllib.parse.urlencode({"q": query, "limit": 100})
    request = urllib.request.Request(
        f"https://huggingface.co/api/papers/search?{params}", headers={"User-Agent": "agent-papers-search/0.1"}
    )
    for attempt in range(5):
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return [item["paper"] for item in json.load(response)]
        except urllib.error.HTTPError as error:
            if error.code != 429:
                raise
            time.sleep(20 * (attempt + 1))
    raise RuntimeError(f"Hugging Face kept returning 429 for {query!r}")


def main() -> None:
    with EXISTING_CSV.open(newline="") as f:
        existing = {row["arxiv_id"] for row in csv.DictReader(f)}

    candidates: dict[str, dict] = {}
    for i, (topic, query) in enumerate(QUERIES):
        if i:
            time.sleep(3)  # arXiv asks for 3 s between API requests
        results = arxiv_search(query)
        print(f"{len(results):3d} results  [{topic}] {query}")
        for paper in results:
            if paper["arxiv_id"] not in existing:
                candidates.setdefault(paper["arxiv_id"], {**paper, "topics": set()})["topics"].add(topic)

    upvotes: dict[str, int] = {}
    for topic, query in HF_QUERIES:
        time.sleep(2)
        papers = hf_search(query)
        # New-style arXiv IDs start with YYMM, so 2026 papers are 26MM.xxxxx
        recent = [p for p in papers if re.match(r"26\d\d\.", p["id"])]
        print(f"{len(papers):3d} HF results, {len(recent):3d} from 2026  [{topic}] {query}")
        for p in papers:
            upvotes[p["id"]] = max(upvotes.get(p["id"], 0), p.get("upvotes") or 0)
        for p in recent:
            if p["id"] not in existing:
                candidates.setdefault(
                    p["id"],
                    {
                        "arxiv_id": p["id"],
                        "title": " ".join(p["title"].split()),
                        "published": str(p.get("publishedAt", ""))[:10],
                        "primary_category": "",
                        "topics": set(),
                    },
                )["topics"].add(topic)

    rows = [
        {
            "arxiv_id": arxiv_id,
            "topics": "|".join(sorted(paper["topics"])),
            "hf_upvotes": upvotes.get(arxiv_id, 0),
            "published": paper["published"],
            "primary_category": paper["primary_category"],
            "title": paper["title"],
        }
        for arxiv_id, paper in candidates.items()
    ]
    rows.sort(key=lambda r: r["hf_upvotes"], reverse=True)
    with OUT_CSV.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    on_hf = sum(1 for r in rows if r["hf_upvotes"])
    print(f"\n{len(rows)} unique new candidates; {on_hf} are on Hugging Face Papers. Wrote {OUT_CSV.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
