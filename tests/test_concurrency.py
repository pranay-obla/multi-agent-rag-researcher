"""Regression test: agents call search_papers in parallel threads. On a cold start, creating the Chroma
client from several threads at once failed inside chromadb (seen in the end-to-end run, 2026-10-20).
Runs in a fresh interpreter so the start really is cold."""

import subprocess
import sys

import pytest

from tests.conftest import ROOT

SCRIPT = """
import sys
sys.path.insert(0, ".")
from concurrent.futures import ThreadPoolExecutor
from dotenv import load_dotenv
load_dotenv(".env")
from src.tools.corpus_tools import search
with ThreadPoolExecutor(4) as pool:
    results = list(pool.map(lambda q: search(q, k=2), ["ReAct", "Self-RAG", "MemGPT", "Toolformer"]))
print(sum(len(r) for r in results))
"""


@pytest.mark.network
def test_parallel_searches_on_cold_start():
    done = subprocess.run([sys.executable, "-c", SCRIPT], cwd=ROOT, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr[-800:]
    assert done.stdout.strip() == "8"
