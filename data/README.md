# Data

Everything needed to build the search index and answer metadata questions. The PDFs (357 MB) and the index are not in
the repository, but you can rebuild both. The steps are in the [main README](../README.md#4-build-the-search-index).

| File | Contents |
|---|---|
| `papers.csv` | The 94 arXiv IDs, each with a topic and the title I expected |
| `papers_verified.csv` | The same papers with the official title, first author, date and category from arXiv |
| `pdf_versions.csv` | Exact arXiv version, page count, size, SHA-256 and download date of every PDF |
| `arxiv_metadata.json` | Cached arXiv API results: authors, abstracts, dates, categories |
| `chunks.jsonl` | The 2,701 text chunks, one JSON object per line |
| `chunk_report.json` | The headings found in each paper, how many chunks it has, and where its main text ended |
| `papers.db` | SQLite database used by the Data agent |

## Chunks

Chunks have a median of 376 tokens and a maximum of 602. The target size is 512, but chunks never cross a section
boundary, so short sections give short chunks. Each line looks like this:

```json
{
  "chunk_id": "2201.11903#000",
  "arxiv_id": "2201.11903",
  "title": "Chain-of-Thought Prompting Elicits Reasoning in Large Language Models",
  "topic": "reasoning",
  "section": "Front matter",
  "section_detected": false,
  "page_start": 1,
  "page_end": 1,
  "n_tokens": 541,
  "text": "..."
}
```

References and appendices were removed. Text before the first detected heading is labeled "Front matter".

## The database

| Table | Rows | Contents |
|---|---|---|
| `papers` | 94 | Title, topic, date, categories, author count, page count, abstract, chunk and section counts |
| `authors` | 791 | One row per name |
| `paper_authors` | 927 | Which author wrote which paper, and in what position |
| `sections` | 1,503 | Each paper's headings, with first page and chunk count |

Authors are matched by name as written on arXiv, so one person with two spellings appears twice, and two people with
the same name are merged.

You can query it directly:

```bash
sqlite3 data/papers.db "SELECT topic, COUNT(*) FROM papers GROUP BY topic ORDER BY 2 DESC"
```

## Rights

The paper text belongs to its authors and is subject to each paper's license on arXiv. The MIT License for this
repository covers only the code.
