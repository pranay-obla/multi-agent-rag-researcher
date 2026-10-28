"""Record exactly which PDF of each paper the corpus was built from, in data/pdf_versions.csv.

arXiv prints a stamp in the margin of page 1 such as "arXiv:2210.03629v3 [cs.CL] 10 Mar 2023". For every
paper in data/papers.csv this reads the version from that stamp and records the page count, file size,
SHA-256 and the day the file was downloaded (its modification date). scripts/download_pdfs.py then fetches
those exact versions and compares the checksums, so a rebuilt corpus matches this one.

Usage: python scripts/record_corpus_versions.py      (needs the PDFs in data/pdfs/)
"""

import csv
import datetime
import hashlib
import re
import sys
from pathlib import Path

import pymupdf

PROJECT_DIR = Path(__file__).resolve().parent.parent
PAPERS_CSV = PROJECT_DIR / "data" / "papers.csv"
PDF_DIR = PROJECT_DIR / "data" / "pdfs"
VERSIONS_CSV = PROJECT_DIR / "data" / "pdf_versions.csv"
STAMP = re.compile(r"arXiv:(\d{4}\.\d{4,5})(v\d+)")


def stamped_version(doc: pymupdf.Document, arxiv_id: str) -> str:
    """The version in arXiv's stamp on the first two pages, or "" if the PDF carries no stamp."""
    for page_number in range(min(2, doc.page_count)):
        for match in STAMP.finditer(doc[page_number].get_text()):
            if match.group(1) == arxiv_id:
                return match.group(2)
    return ""


def main() -> int:
    with PAPERS_CSV.open(newline="") as f:
        ids = [row["arxiv_id"] for row in csv.DictReader(f)]

    rows, missing, unstamped = [], [], []
    for arxiv_id in ids:
        path = PDF_DIR / f"{arxiv_id}.pdf"
        if not path.exists():
            missing.append(arxiv_id)
            continue
        body = path.read_bytes()
        with pymupdf.open(path) as doc:
            version, pages = stamped_version(doc, arxiv_id), doc.page_count
        if not version:
            unstamped.append(arxiv_id)
        downloaded = datetime.datetime.fromtimestamp(path.stat().st_mtime, datetime.timezone.utc).date()
        rows.append({"arxiv_id": arxiv_id, "version": version, "pages": pages, "bytes": len(body),
                     "sha256": hashlib.sha256(body).hexdigest(), "downloaded_utc": downloaded.isoformat()})

    if rows:
        with VERSIONS_CSV.open("w", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
    print(f"{len(rows)} PDFs recorded in {VERSIONS_CSV.relative_to(PROJECT_DIR)}")
    print(f"download dates (UTC): {sorted({r['downloaded_utc'] for r in rows})}")
    print(f"no version stamp: {unstamped or 'none'}; missing PDFs: {missing or 'none'}")
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
