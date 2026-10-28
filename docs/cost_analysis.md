# Cost analysis

This covers model calls, embeddings, Tavily, Cloud Run and Firestore. Model costs come from the provider, model and
token counts recorded for every call. Prices change often, so each one below has the date I checked it.

**Summary:**
- **Per question:** the deployed system costs about **$0.0017 in model calls** (measured over 28 test questions).
- **At list prices:** with Cloud Run compute added, it's about **$0.0019**.
- **At low traffic:** Cloud Run, Firestore and Tavily stay within their free allowances, so the model calls are
  the only charge.

## 1. Routing configuration (this project)

| Role | Provider | Model | Rule (`src/agents/router.py`) |
|---|---|---|---|
| Supervisor (planning) | Anthropic | `claude-haiku-5-5`, effort low | `supervisor-latency` |
| Research agent | Anthropic, or OpenAI for prompts over 8K tokens | `claude-haiku-5-5` / `gpt-6-luna` | `research-detail` / `research-long-context` |
| Data agent | Anthropic | `claude-haiku-5-5` | `data-latency` |
| Summary agent | OpenAI | `gpt-6-luna` | `summary-headings` |
| Merge of multi-step answers | Anthropic, or OpenAI for prompts over 8K tokens | `claude-haiku-5-5` / `gpt-6-luna` | `synthesis-detail` / `synthesis-long-context` |
| Any call whose provider failed | the other provider | | `fallback-error` / `fallback-unhealthy` |
| Embeddings (index and queries) | OpenAI | `text-embedding-3-small` | |
| Live web search | Tavily Remote MCP | free plan, development key | |
| RAGAS judge (evaluation only) | Anthropic | `claude-haiku-5-5` | |

## 2. Prices used

| Item | Price | Checked | Source |
|---|---|---|---|
| `gpt-6-luna` | $0.10 per 1M input tokens, $0.50 per 1M output tokens | 2026-10-19 | OpenAI pricing page (`notes/step2_api_checks.md`) |
| `claude-haiku-5-5` | $0.10 / $0.50 per 1M input / output tokens for prompts up to 100K tokens ($0.50 / $2.50 above; this app never sends one) | 2026-10-19 | Anthropic model table (`notes/step2_api_checks.md`) |
| `text-embedding-3-small` | $0.02 per 1M tokens | 2026-10-19 | OpenAI pricing page |
| Tavily | free plan: 1,000 credits a month; basic search 1 credit, extract 1 credit per 5 URLs | 2026-10-19 | Tavily pricing and credits docs |
| Cloud Run, request-based billing, Tier 1 region (us-west1) | $0.000024 per vCPU-second, $0.0000025 per GiB-second, $0.40 per 1M requests; free each month: 180,000 vCPU-seconds, 360,000 GiB-seconds, 2M requests | 2026-10-22 | Cloud Run pricing page (cloud.google.com/run/pricing) |
| Firestore | free each day: 50,000 reads, 20,000 writes, 20,000 deletes; 1 GiB stored | 2026-10-19 | Firestore quotas page (`notes/step7_graph_design.md`) |

## 3. What is recorded for every query

- **Every model call:** provider, exact model ID, routing rule and reason, input and output tokens (as reported by
  the SDK), latency, and cost. Cost is input tokens × input price + output tokens × output price, computed in
  `models.cost_usd`. Haiku's thinking tokens are billed as output tokens and are included in its output count.
- **Where it ends up:** these records are kept in the graph state (`llm_calls`). Each answer's `done` frame carries
  the question's total cost, which the page shows. Every evaluation question's records are saved in
  `eval/runs/<mode>.jsonl`.
- **Tool calls:** every tool call, including each Tavily call, appears in the trace with its arguments. That is how
  the Tavily credits in section 5 were counted.

## 4. Model calls, measured

From the evaluation (`docs/evaluation.md`, section 6), 28 questions per mode:

| Mode | Cost per question | Model calls per question |
|---|---|---|
| **routed (deployed)** | **$0.00168** | 2.8 |
| routed, latency features off | $0.00217 | 3.6 |
| all gpt-6-luna | $0.00095 | 2.7 |
| all Haiku 5.5 | $0.00198 | 2.9 |

By question kind (routed):

| Kind | Cost per question |
|---|---|
| data | $0.00057 |
| summary | $0.00164 |
| research | $0.00169 |
| unanswerable | $0.00214 |
| multi-step | $0.00257 |

Both models have the same per-token price, but Haiku 5.5 costs about twice as much per call. Its tokenizer counts
1.5-1.6x more tokens for the same text, and it writes longer answers. The routing keeps Haiku where it measured better
and sends long prompts and summaries to gpt-6-luna (`docs/evaluation.md`, section 7).

## 5. Embeddings, Tavily, Cloud Run and Firestore

**Embeddings:**
- **Index (once):** 1,011,899 tokens, $0.020 (`notes/step4_index.md`). Building the plain-text variant for the
  comparison cost another $0.019.
- **Queries:** a search embeds only the query, a few dozen tokens, which is well under $0.000001 per search.

**Tavily** (free plan, so no charge within 1,000 credits a month). Questions answered from the papers use no credits.
Counted from the three 15-prompt live checks (`eval/results/smoke_runs.jsonl`):

| Live check | Prompts that used the web | Credits used | Credits per web prompt |
|---|---|---|---|
| `20261022-171842` (before the 3-search limit) | 5 | 15 (12 searches, 3 extract calls) | 2-5 |
| `20261022-180815` (after the limit) | 5 | 11 (9 searches, 2 extract calls; 3 more searches and 1 extract call refused) | 0-4 |
| `20261022-181443` (after the limit) | 5 | 14 (11 searches, 3 extract calls; 2 more searches refused) | 2-3 |

Each extract call is counted as 1 credit (up to 5 URLs per call). Refused calls are not counted.

That's about 3 credits per web question (40 credits for 15 web prompts), so the free plan covers about 300 web
questions a month. The deployed key is a development key, whose rate limit refused 5 searches and 1 extract call in
the two checks after the limit (`docs/evaluation.md`, section 4.4).

**Cloud Run** (request-based billing, 1 vCPU and 1 GiB per instance; an estimate, not measured from billing):
- **Warm question:** the median warm question kept the instance busy for about 9.6 s
  (`docs/evaluation.md`, section 5.4). That works out to 9.6 × $0.000024 + 9.6 × $0.0000025 ≈ **$0.00025**.
  This is an upper bound: with concurrency 10, overlapping requests share the instance's billed time.
- **Requests:** $0.40 per 1M, which is negligible.
- **Cold start:** about 40-56 s of extra instance time, $0.0011-0.0015 if all of it is billed.
- **Idle:** costs nothing, because the service scales to zero (`min-instances 0`).
- **Free tier:** 180,000 vCPU-seconds a month is about 18,000 warm questions, so light use costs nothing.

**Firestore:**
- **Writes per turn:** an estimated 30-40 document writes, one per graph step plus the pending writes of each node
  (`notes/step10_deploy.md`).
- **Reads:** loading a conversation's history reads its latest checkpoint.
- **Free tier:** 20,000 free writes a day is roughly 500 turns a day, so this project stays within it. Usage was not
  metered separately.

**Not estimated:** Cloud Build (about 4-5 minutes per deploy), Artifact Registry storage for the image, and Secret
Manager. Each is a small fixed cost per deploy or per month, not a cost per question.

## 6. Total per question (deployed system, warm)

| Item | Cost |
|---|---|
| Model calls | $0.00168 (measured) |
| Query embedding | < $0.000001 |
| Cloud Run compute | about $0.00025 at list price (estimate); $0 within the free tier |
| Tavily | 0 credits for corpus questions, about 3 for web questions; $0 within the free plan |
| Firestore | about 30-40 writes; $0 within the free tier |
| **Total** | **about $0.0019 at list prices; about $0.0017 within the free tiers** |

At 1,000 questions that is about $1.70-1.90.

## 7. Spent while building and evaluating

| Activity | Cost | Source |
|---|---|---|
| Embedding the corpus (both variants for the comparison, plus a clean rebuild before deployment) | about $0.06 | `notes/step4_index.md`, `notes/step10_deploy.md` |
| Model bake-off (56 calls) | $0.022 | `notes/step6_bakeoff.md` |
| Evaluation system runs (4 modes × 28 questions) | $0.19 | `docs/evaluation.md`, section 6 |
| One 15-prompt live check | about $0.03 | `eval/results/smoke_runs.jsonl` |
| RAGAS judge calls | not metered separately | |
