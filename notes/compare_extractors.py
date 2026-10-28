"""Run pypdf and PyMuPDF on the same PDFs and compare speed and text quality.

Writes each extraction to notes/extract_samples/<arxiv_id>.<library>.txt for side-by-side reading.
Usage: python notes/compare_extractors.py data/pdfs/2004.04906.pdf [more PDFs...]
"""

import re
import sys
import time
from pathlib import Path

import pymupdf
import tiktoken
from pypdf import PdfReader

OUT_DIR = Path(__file__).resolve().parent / "extract_samples"
ENCODING = tiktoken.get_encoding("cl100k_base")  # tokenizer used by text-embedding-3-small


def with_pypdf(path: Path) -> list[str]:
    return [page.extract_text() or "" for page in PdfReader(path).pages]


def with_pymupdf(path: Path) -> list[str]:
    with pymupdf.open(path) as doc:
        return [page.get_text("text") for page in doc]


def quality(text: str) -> dict:
    lines = [line for line in text.splitlines() if line.strip()]
    return {
        "chars": len(text),
        "tokens": len(ENCODING.encode(text, disallowed_special=())),
        # words split across lines by hyphenation, e.g. "retriev-\nal"
        "hyphen_breaks": len(re.findall(r"[a-z]-\n[a-z]", text)),
        # ligatures that break exact-match search, e.g. "ﬁ" instead of "fi"
        "ligatures": len(re.findall(r"[ﬀ-ﬆ]", text)),
        # glued words from missing spaces, e.g. "retrievalaugmented" (long lowercase runs)
        "glued_words": len(re.findall(r"\b[a-z]{25,}\b", text)),
        "short_lines_pct": round(100 * sum(len(line) < 20 for line in lines) / max(len(lines), 1)),
    }


def main() -> None:
    OUT_DIR.mkdir(exist_ok=True)
    for arg in sys.argv[1:]:
        path = Path(arg)
        print(f"\n== {path.stem}")
        for name, extract in [("pypdf", with_pypdf), ("pymupdf", with_pymupdf)]:
            start = time.perf_counter()
            pages = extract(path)
            elapsed = time.perf_counter() - start
            text = "\n".join(pages)
            (OUT_DIR / f"{path.stem}.{name}.txt").write_text(text)
            stats = quality(text)
            print(f"  {name:8} {len(pages):3d} pages {elapsed:6.2f}s  " + "  ".join(f"{k}={v}" for k, v in stats.items()))


if __name__ == "__main__":
    main()
