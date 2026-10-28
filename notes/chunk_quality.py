"""Measure heading-detection quality of data/chunks.jsonl + data/chunk_report.json.

A paper counts as a heading-detection failure when fewer than 3 headings were found in its main text.
For numbered headings, gaps in the top-level sequence (1, 2, 4 -> 3 missing) estimate missed headings.

Usage: python notes/chunk_quality.py
"""

import collections
import json
import re
import statistics
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
chunks = [json.loads(line) for line in (ROOT / "data" / "chunks.jsonl").open()]
reports = json.loads((ROOT / "data" / "chunk_report.json").read_text())

print(f"{len(chunks)} chunks from {len(reports)} papers")
tokens = [c["n_tokens"] for c in chunks]
print(f"chunk tokens: median {statistics.median(tokens):.0f}, min {min(tokens)}, max {max(tokens)}, "
      f"under 100 tokens: {sum(t < 100 for t in tokens)}")

cuts = collections.Counter(r["cut"] for r in reports)
print(f"\nMain text ended at: {dict(cuts)}; no boundary found: {[r['arxiv_id'] for r in reports if not r['cut']]}")
print(f"Cut at appendix heading: {[r['arxiv_id'] for r in reports if r['cut'] == 'appendix']}")

counts = {r["arxiv_id"]: len(r["headings"]) for r in reports}
failed = sorted((n, i) for i, n in counts.items() if n < 3)
print(f"Headings per paper: median {statistics.median(counts.values()):.0f}, min {min(counts.values())}, max {max(counts.values())}")
print(f"Heading detection FAILED (<3 headings): {len(failed)}/{len(reports)} -> {failed}")

gaps = {}
for r in reports:
    tops = sorted({int(m.group(1)) for h in r["headings"] if (m := re.match(r"(\d{1,2})(\s|\.)", h))})
    if tops:
        missing = sorted(set(range(1, max(tops) + 1)) - set(tops))
        if missing:
            gaps[r["arxiv_id"]] = missing
numbered = sum(1 for r in reports if any(re.match(r"\d", h) for h in r["headings"]))
print(f"Papers with numbered headings: {numbered}; with gaps in top-level numbers: {len(gaps)} -> {gaps}")

undetected = [c for c in chunks if not c["section_detected"]]
late_front = [c for c in undetected if c["page_start"] > 2]
print(f"\nChunks labeled 'Front matter': {len(undetected)} ({len(undetected) / len(chunks):.1%}); "
      f"of those starting after page 2: {len(late_front)} ({len(late_front) / len(chunks):.1%})")

per_paper = collections.Counter(c["arxiv_id"] for c in chunks)
print("Most chunks per paper:", per_paper.most_common(5))
