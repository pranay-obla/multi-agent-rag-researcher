"""Top-k retrieval over the Chroma index built by src/rag/ingest.py."""

from dataclasses import dataclass

import chromadb
from langchain_openai import OpenAIEmbeddings

from src.rag.ingest import COLLECTIONS, chroma_dir, embedding_model


@dataclass
class Hit:
    chunk_id: str
    arxiv_id: str
    title: str
    section: str
    page_start: int
    page_end: int
    score: float  # cosine similarity, 1.0 = identical direction
    text: str

    @property
    def citation(self) -> str:
        pages = f"p.{self.page_start}" if self.page_start == self.page_end else f"pp.{self.page_start}-{self.page_end}"
        return f"[arXiv:{self.arxiv_id}, {self.section}, {pages}]"


class PaperRetriever:
    def __init__(self, variant: str = "header", k: int = 5):
        self.k = k
        self.collection = chromadb.PersistentClient(path=chroma_dir()).get_collection(COLLECTIONS[variant])
        self.embeddings = OpenAIEmbeddings(model=embedding_model())

    def search(self, query: str, k: int | None = None, where: dict | None = None) -> list[Hit]:
        """Top-k chunks by cosine similarity; `where` filters on metadata, e.g. {"arxiv_id": "2210.03629"}."""
        result = self.collection.query(
            query_embeddings=[self.embeddings.embed_query(query)],
            n_results=k or self.k,
            where=where,
            include=["documents", "metadatas", "distances"],
        )
        return [
            Hit(
                chunk_id=chunk_id,
                arxiv_id=meta["arxiv_id"],
                title=meta["title"],
                section=meta["section"],
                page_start=meta["page_start"],
                page_end=meta["page_end"],
                score=round(1 - distance, 4),
                text=document,
            )
            for chunk_id, meta, distance, document in zip(
                result["ids"][0], result["metadatas"][0], result["distances"][0], result["documents"][0]
            )
        ]
