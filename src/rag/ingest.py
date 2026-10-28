"""Embed data/chunks.jsonl into an embedded Chroma index.

Two variants of the text that gets embedded (compared in notes/step4_index.md):
- plain:  the chunk text only
- header: "Paper: <title>\\nSection: <section>\\n\\n<chunk text>"
Both variants store the plain chunk text as the document and the citation fields (paper, section,
pages) as metadata, so the only difference between them is the vectors.

The header variant is the default: it retrieved the right paper first on 12/12 spot checks vs 10/12
for plain (notes/step4_index.md). Re-running rebuilds the collection from scratch, so the index always
matches chunks.jsonl.

Usage:
    python -m src.rag.ingest                      # header variant
    python -m src.rag.ingest --variant plain      # only for re-running the comparison
"""

import argparse
import json
import os
import time
from pathlib import Path

import chromadb
import tiktoken
from dotenv import load_dotenv
from langchain_openai import OpenAIEmbeddings

CHUNKS_PATH = Path("data/chunks.jsonl")  # produced by `python -m src.rag.chunking`
COLLECTIONS = {"header": "papers_header", "plain": "papers_plain"}
BATCH_SIZE = 256
EMBEDDING_PRICE_PER_M = 0.02  # text-embedding-3-small, USD per 1M tokens (checked 2026-10-19)


def chroma_dir() -> str:
    return os.environ.get("CHROMA_PERSIST_DIR", "chroma_index")


def embedding_model() -> str:
    return os.environ.get("OPENAI_EMBEDDING_MODEL", "text-embedding-3-small")


def embedding_text(chunk: dict, variant: str) -> str:
    if variant == "plain":
        return chunk["text"]
    return f"Paper: {chunk['title']}\nSection: {chunk['section']}\n\n{chunk['text']}"


def metadata(chunk: dict) -> dict:
    return {key: chunk[key] for key in ("arxiv_id", "title", "topic", "section", "section_detected", "page_start", "page_end", "n_tokens")}


def build(variant: str, chunks: list[dict], client: chromadb.ClientAPI, embeddings: OpenAIEmbeddings) -> dict:
    name = COLLECTIONS[variant]
    if name in [c.name for c in client.list_collections()]:
        client.delete_collection(name)
    collection = client.create_collection(
        name,
        configuration={"hnsw": {"space": "cosine"}},
        embedding_function=None,  # vectors come from OpenAI; don't let Chroma load its default local model
        metadata={"embedding_model": embedding_model(), "variant": variant},
    )
    encoding = tiktoken.get_encoding("cl100k_base")
    texts = [embedding_text(chunk, variant) for chunk in chunks]
    tokens = sum(len(encoding.encode(text, disallowed_special=())) for text in texts)

    start = time.perf_counter()
    for i in range(0, len(chunks), BATCH_SIZE):
        batch = chunks[i : i + BATCH_SIZE]
        collection.add(
            ids=[chunk["chunk_id"] for chunk in batch],
            embeddings=embeddings.embed_documents(texts[i : i + BATCH_SIZE]),
            documents=[chunk["text"] for chunk in batch],
            metadatas=[metadata(chunk) for chunk in batch],
        )
    return {
        "variant": variant,
        "collection": name,
        "chunks": collection.count(),
        "tokens": tokens,
        "cost_usd": round(tokens / 1e6 * EMBEDDING_PRICE_PER_M, 4),
        "seconds": round(time.perf_counter() - start, 1),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--variant", choices=sorted(COLLECTIONS), action="append")
    args = parser.parse_args()
    args.variant = args.variant or ["header"]

    load_dotenv()
    chunks = [json.loads(line) for line in CHUNKS_PATH.open()]
    client = chromadb.PersistentClient(path=chroma_dir())
    embeddings = OpenAIEmbeddings(model=embedding_model())
    for variant in args.variant:
        print(json.dumps(build(variant, chunks, client, embeddings)))


if __name__ == "__main__":
    main()
