import json

import pytest
from langchain_core.tools import ToolException

from src.tools import tavily_mcp
from src.tools.tavily_mcp import compact, load_tavily_tools, redact

FAKE_KEY = "tvly-THIS-IS-A-FAKE-KEY-123"


def test_redact_removes_plain_and_url_encoded_key(monkeypatch):
    monkeypatch.setenv("TAVILY_API_KEY", "tvly-abc/def+ghi")
    text = "GET https://mcp.tavily.com/mcp/?tavilyApiKey=tvly-abc%2Fdef%2Bghi failed; key tvly-abc/def+ghi"
    assert "abc" not in redact(text)


def test_compact_keeps_results_and_caps_length():
    raw = [{"type": "text", "text": json.dumps({"query": "q", "images": [], "results": [
        {"url": "https://a.example", "title": "A", "content": "x" * 10_000, "score": 0.9, "raw_content": None}]})}]
    data = json.loads(compact("tavily_search", raw))
    assert data["results"][0]["url"] == "https://a.example"
    assert len(data["results"][0]["content"]) == tavily_mcp.MAX_SNIPPET_CHARS


def test_compact_raises_on_tavily_error_payload():
    # Tavily returns errors such as a bad key inside a normal result, not as an MCP error.
    raw = [{"type": "text", "text": json.dumps({"error": "Search failed", "status": 401,
                                                "detail": {"error": "Unauthorized: missing or invalid API key."}})}]
    with pytest.raises(ToolException, match="401"):
        compact("tavily_search", raw)


async def test_guard_caps_results_and_depth():
    from langchain_core.tools import StructuredTool

    seen = {}

    async def fake_search(**kwargs):
        seen.update(kwargs)
        return [{"type": "text", "text": json.dumps({"query": "q", "results": []})}]

    mcp_tool = StructuredTool.from_function(coroutine=fake_search, name="tavily_search", description="fake",
                                            args_schema={"type": "object", "properties": {
                                                "query": {"type": "string"}, "max_results": {"type": "integer"},
                                                "search_depth": {"type": "string"}}})
    await tavily_mcp._guarded(mcp_tool).ainvoke({"query": "q", "max_results": 20, "search_depth": "advanced"})
    assert seen["max_results"] == tavily_mcp.MAX_SEARCH_RESULTS and seen["search_depth"] == "basic"


@pytest.mark.network
async def test_search_and_extract_live():
    tools = await load_tavily_tools()
    assert set(tools) == {"tavily_search", "tavily_extract"}
    output = await tools["tavily_search"].ainvoke({"query": "LangGraph release notes", "max_results": 20})
    if "HTTP 429" in output:  # Tavily rate-limits keys (dev keys especially); not a code failure
        pytest.skip(f"Tavily rate limit: {output[:120]}")
    results = json.loads(output)["results"]
    assert 0 < len(results) <= tavily_mcp.MAX_SEARCH_RESULTS
    output = await tools["tavily_extract"].ainvoke({"urls": [results[0]["url"]]})
    if "HTTP 429" in output:  # the second call can hit the limit too
        pytest.skip(f"Tavily rate limit: {output[:120]}")
    extracted = json.loads(output)
    assert extracted["results"] or extracted["failed"]


@pytest.mark.network
async def test_bad_key_gives_a_readable_error_without_the_key(monkeypatch):
    monkeypatch.setenv("TAVILY_API_KEY", FAKE_KEY)
    tools = await load_tavily_tools()  # tools/list works without a valid key; tools/call does not
    output = await tools["tavily_search"].ainvoke({"query": "test"})
    assert "401" in output
    assert "FAKE-KEY" not in output
