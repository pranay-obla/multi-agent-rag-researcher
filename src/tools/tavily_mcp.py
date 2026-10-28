"""Shared Tavily Remote MCP client: one connection whose tools are handed to several agents.

Research and Summary both receive the same `tavily_search` tool object (one MCP tool, two agents);
Summary also gets `tavily_extract`. The API key travels in the endpoint URL
(?tavilyApiKey=...), and HTTP errors quote that URL, so every error is redacted before
an agent, log line or trace event can see it.
"""

import json
import os
import urllib.parse

from langchain_core.tools import BaseTool, StructuredTool, ToolException
from langchain_mcp_adapters.client import MultiServerMCPClient

TAVILY_MCP_URL = "https://mcp.tavily.com/mcp/"
EXPOSED_TOOLS = ("tavily_search", "tavily_extract")
MAX_SEARCH_RESULTS = 5  # free plan: 1,000 credits/month, 1 credit per basic search
MAX_SNIPPET_CHARS = 1_500  # per search result
MAX_EXTRACT_CHARS = 8_000  # per extracted page (~2K tokens)
TIMEOUT_S = 30


def endpoint_url() -> str:
    return f"{TAVILY_MCP_URL}?{urllib.parse.urlencode({'tavilyApiKey': os.environ['TAVILY_API_KEY']})}"


def redact(text: str) -> str:
    key = os.environ.get("TAVILY_API_KEY", "")
    # The URL uses urlencode (quote_plus); also cover other encodings an error message might show.
    for secret in {key, urllib.parse.quote_plus(key), urllib.parse.quote(key, safe=""), urllib.parse.quote(key)} - {""}:
        text = text.replace(secret, "***")
    return text


def describe_error(error: BaseException) -> str:
    """Innermost error as one redacted line; MCP transports wrap failures in exception groups."""
    while isinstance(error, BaseExceptionGroup) and error.exceptions:
        error = error.exceptions[0]
    return redact(f"{type(error).__name__}: {error}")


def compact(tool_name: str, raw) -> str:
    """MCP returns content blocks holding Tavily's JSON; keep only what an agent needs, with length caps."""
    text = "".join(block.get("text", "") for block in raw) if isinstance(raw, list) else str(raw)
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return text[:MAX_EXTRACT_CHARS]
    # Tavily reports failures (e.g. 401 for a bad key) inside a normal result, not as an MCP error;
    # without this check they would look like "no results".
    if isinstance(data, dict) and "error" in data:
        detail = data.get("detail", {})
        detail = detail.get("error", detail) if isinstance(detail, dict) else detail
        raise ToolException(redact(f"{data['error']} (HTTP {data.get('status', '?')}): {detail}"))
    if tool_name == "tavily_search":
        results = [
            {"url": r.get("url"), "title": r.get("title"), "published_date": r.get("published_date"),
             "score": r.get("score"), "content": (r.get("content") or "")[:MAX_SNIPPET_CHARS]}
            for r in data.get("results", [])
        ]
        return json.dumps({"query": data.get("query"), "results": results})
    results = [{"url": r.get("url"), "content": (r.get("raw_content") or "")[:MAX_EXTRACT_CHARS]} for r in data.get("results", [])]
    return json.dumps({"results": results, "failed": data.get("failed_results", [])})


# Arguments the agents may set. Tavily's tools also offer depth, images, favicons and more; hiding them
# keeps prompts smaller and stops agents choosing 2-credit "advanced" depth (the trace then shows what is
# actually sent).
EXPOSED_ARGS = {
    "tavily_search": {"query", "max_results", "topic", "time_range", "start_date", "end_date", "include_domains", "exclude_domains"},
    "tavily_extract": {"urls", "query"},
}


def _curated_schema(mcp_tool: BaseTool) -> dict:
    schema = dict(mcp_tool.args_schema if isinstance(mcp_tool.args_schema, dict) else mcp_tool.args_schema.model_json_schema())
    keep = EXPOSED_ARGS.get(mcp_tool.name)
    if keep:
        schema["properties"] = {k: v for k, v in schema.get("properties", {}).items() if k in keep}
        schema["required"] = [k for k in schema.get("required", []) if k in keep]
    return schema


def _guarded(mcp_tool: BaseTool) -> StructuredTool:
    """Same name and description as the MCP tool, curated arguments, capped result size, redacted errors."""

    async def call(**kwargs):
        # Agents sometimes ask for "advanced" depth, which costs 2 credits and counts more against the
        # rate limit; basic results were enough in testing, so cost is capped here rather than in prompts.
        if mcp_tool.name == "tavily_search":
            kwargs["max_results"] = min(int(kwargs.get("max_results") or MAX_SEARCH_RESULTS), MAX_SEARCH_RESULTS)
            kwargs["search_depth"] = "basic"
        if mcp_tool.name == "tavily_extract":
            kwargs["extract_depth"] = "basic"
        try:
            return compact(mcp_tool.name, await mcp_tool.ainvoke(kwargs))
        except ToolException as error:
            raise ToolException(f"Tavily {mcp_tool.name} failed: {error}") from None
        except Exception as error:  # surfaced to the agent as text, never with the key in it
            raise ToolException(f"Tavily {mcp_tool.name} failed: {describe_error(error)}") from None

    return StructuredTool.from_function(
        coroutine=call,
        name=mcp_tool.name,
        description=mcp_tool.description,
        args_schema=_curated_schema(mcp_tool),
        handle_tool_error=True,
    )


def unavailable_tools(reason: str) -> dict[str, BaseTool]:
    """Stand-ins used when Tavily can't be reached at startup: agents get a clear error and can still
    answer from the corpus, instead of the whole app failing to start."""

    def make(name: str) -> StructuredTool:
        def call(**_kwargs):
            raise ToolException(f"Live web search is unavailable right now ({reason}); answer from the paper corpus.")
        return StructuredTool.from_function(func=call, name=name, description=f"{name} (currently unavailable)",
                                            args_schema={"type": "object", "properties": {"query": {"type": "string"}}},
                                            handle_tool_error=True)

    return {name: make(name) for name in EXPOSED_TOOLS}


async def load_tavily_tools() -> dict[str, BaseTool]:
    """Discover Tavily's tools over MCP (tools/list) and return the ones the agents may use, by name."""
    client = MultiServerMCPClient({"tavily": {"transport": "http", "url": endpoint_url(), "timeout": TIMEOUT_S}})
    try:
        offered = await client.get_tools(server_name="tavily")
    except Exception as error:
        raise RuntimeError(f"Could not load Tavily MCP tools: {describe_error(error)}") from None
    tools = {tool.name: _guarded(tool) for tool in offered if tool.name in EXPOSED_TOOLS}
    missing = set(EXPOSED_TOOLS) - set(tools)
    if missing:
        raise RuntimeError(f"Tavily MCP server no longer offers {sorted(missing)}")
    return tools
