"""Corpus-wide extraction stats to inform the chunking decision.

For each PDF: extract text (PyMuPDF; same text as pypdf in the comparison, faster), apply light
cleanup (ligatures, line-end hyphenation), then locate the references section and split the paper
into body / references / after-references (appendix). Reports tokens per part and how many chunks
different chunk sizes would produce.

Usage: python notes/corpus_stats.py data/pdfs
"""

import re
import statistics
import sys
import unicodedata
from pathlib import Path

import pymupdf
import tiktoken

ENCODING = tiktoken.get_encoding("cl100k_base")
# A line that is only a references heading, optionally numbered: "References", "7 REFERENCES", "Bibliography"
REFS_HEADING = re.compile(r"^\s*(\d+\.?\s*)?(references|bibliography|literature cited)\s*$", re.I | re.M)
# First appendix heading after the references: "A Appendix", "Appendix A", "A. Prompts", "Supplementary Material"
APPENDIX_HEADING = re.compile(r"^\s*(appendix\b.*|appendices|supplementary material.*|[A-H]\.?\s+[A-Z][\w ,:&-]{2,60})\s*$", re.M)
CHUNK_SIZES = [256, 512, 800, 1200]


def tokens(text: str) -> int:
    return len(ENCODING.encode(text, disallowed_special=()))


def clean(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)  # "ﬁ" -> "fi"
    return re.sub(r"(\w)-\n(\w)", r"\1\2", text)  # "retriev-\nal" -> "retrieval"


def split_parts(text: str) -> tuple[str, str, str]:
    # First standalone references heading after the opening 10% of the text (skips title-page matches).
    # Papers with long appendices put references as early as ~17% of the text, so no higher cutoff.
    candidates = [m for m in REFS_HEADING.finditer(text) if m.start() > 0.1 * len(text)]
    if not candidates:
        return text, "", ""
    refs_start = candidates[0].start()
    after = text[refs_start:]
    appendix = APPENDIX_HEADING.search(after, pos=200)
    if not appendix:
        return text[:refs_start], after, ""
    return text[:refs_start], after[: appendix.start()], after[appendix.start() :]


def main() -> None:
    pdf_dir = Path(sys.argv[1])
    rows = []
    for pdf in sorted(pdf_dir.glob("*.pdf")):
        with pymupdf.open(pdf) as doc:
            text = clean("\n".join(page.get_text("text") for page in doc))
            pages = doc.page_count
        body, refs, appendix = split_parts(text)
        rows.append((pdf.stem, pages, tokens(body), tokens(refs), tokens(appendix), bool(refs)))

    print(f"{len(rows)} papers")
    no_refs = [r[0] for r in rows if not r[5]]
    print(f"References section found in {len(rows) - len(no_refs)}; not found in: {no_refs}")
    for label, idx in [("pages", 1), ("body tokens", 2), ("reference tokens", 3), ("appendix tokens", 4)]:
        values = [r[idx] for r in rows]
        print(f"{label:17} total {sum(values):>9,}  median {statistics.median(values):>7,.0f}  max {max(values):>7,}")
    largest = sorted(rows, key=lambda r: r[2] + r[4], reverse=True)[:6]
    print("Largest papers (body + appendix tokens):", ", ".join(f"{r[0]} {r[2] + r[4]:,}" for r in largest))

    keep_body = sum(r[2] for r in rows)
    keep_all = keep_body + sum(r[4] for r in rows)
    print("\nEstimated chunks (15% overlap):")
    for size in CHUNK_SIZES:
        stride = size * 0.85
        print(f"  {size:5d}-token chunks: body only ~{keep_body / stride:,.0f}   body + appendix ~{keep_all / stride:,.0f}")
    print(f"\nEmbedding cost for body + appendix at $0.02/1M tokens: ${keep_all / 1e6 * 0.02:.3f}")


if __name__ == "__main__":
    main()
