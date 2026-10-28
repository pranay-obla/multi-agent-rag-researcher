"""Build data/papers.db, the SQLite metadata database the Data agent queries.

Sources:
- data/papers.csv: arXiv IDs and topic tags
- arXiv API (cached in data/arxiv_metadata.json): titles, full author lists, abstracts, dates, categories
- data/pdfs/*.pdf: page counts
- data/chunks.jsonl: chunk and section counts from the RAG index

Usage: python -m src.data.build_db
"""

import csv
import json
import re
import sqlite3
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path

import pymupdf

DATA = Path("data")
DB_PATH = DATA / "papers.db"
CACHE = DATA / "arxiv_metadata.json"
NS = {"atom": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}

SCHEMA = """
CREATE TABLE papers (
    arxiv_id         TEXT PRIMARY KEY,   -- e.g. '2210.03629'
    title            TEXT NOT NULL,
    topic            TEXT NOT NULL,      -- one of: reasoning, tool-use, rag, multi-agent, memory, planning, benchmarks, coding, survey, safety
    published        TEXT NOT NULL,      -- first arXiv submission date, YYYY-MM-DD
    year             INTEGER NOT NULL,
    month            INTEGER NOT NULL,
    primary_category TEXT NOT NULL,      -- arXiv category, e.g. 'cs.CL'
    categories       TEXT NOT NULL,      -- all arXiv categories, comma-separated
    n_authors        INTEGER NOT NULL,
    pages            INTEGER NOT NULL,   -- PDF page count
    comment          TEXT,               -- author comment on arXiv (often venue or page count)
    abstract         TEXT NOT NULL,
    n_chunks         INTEGER NOT NULL,   -- chunks of this paper in the RAG index
    n_sections       INTEGER NOT NULL
);
CREATE TABLE authors (
    author_id INTEGER PRIMARY KEY,
    name      TEXT NOT NULL UNIQUE
);
CREATE TABLE paper_authors (
    arxiv_id  TEXT NOT NULL REFERENCES papers(arxiv_id),
    author_id INTEGER NOT NULL REFERENCES authors(author_id),
    position  INTEGER NOT NULL,          -- 1 = first author
    PRIMARY KEY (arxiv_id, position)
);
CREATE TABLE sections (
    arxiv_id   TEXT NOT NULL REFERENCES papers(arxiv_id),
    section    TEXT NOT NULL,            -- heading as detected, e.g. '3.2 Methods'
    first_page INTEGER NOT NULL,
    n_chunks   INTEGER NOT NULL
);
CREATE INDEX idx_paper_authors_author ON paper_authors(author_id);
CREATE INDEX idx_sections_paper ON sections(arxiv_id);
"""


def fetch_arxiv(ids: list[str]) -> dict[str, dict]:
    """Full metadata from the arXiv API, cached so rebuilds don't hit the network."""
    if CACHE.exists():
        cached = json.loads(CACHE.read_text())
        if set(ids) <= set(cached):
            return cached
    found = {}
    for start in range(0, len(ids), 50):
        if start:
            time.sleep(3)  # arXiv asks for 3 s between API requests
        batch = ids[start : start + 50]
        query = urllib.parse.urlencode({"id_list": ",".join(batch), "max_results": len(batch)})
        request = urllib.request.Request(f"https://export.arxiv.org/api/query?{query}", headers={"User-Agent": "agent-papers-db/0.1"})
        with urllib.request.urlopen(request, timeout=60) as response:
            root = ET.fromstring(response.read())
        for entry in root.findall("atom:entry", NS):
            arxiv_id = re.sub(r"v\d+$", "", entry.findtext("atom:id", "", NS).rsplit("/abs/", 1)[-1])
            found[arxiv_id] = {
                "title": " ".join(entry.findtext("atom:title", "", NS).split()),
                "authors": [" ".join(a.findtext("atom:name", "", NS).split()) for a in entry.findall("atom:author", NS)],
                "abstract": " ".join(entry.findtext("atom:summary", "", NS).split()),
                "published": entry.findtext("atom:published", "", NS)[:10],
                "primary_category": entry.find("arxiv:primary_category", NS).get("term"),
                "categories": [c.get("term") for c in entry.findall("atom:category", NS)],
                "comment": " ".join(entry.findtext("arxiv:comment", "", NS).split()) or None,
            }
    missing = set(ids) - set(found)
    if missing:
        raise RuntimeError(f"arXiv returned no metadata for {sorted(missing)}")
    CACHE.write_text(json.dumps(found, indent=1))
    return found


def main() -> None:
    with (DATA / "papers.csv").open(newline="") as f:
        topics = {row["arxiv_id"]: row["topic"] for row in csv.DictReader(f)}
    meta = fetch_arxiv(sorted(topics))

    chunks_per_paper = defaultdict(int)
    sections = defaultdict(dict)  # arxiv_id -> {section: [first_page, n_chunks]} in reading order
    for line in (DATA / "chunks.jsonl").open():
        chunk = json.loads(line)
        chunks_per_paper[chunk["arxiv_id"]] += 1
        entry = sections[chunk["arxiv_id"]].setdefault(chunk["section"], [chunk["page_start"], 0])
        entry[1] += 1

    DB_PATH.unlink(missing_ok=True)
    db = sqlite3.connect(DB_PATH)
    db.executescript(SCHEMA)
    author_ids: dict[str, int] = {}
    for arxiv_id, topic in topics.items():
        m = meta[arxiv_id]
        with pymupdf.open(DATA / "pdfs" / f"{arxiv_id}.pdf") as doc:
            pages = doc.page_count
        db.execute(
            "INSERT INTO papers VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (arxiv_id, m["title"], topic, m["published"], int(m["published"][:4]), int(m["published"][5:7]),
             m["primary_category"], ",".join(m["categories"]), len(m["authors"]), pages, m["comment"],
             m["abstract"], chunks_per_paper[arxiv_id], len(sections[arxiv_id])),
        )
        for position, name in enumerate(m["authors"], start=1):
            if name not in author_ids:
                author_ids[name] = db.execute("INSERT INTO authors (name) VALUES (?)", (name,)).lastrowid
            db.execute("INSERT INTO paper_authors VALUES (?,?,?)", (arxiv_id, author_ids[name], position))
        for section, (first_page, n) in sections[arxiv_id].items():
            db.execute("INSERT INTO sections VALUES (?,?,?,?)", (arxiv_id, section, first_page, n))
    db.commit()

    counts = {t: db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("papers", "authors", "paper_authors", "sections")}
    db.close()
    print(f"Wrote {DB_PATH} ({DB_PATH.stat().st_size / 1024:.0f} KB): {counts}")


if __name__ == "__main__":
    main()
