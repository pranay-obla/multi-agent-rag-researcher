# Step 2: API checks (2026-10-19)

Raw checks before writing any application code. Model probes used `notes/probe_models.py`
(stdlib only, streaming, same prompt to every model: classify a question as research / data / summary).

## Models available to my keys

- OpenAI (`GET /v1/models`): `gpt-6-sol`, `gpt-6.1-sol`, `gpt-6-luna`, `gpt-6-astra`, `text-embedding-3-small` all listed.
- Gemini (`GET /v1beta/models`): `gemini-3.8-flash`, `gemini-3.5-flash-lite`, `gemini-3.6-flash`, `gemini-4-argon`, `gemini-embedding-2` listed.
  My key is on the **free tier** (`serviceTier: standard`, 429 quota IDs end in `-FreeTier`).

## Latency (streaming, from my laptop, 3 runs each unless noted)

| Model | TTFT | Reasoning/thinking tokens | Result |
|---|---|---|---|
| gpt-6-sol | 0.81-1.17 s | 0 | correct, 4/4 |
| gpt-6.1-sol | 1.31-2.24 s | 7-13 | correct, 4/4 |
| gpt-6-luna | 1.57-3.54 s | 17-18 | correct, 4/4 |
| gpt-6-astra | 1.95 s (1 run) | 8 | correct |
| gemini-3.5-flash-lite | 0.46-0.69 s | 0 | correct, 4/4 |
| gemini-3.8-flash | 27 s, 31 s, 56 s | 322-343 | 3 of 8 calls succeeded; others HTTP 503 "high demand" or timed out at 45-90 s |
| gemini-3.7-flash | n/a | n/a | 0/3: two 503s, one 45 s timeout |
| gemini-3.6-flash | 3.1-11.9 s | 308-408 | 3/3 |
| gemini-3.5-flash | 6.2-6.3 s | 260-349 | 2/3, one 503 |
| gemini-4-argon | n/a | n/a | HTTP 429: not available on free tier |

Findings:
- Gemini Flash models think by default (300+ thought tokens for a one-line answer), and thought tokens bill as output.
  `thinkingLevel: "minimal"` is rejected by 3.8 Flash (HTTP 400); `"low"` was accepted but the call still took 56 s.
- On the free tier the Flash models were congested today; Flash-Lite was consistently fast.
- Usage fields: OpenAI streams `usage` in the final chunk when `stream_options.include_usage` is set
  (includes `reasoning_tokens`); Gemini sends `usageMetadata` with `thoughtsTokenCount`. Both are enough for cost-per-query.

## Pricing (per 1M tokens, standard tier, checked 2026-10-19)

| Model | Input | Cached input | Output |
|---|---|---|---|
| gpt-6-sol | $2.00 | $0.20 | $10.00 |
| gpt-6.1-sol | $2.00 | $0.10 | $10.00 |
| gpt-6-luna | $0.10 | $0.01 | $0.50 |
| gpt-6-astra | $10.00 | $1.00 | $50.00 |
| text-embedding-3-small | $0.02 | n/a | n/a |
| gemini-3.8-flash (paid) | $0.75 (→ $1.50 on 2027-01-01) | n/a | $3.75 (→ $7.50) incl. thinking |
| gemini-3.5-flash-lite (paid) | $0.30 | n/a | $2.50 |
| gemini-4-argon (paid only) | $2.00 (→ $4.00 on 2026-12-01) | n/a | $10.00 (→ $20.00) |

- Gemini free tier: free of charge, but prompts/responses are **used to improve Google products**; paid tier is not.
  Free → Tier 1 requires linking a billing account in AI Studio. Per-model free limits are only shown in AI Studio.
- Tavily Researcher (free) plan: 1,000 credits/month. Basic search = 1 credit, advanced = 2; extract = 1 credit per 5 URLs (basic).

Sources: developers.openai.com/api/docs/pricing, ai.google.dev/gemini-api/docs/pricing,
ai.google.dev/gemini-api/docs/rate-limits, tavily.com/pricing, docs.tavily.com/documentation/api-credits.

## Decision: drop Gemini, use Anthropic Claude Haiku 5.5 + OpenAI gpt-6-luna

Gemini's free-tier Flash models were too unreliable to build on (see above), so the second provider is Anthropic.

| Model | Input $/1M | Output $/1M | Context | Notes |
|---|---|---|---|---|
| claude-haiku-5-5 | $0.10 (≤100K-token prompt), $0.50 beyond | $0.50 (≤100K), $2.50 beyond | 1M | cache reads 0.1× input |
| claude-sonnet-5-5 (comparison) | $2.00 | $10.00 | 1M | |
| gpt-6-luna | $0.10 | $0.50 | | same price as Haiku 5.5 |

Source: Anthropic model table in the Claude API reference (cached 2026-10-06); re-check the live pricing page before
publishing cost numbers.

Consequences for the design:
- Haiku 5.5 and gpt-6-luna cost the same per token, so routing between them cannot be justified on price alone;
  the rationale has to be capability/latency (measure both on each agent's task).
- Haiku 5.5 runs adaptive thinking by default at effort `medium`; set `output_config.effort` per route
  (`low` for classification). Thinking tokens are billed inside `output_tokens` (no separate count).
- Haiku 5.5 rejects non-default sampling params (`temperature` other than 1, any `top_k`, `top_p` other than 0.99)
  and assistant prefill with HTTP 400. Check what the LangChain wrapper sends.
- Streaming SSE: `message_start` carries `usage.input_tokens`; text arrives as `content_block_delta`/`text_delta`;
  `message_delta` carries the final `usage.output_tokens`.
- Raw-HTTP probe wired into `notes/probe_models.py anthropic <model>`; returns 401 until `ANTHROPIC_API_KEY` is set.

### gpt-6-luna reasoning effort (5 runs each, same classification prompt, all correct)

| `reasoning_effort` | TTFT range | Reasoning tokens |
|---|---|---|
| default | 1.09-2.07 s | 17-31 |
| `low` | 0.97-1.45 s | 15-21 |
| `none` | 0.87-1.26 s | 0 |
| `minimal` | HTTP 400 (not supported; accepted values start `none`, `low`, …) | n/a |

### Anthropic key issue

First call with my key: HTTP 400 "This API key is not scoped to a workspace, so this request must include the
anthropic-workspace-id header". The key is not tied to a workspace; either send that header on every request or
create a key inside a named workspace (the Default workspace has no ID). After I updated the key, the same
calls returned 200.

Models API (`GET /v1/models/claude-haiku-5-5`): max_input_tokens 1,000,000, max_tokens 128,000; effort
low/medium/high/xhigh/max supported; structured outputs, citations, PDF input supported.

### Claude Haiku 5.5 vs gpt-6-luna (run side by side, 5 runs each, same prompt, all 25 answers correct)

| Model / setting | TTFT range | Total | Output tokens | Thinking |
|---|---|---|---|---|
| claude-haiku-5-5, effort `low` | 0.51-0.62 s | 0.86-1.00 s | 53-65 | no thinking blocks |
| claude-haiku-5-5, effort `medium` (default) | 0.48-0.64 s | 0.82-1.02 s | 46-62 | no thinking blocks |
| claude-haiku-5-5, `low` + thinking disabled | 0.49-0.62 s | 0.83-0.95 s | 52-60 | disabled |
| gpt-6-luna, `reasoning_effort: none` | 1.02-1.27 s | 1.12-1.38 s | 15-19 | 0 |
| gpt-6-luna, default effort | 1.19-1.88 s | 1.37-2.04 s | 41-49 | 16-24 reasoning tokens |

Findings:
- On a short classification task Haiku 5.5 reaches the first token about twice as fast as gpt-6-luna, at every
  effort setting. Adaptive thinking chose not to think on this easy prompt, so effort made no measurable difference here.
- Haiku is wordier (~55 output tokens vs ~15 for luna at `none`), so per-call cost is similar despite equal prices.
- Both are fine for classification. The capability comparison that matters (multi-step synthesis with citations)
  still has to be measured on real RAG answers once the corpus exists.

## Tavily Remote MCP handshake (key as query parameter)

```text
POST https://mcp.tavily.com/mcp/?tavilyApiKey=<key>
Headers: Content-Type: application/json; Accept: application/json, text/event-stream

1. initialize (protocolVersion 2025-06-18)  -> 200, SSE body, Mcp-Session-Id header,
                                               server tavily-mcp 4.1.0
2. notifications/initialized                -> 202
3. tools/list                               -> tavily_search, tavily_extract, tavily_crawl,
                                               tavily_map, tavily_research
4. tools/call tavily_search                 -> 200 in 1.4 s, isError false,
   {"query": "latest LangGraph release October 2026", "max_results": 3}
                                               text content + structuredContent; top hit reported
                                               LangGraph 1.2.13 (Oct 5, 2026)
```

The server also accepts the key as an `Authorization: Bearer` header. This app sends it as the query parameter, so the
key appears in the URL and the app must never log the full MCP URL.
