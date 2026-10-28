"""Scripted chat model and fake tools for testing the graph without calling real providers."""

import asyncio
import json
from dataclasses import dataclass

import httpx
import openai
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, AIMessageChunk
from langchain_core.outputs import ChatGeneration, ChatGenerationChunk, ChatResult
from langchain_core.tools import StructuredTool
from pydantic import Field


@dataclass
class Sleep:
    seconds: float


def provider_down() -> openai.APIConnectionError:
    """A real provider exception type, as the SDK raises when the API is unreachable."""
    return openai.APIConnectionError(request=httpx.Request("POST", "https://api.example.invalid/v1"))


def plan(*steps: tuple[str, str], reason: str = "test plan") -> AIMessage:
    return AIMessage(json.dumps({"steps": [{"agent": a, "task": t} for a, t in steps], "reason": reason}))


def tool_call(name: str, args: dict, call_id: str = "call_1") -> AIMessage:
    return AIMessage("", tool_calls=[{"name": name, "args": args, "id": call_id, "type": "tool_call"}])


class ScriptedModel(BaseChatModel):
    """Returns (or raises) the scripted items in order and records every prompt it was sent."""

    script: list = Field(default_factory=list)
    prompts: list = Field(default_factory=list)

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def bind_tools(self, tools, **kwargs):
        return self

    def _next(self, messages):
        self.prompts.append(messages)
        if not self.script:
            raise AssertionError("ScriptedModel ran out of scripted responses")
        item = self.script.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        return ChatResult(generations=[ChatGeneration(message=self._next(messages))])

    async def _agenerate(self, messages, stop=None, run_manager=None, **kwargs):
        if self.script and isinstance(self.script[0], Sleep):
            await asyncio.sleep(self.script.pop(0).seconds)
        return ChatResult(generations=[ChatGeneration(message=self._next(messages))])

    async def _astream(self, messages, stop=None, run_manager=None, **kwargs):
        """Stream like a real provider: text word by word, then any tool calls as tool-call chunks."""
        if self.script and isinstance(self.script[0], Sleep):
            await asyncio.sleep(self.script.pop(0).seconds)
        message = self._next(messages)
        words = message.content.split(" ") if message.content else []
        for i, word in enumerate(words):
            yield ChatGenerationChunk(message=AIMessageChunk(content=word + (" " if i < len(words) - 1 else "")))
        if message.tool_calls:
            yield ChatGenerationChunk(message=AIMessageChunk(content="", tool_call_chunks=[
                {"name": c["name"], "args": json.dumps(c["args"]), "id": c["id"], "index": i}
                for i, c in enumerate(message.tool_calls)]))


HIT = {"citation": "[arXiv:2210.03629, 3.1 Setup, p.4]", "chunk_id": "2210.03629#015", "arxiv_id": "2210.03629",
       "title": "ReAct: Synergizing Reasoning and Acting in Language Models", "section": "3.1 Setup",
       "pages": [4, 4], "score": 0.71, "text": "ReAct interleaves reasoning traces and actions."}


def fake_tools(**overrides) -> dict:
    """The six tools the workers expect, with canned results; pass name=callable to override one."""
    def search_papers(query: str, k: int = 5, arxiv_id: str | None = None) -> str:
        return json.dumps([HIT])

    def get_paper(paper: str, section: str | None = None) -> str:
        return json.dumps({"arxiv_id": "2210.03629", "title": HIT["title"], "outline": ["1 Introduction"],
                           "truncated": False, "text": "## 1 Introduction (p.1)\nReAct ..."})

    def describe_schema() -> str:
        return "CREATE TABLE papers (arxiv_id TEXT, topic TEXT)"

    def run_sql(sql: str) -> str:
        return json.dumps({"sql": sql, "columns": ["n"], "rows": [[18]], "row_count": 1, "truncated": False})

    def tavily_search(query: str) -> str:
        return json.dumps({"query": query, "results": [{"url": "https://news.example/a2a", "title": "A2A"}]})

    def tavily_extract(urls: list[str]) -> str:
        return json.dumps({"results": [{"url": urls[0], "content": "..."}], "failed": []})

    functions = {f.__name__: f for f in (search_papers, get_paper, describe_schema, run_sql, tavily_search, tavily_extract)}
    functions.update(overrides)
    return {name: StructuredTool.from_function(func=fn, name=name, description=f"fake {name}")
            for name, fn in functions.items()}
