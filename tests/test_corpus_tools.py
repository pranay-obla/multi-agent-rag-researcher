import json

import pytest

from src.tools.corpus_tools import _without_overlap, fetch_paper, get_paper, resolve_paper, search, search_papers


@pytest.mark.parametrize(
    "name, arxiv_id",
    [
        ("ReAct", "2210.03629"),
        ("self rag", "2310.11511"),
        ("swe bench", "2310.06770"),
        ("tau-bench", "2406.12045"),
        ("2309.15217", "2309.15217"),
        ("Agent Workflow Memory", "2409.07429"),
    ],
)
def test_resolve_paper_by_name_or_id(name, arxiv_id):
    assert resolve_paper(name) == (arxiv_id, [])


def test_ambiguous_name_returns_suggestions():
    arxiv_id, suggestions = resolve_paper("memory")
    assert arxiv_id is None
    assert len(suggestions) >= 3


def test_unknown_paper_or_id():
    assert resolve_paper("2399.99999") == (None, [])
    assert "error" in fetch_paper("A Paper About Cats That Does Not Exist")


def test_overlap_between_chunks_is_removed():
    shared = "the retriever returns the top five passages"
    assert _without_overlap(f"Earlier text. {shared}", f"{shared} and the reader answers.") == " and the reader answers."
    # Overlaps under 20 characters are treated as coincidence and kept.
    assert _without_overlap("ends with the model", "the model is small") == "the model is small"


def test_get_whole_paper_in_reading_order():
    paper = fetch_paper("ReAct")
    assert paper["arxiv_id"] == "2210.03629"
    assert paper["truncated"] is False
    text = paper["text"]
    assert text.index("## Abstract") < text.index("## 1 Introduction") < text.index("## 3.1 Setup")


def test_get_section_by_number_includes_subsections():
    paper = fetch_paper("2310.11511", "3")
    headings = [line for line in paper["text"].splitlines() if line.startswith("## ")]
    assert headings and all(h.startswith("## 3") for h in headings)


def test_long_paper_is_cut_with_outline():
    paper = fetch_paper("2309.07864")  # ~45K-token survey
    assert paper["truncated"] is True
    assert len(paper["outline"]) > 20


def test_missing_section_lists_the_outline():
    result = fetch_paper("ReAct", "99")
    assert "error" in result and "1 Introduction" in result["outline"]


@pytest.mark.network
def test_search_finds_the_right_paper_with_citations():
    hits = search("How does Self-RAG decide when to retrieve?", k=3)
    assert hits[0]["arxiv_id"] == "2310.11511"
    assert hits[0]["citation"].startswith("[arXiv:2310.11511, ")


@pytest.mark.network
def test_search_can_be_limited_to_one_paper():
    hits = search("evaluation metrics", k=4, arxiv_id="2309.15217")
    assert {h["arxiv_id"] for h in hits} == {"2309.15217"}


@pytest.mark.network
def test_langchain_tools_return_json():
    assert json.loads(search_papers.invoke({"query": "tree of thoughts search", "k": 2}))[0]["arxiv_id"] == "2305.10601"
    assert json.loads(get_paper.invoke({"paper": "Toolformer", "section": "1"}))["arxiv_id"] == "2302.04761"
