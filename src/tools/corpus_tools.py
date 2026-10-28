"""RAG corpus tools: semantic search (Research agent) and whole-paper/section fetch (Summary agent)."""

import difflib
import json
import re
import threading

from langchain_core.tools import tool

from src.rag.retriever import PaperRetriever
from src.tools.sql_tools import paper_titles

DEFAULT_K = 5
MAX_PAPER_TOKENS = 12_000  # whole surveys run to ~45K tokens; past this the Summary agent gets an outline to pick from


_retriever: PaperRetriever | None = None
_retriever_lock = threading.Lock()


def retriever() -> PaperRetriever:
    """Shared retriever, created once. Agents call tools in parallel threads, and creating Chroma's
    client concurrently on a cold start fails (KeyError / AttributeError inside chromadb), so creation
    is locked; the app also calls this once at startup."""
    global _retriever
    if _retriever is None:
        with _retriever_lock:
            if _retriever is None:
                _retriever = PaperRetriever("header", k=DEFAULT_K)
    return _retriever


def search(query: str, k: int = DEFAULT_K, arxiv_id: str | None = None) -> list[dict]:
    hits = retriever().search(query, k=k, where={"arxiv_id": arxiv_id} if arxiv_id else None)
    return [
        {"citation": h.citation, "chunk_id": h.chunk_id, "arxiv_id": h.arxiv_id, "title": h.title,
         "section": h.section, "pages": [h.page_start, h.page_end], "score": h.score, "text": h.text}
        for h in hits
    ]


def resolve_paper(paper: str) -> tuple[str | None, list[str]]:
    """Map an arXiv ID or (partial) title to an arXiv ID. Returns (id or None, close title matches)."""
    paper = paper.strip()
    titles = paper_titles()
    match = re.search(r"\d{4}\.\d{4,5}", paper)
    if match:
        return (match.group(0) if match.group(0) in titles.values() else None), []
    # Compare without case, spaces or punctuation, so "swe bench" matches "SWE-bench".
    def norm(text: str) -> str:
        return re.sub(r"[^a-z0-9]", "", text.lower().replace("τ", "tau"))  # "$τ$-bench" ~ "tau-bench"

    wanted = norm(paper)
    # Short names like "ReAct" or "Self-RAG" match the part of the title before the colon.
    exact = [t for t in titles if norm(t) == wanted or norm(t.split(":")[0]) == wanted]
    if len(exact) == 1:
        return titles[exact[0]], []
    contains = [t for t in titles if wanted and wanted in norm(t)]
    if len(contains) == 1:
        return titles[contains[0]], []
    close = difflib.get_close_matches(paper, list(titles), n=3, cutoff=0.5)
    return None, contains[:5] or close


def _without_overlap(previous: str, current: str) -> str:
    """Drop the text `current` repeats from the end of `previous` (chunks overlap by ~75 tokens)."""
    for size in range(min(len(previous), len(current), 1500), 19, -1):
        if previous.endswith(current[:size]):
            return current[size:]
    return current


def fetch_paper(paper: str, section: str | None = None, max_tokens: int = MAX_PAPER_TOKENS) -> dict:
    arxiv_id, suggestions = resolve_paper(paper)
    if not arxiv_id:
        return {"error": f"No paper in the corpus matches {paper!r}.", "did_you_mean": suggestions}

    collection = retriever().collection
    got = collection.get(where={"arxiv_id": arxiv_id}, include=["documents", "metadatas"])
    chunks = sorted(zip(got["ids"], got["documents"], got["metadatas"]), key=lambda c: int(c[0].split("#")[1]))
    outline = list(dict.fromkeys(meta["section"] for _, _, meta in chunks))
    if section:
        wanted = section.strip().lower()
        # "3" selects "3 Method", "3.1 Setup", ...; otherwise match on the heading text.
        chunks = [c for c in chunks if c[2]["section"].lower().startswith(wanted + " ") or c[2]["section"].lower().startswith(wanted + ".")
                  or (not wanted[0].isdigit() and wanted in c[2]["section"].lower())]
        if not chunks:
            return {"error": f"No section matching {section!r} in arXiv:{arxiv_id}.", "outline": outline}

    parts, used_tokens, truncated, previous, last_section = [], 0, False, "", None
    for _, text, meta in chunks:
        if used_tokens + meta["n_tokens"] > max_tokens:
            truncated = True
            break
        if meta["section"] != last_section:
            parts.append(f"\n## {meta['section']} (p.{meta['page_start']})\n")
            last_section, previous = meta["section"], ""
        new_text = _without_overlap(previous, text) if previous else text
        parts.append(new_text)
        previous, used_tokens = text, used_tokens + meta["n_tokens"]

    title = chunks[0][2]["title"]
    return {
        "arxiv_id": arxiv_id,
        "title": title,
        "section_filter": section,
        "outline": outline,
        "truncated": truncated,
        "note": "Text stops at the token limit; request specific sections from the outline." if truncated else None,
        "text": "".join(parts).strip(),
    }


@tool
def search_papers(query: str, k: int = DEFAULT_K, arxiv_id: str | None = None) -> str:
    """Semantic search over the full text of 94 AI-agent research papers.

    Returns the k most relevant passages, each with a citation like [arXiv:2210.03629, 3.1 Setup, p.4].
    Pass arxiv_id to search inside one paper only.
    """
    return json.dumps(search(query, k=k, arxiv_id=arxiv_id))


@tool
def get_paper(paper: str, section: str | None = None) -> str:
    """Fetch the text of one paper from the corpus, in reading order, with section headings and pages.

    paper: an arXiv ID (e.g. '2310.11511') or title / short name (e.g. 'Self-RAG').
    section: optional section number or heading (e.g. '3' or 'Experiments'); omit for the whole paper.
    Long papers are cut at ~12K tokens; the result then includes the outline so you can request sections.
    """
    return json.dumps(fetch_paper(paper, section))
