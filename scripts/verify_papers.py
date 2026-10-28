"""Check every arXiv ID in data/papers.csv against the arXiv API.

For each ID, the title arXiv returns is compared with the title written in the CSV, so a
wrong or made-up ID shows up as a mismatch instead of silently ingesting the wrong paper.
Verified metadata (official title, first author, year, primary category, page comment) is
written next to the input as <name>_verified.csv.

Usage: python scripts/verify_papers.py [papers.csv]   (default: data/papers.csv)
"""

import csv
import difflib
import re
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_PAPERS_CSV = PROJECT_DIR / "data" / "papers.csv"

API_URL = "https://export.arxiv.org/api/query"
BATCH_SIZE = 50
# arXiv asks API clients to wait 3 seconds between requests.
REQUEST_DELAY_S = 3
MATCH_THRESHOLD = 0.85

NS = {"atom": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}


def normalize(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", title.lower()).strip()


def fetch_batch(ids: list[str]) -> dict[str, dict]:
    query = urllib.parse.urlencode({"id_list": ",".join(ids), "max_results": len(ids)})
    request = urllib.request.Request(f"{API_URL}?{query}", headers={"User-Agent": "agent-papers-verify/0.1"})
    with urllib.request.urlopen(request, timeout=60) as response:
        root = ET.fromstring(response.read())

    found = {}
    for entry in root.findall("atom:entry", NS):
        abs_url = entry.findtext("atom:id", "", NS)
        # http://arxiv.org/abs/2210.03629v3 -> 2210.03629
        arxiv_id = re.sub(r"v\d+$", "", abs_url.rsplit("/abs/", 1)[-1])
        title = " ".join(entry.findtext("atom:title", "", NS).split())
        if not abs_url or title == "Error":
            continue
        authors = [a.findtext("atom:name", "", NS) for a in entry.findall("atom:author", NS)]
        primary = entry.find("arxiv:primary_category", NS)
        found[arxiv_id] = {
            "official_title": title,
            "first_author": authors[0] if authors else "",
            "n_authors": len(authors),
            "published": entry.findtext("atom:published", "", NS)[:10],
            "primary_category": primary.get("term") if primary is not None else "",
            "comment": " ".join(entry.findtext("arxiv:comment", "", NS).split()),
        }
    return found


def main() -> int:
    papers_csv = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else DEFAULT_PAPERS_CSV
    verified_csv = papers_csv.with_name(f"{papers_csv.stem}_verified.csv")
    with papers_csv.open(newline="") as f:
        papers = list(csv.DictReader(f))

    ids = [p["arxiv_id"] for p in papers]
    duplicates = sorted({i for i in ids if ids.count(i) > 1})
    if duplicates:
        print(f"Duplicate IDs in {papers_csv.name}: {duplicates}")

    metadata: dict[str, dict] = {}
    for start in range(0, len(ids), BATCH_SIZE):
        if start:
            time.sleep(REQUEST_DELAY_S)
        metadata.update(fetch_batch(ids[start : start + BATCH_SIZE]))

    problems = 0
    rows = []
    for paper in papers:
        meta = metadata.get(paper["arxiv_id"])
        if meta is None:
            problems += 1
            print(f"NOT FOUND  {paper['arxiv_id']}  expected: {paper['expected_title']}")
            continue
        score = difflib.SequenceMatcher(
            None, normalize(paper["expected_title"]), normalize(meta["official_title"])
        ).ratio()
        if score < MATCH_THRESHOLD:
            problems += 1
            print(f"MISMATCH   {paper['arxiv_id']}  ({score:.2f})")
            print(f"           expected: {paper['expected_title']}")
            print(f"           arXiv:    {meta['official_title']}")
        rows.append({"arxiv_id": paper["arxiv_id"], "topic": paper["topic"], "title_match": f"{score:.2f}", **meta})

    with verified_csv.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)

    print(f"\n{len(papers)} papers checked, {problems} problem(s). Metadata written to {verified_csv.relative_to(PROJECT_DIR)}")
    return 1 if problems or duplicates else 0


if __name__ == "__main__":
    sys.exit(main())
