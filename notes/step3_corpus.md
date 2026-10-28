# Step 3: Corpus and chunking (2026-10-19)

## Paper list

- `data/papers.csv`: 94 papers, 10 topic tags (reasoning, tool-use, rag, multi-agent, memory, planning,
  benchmarks, coding, survey, safety). 86 drafted from memory + 8 from 2026.
- Every ID checked with `scripts/verify_papers.py` (arXiv API `id_list`, title similarity ≥ 0.85).
  Negative test: a made-up ID came back NOT FOUND and a real ID with the wrong title came back MISMATCH (exit 1).
- 2026 additions: `notes/search_recent_papers.py` searched arXiv (8 queries, 2026 date range) and Hugging Face
  Papers (10 bulk searches), ranked by Hugging Face upvotes, then one pick per area. Semantic Scholar citation
  counts were the first choice but returned HTTP 429 on every attempt; OpenAlex returned the wrong paper for
  ReAct's arXiv DOI. Per-paper Hugging Face lookups (705 requests) also hit 429, so bulk search replaced them.
  The MCP-vs-A2A comparison paper has 0 upvotes and was chosen for relevance.

## Download

`scripts/download_pdfs.py`: export.arxiv.org, 3 s between requests. 94/94 downloaded, 0 failures, 357 MB,
~12 s per paper including the delay.

## Extractor comparison (`notes/compare_extractors.py`)

| Paper | Layout | pypdf | PyMuPDF |
|---|---|---|---|
| ReAct 2210.03629 | single column, 33 pp | 0.41 s, 33,682 tokens | 0.09 s, 34,148 tokens |
| LATS 2310.04406 | ICML two-column, 23 pp | 0.65 s, 25,699 tokens | 0.07 s, 25,700 tokens |
| CoVe 2309.11495 | ACL two-column, 19 pp | 0.20 s, 12,771 tokens | 0.03 s, 12,787 tokens |

Same reading order on two-column pages and the same defects in both:
- ligature characters (`ﬁ`), 103 in ReAct: fix with NFKC normalization
- line-end hyphenation (`tradition-\nally`) , 219 in LATS: rejoin
- figure axis labels as one-number-per-line runs → drop runs of short numeric lines
- footnotes / figure captions spliced mid-sentence → not reliably fixable; accepted

## Corpus stats (`notes/corpus_stats.py`, PyMuPDF + NFKC + de-hyphenation)

| Part | Tokens (cl100k) | Median per paper |
|---|---|---|
| Main text | 1,099,738 | 9,781 |
| References | 461,418 | 4,013 |
| Appendices | 918,023 | 7,072 |

2,866 pages total, median 26, max 118. References heading found in 94/94 (first standalone
"References"/"Bibliography" line after the first 10% of the text; a 30% cutoff missed three papers with long appendices).
The appendix boundary heuristic misfired on 11/94 papers (matched author initials such as "H. Wallach," inside the
reference list), so the appendix numbers above are approximate.

## Chunker results (`src/rag/chunking.py`, measured by `notes/chunk_quality.py`)

`python -m src.rag.chunking` → `data/chunks.jsonl` + `data/chunk_report.json` (no embedding yet), ~1 minute.

| Metric | Result |
|---|---|
| Chunks | 2,701 from 94 papers; median 376 tokens, max 602, 90 (3.3%) under 100 tokens |
| End of main text | References heading in 92 papers, first appendix heading in 2 (MRKL, CAMEL put appendices before the bibliography), not found in 0 |
| Headings detected | 1,519 (median 14 per paper) |
| Papers where heading detection failed (< 3 headings) | 0 / 94 |
| Papers missing a top-level numbered heading | 2 / 94 (Agentless: "3" split from its title, still labeled "Approach"; agent survey: "4" folded into the next section) |
| Chunks with no detected section ("Front matter") | 102 (3.8%), all on pages 1-2 (title, authors, abstract) |

Problems found and fixed while iterating (each measured on all 94 papers):
1. IEEE papers (RAG survey, LLM+P): body-size Roman headings ("II. RELATED WORK") → recognized by pattern.
2. SayCan: a missed "1 Introduction" kept the whole paper in front matter → front matter also ends at the first numbered heading / after page 1.
3. "REFERENCES Michael Ahn, ..." in one block (3 papers kept their bibliographies) → test the first line of each block.
4. LangChain `add_start_index` returned -1 for ~12% of chunks (overlap in tokens subtracted from a character offset) → own forward search for chunk positions.
5. Headings grouped with neighbouring lines (SayCan) → split blocks at font size/weight changes, keeping a bare section number with its title.
6. A table row "75.4 Leetcode Hard" read as section 75 → section numbers may only advance by ≤ 2.
7. Mem0: body text set at 10.8/10.9/11.0 pt made ordinary lines look "larger" (66 headings) → 0.5 pt size buckets, heading sizes must cover < 5% of characters, titles can't start lowercase.
8. CAMEL/MRKL appendices before references → stop at the first appendix heading ("A ...", "Appendix").
9. Figure labels in large type ("ResNet", "Transformer") as headings → numbered papers only accept standard unnumbered names (Abstract, Limitations, Impact Statement, ...).
10. ICLR subsections ("3.1 SETUP", body-size small caps) missed → numbered all-caps lines count as headings (+119 headings).
Also: acknowledgements/author-contribution sections dropped; section tails under 100 tokens merged into the previous chunk.

Known, accepted limitations:
- Unnumbered run-in paragraph headings ("Domains") are not detected; those chunks carry the parent section label.
- De-hyphenation also removes real hyphens at line ends ("open-domain" → "opendomain").
- Footnotes and figure captions can still be spliced mid-paragraph; small-caps titles can come out spaced ("Reac T").

## Decisions

| Choice | Decision | Why |
|---|---|---|
| Chunk size | ~512 tokens, 15% overlap (~2,500 chunks) | 1-2 paragraphs per chunk keeps retrieved context on-topic; top-5 ≈ 2.5K tokens of context |
| Boundaries | Section-aware: split within detected sections; store section + page on each chunk | Citations like `[ReAct §3.2, p.4]`; fallback to page-only when no heading is detected |
| Content kept | Main text only (cut at References) | Reliable boundary (94/94); avoids few-shot prompt noise in appendices |
| Extractor | PyMuPDF | Same text as pypdf, 5-9× faster, font size/bold available for heading detection; only used at ingest time |
| Embeddings | OpenAI text-embedding-3-small | ~$0.02 for the main text |
| Vector store | Chroma, embedded, index baked into the image | No extra service or key |

## Later changes

- Citations use the format `[arXiv:<id>, <section>, p.<page>]` (for example `[arXiv:2210.03629, 3.1 Setup, p.4]`),
  not the `[ReAct §3.2, p.4]` sketched above.
