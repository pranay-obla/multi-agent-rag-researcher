# Step 4: Embedding and Chroma index (2026-10-19)

## Setup

- `src/rag/ingest.py` embeds `data/chunks.jsonl` (2,701 chunks) with OpenAI `text-embedding-3-small` via
  LangChain `OpenAIEmbeddings`, batches of 256, into embedded Chroma (`chromadb` 1.5.9, `PersistentClient`,
  cosine HNSW, `CHROMA_PERSIST_DIR` default `chroma_index/`). Each run rebuilds the collection from scratch.
- Documents = plain chunk text; metadata = arxiv_id, title, topic, section, section_detected, page_start,
  page_end, n_tokens. Chroma's default local embedding function is disabled (vectors come from OpenAI).
- `src/rag/retriever.py`: `PaperRetriever(variant, k).search(query)` → hits with cosine similarity and a
  citation string such as `[arXiv:2310.11511, 3.3 Self-rag Inference, p.6]`.

## Variants compared

| Variant | Embedded text | Tokens | Cost | Build time |
|---|---|---|---|---|
| plain | chunk text | 939,303 | $0.019 | 42 s |
| header | `Paper: <title>\nSection: <section>\n\n<chunk text>` | 1,011,899 | $0.020 | 17 s |

Both collections together: 119 MB on disk.

## Spot checks (`notes/spot_check_retrieval.py`, 12 questions, k = 5)

Development checks only; not the RAGAS test set. Six questions name the paper or method ("How does Self-RAG
decide when to retrieve?"), six only describe the idea ("What are the common failure modes when several LLM
agents collaborate?"). A hit = a chunk from the expected paper.

| Variant | hit@1 | hit@5 | MRR | hit@1 named | hit@1 described | Median retrieval latency |
|---|---|---|---|---|---|---|
| plain | 10/12 | 11/12 | 0.86 | 6/6 | 4/6 | 0.21 s |
| header | 12/12 | 12/12 | 1.00 | 6/6 | 6/6 | 0.20 s |

Plain missed "common failure modes when several LLM agents collaborate" entirely (top 5) and ranked SWE-bench
3rd for "benchmark where agents must resolve real GitHub issues". With the header both came first, because the
titles ("Why Do Multi-Agent LLM Systems Fail?", "SWE-bench: Can Language Models Resolve Real-World GitHub
Issues?") are themselves summaries of the paper.

Observations to carry forward:
- Twelve questions is a small sample; RAGAS on the real test set is the proper measurement.
- Right paper, not always the best section: for Self-RAG the top hit was "5.2 Analysis"; the section that
  explains the retrieval decision ("3.3 Self-RAG Inference") was 3rd.
- All top-5 hits often come from one paper. Questions that compare papers may need diversified retrieval (e.g.
  max-marginal relevance or a per-paper cap). Revisit when building the Research agent.
- Retrieval latency (query embedding + Chroma) ≈ 0.2 s from the laptop; most of it is the OpenAI embedding call.

## Later changes

- After the comparison the `papers_plain` collection was deleted. Before deployment the index was rebuilt from scratch
  with the header variant only (about 60 MB on disk; the old folder kept the deleted collection's space).
- Diversified retrieval (MMR or a per-paper cap) was not added. The Research agent can search inside one paper
  (`arxiv_id`), and the RAGAS context recall of the deployed system is 0.93 (`docs/evaluation.md`).
- `search_papers` results now include each hit's `chunk_id`, which links citations back to their source chunks.
