# End-to-end run

> Re-runs from 2026-10-20 after the fixes in `notes/step7_graph_design.md` ("Implementation results"). This file holds
> three appended runs:
> 1. [a] after fix 1 (Chroma client lock and warm-up): 17.3 s → 9.0 s, no tool errors.
> 2. [e] still before fix 2 (43.1 s, "advanced" depth, 4 searches).
> 3. The last block, [e] after fix 2 (curated Tavily arguments, basic depth, at most 2 searches): 33.1 s.
>
> "first streamed token" in these logs is the supervisor's plan, not the answer. Time to the first answer token was
> measured later (`notes/step8_api_ui.md`, `notes/step9_ttft.md`). The logged output below is unchanged.


=== [a] How does Self-RAG decide when to retrieve, and how does it check its own output?
    9.0s total, first streamed token 0.8s, 4 LLM calls (anthropic), $0.0032, 4/4 citations verified, 0 errors

```
LLM    [supervisor] claude-haiku-5-5 via supervisor-latency (274 tok)
         1.50s, 426 in / 181 out, $0.00013
PLAN   research: Explain how Self-RAG decides when to retrieve (its retrieval-on-demand
         why: This is a conceptual question about a method's mechanisms, which the research specialist can answer from the corpus's paper content without needing counts or metadata.
ROUTE  -> research (This is a conceptual question about a method's mechanisms, which the research specialist can answer from the c)
LLM    [research] claude-haiku-5-5 via research-detail (328 tok)
         1.13s, 2064 in / 171 out, $0.00029
TOOL   [research] search_papers(query='Self-RAG reflection tokens retrieve on demand', k='5') ok 0.19s | [arXiv:2310.11511, 3.3 Self-rag Inference, p.6]; [arXiv:2310.11511, 1 Introduction, p.2]; [arXiv:2310.11511, 3 Self-rag: Learning To Retriev
TOOL   [research] search_papers(query='Self-RAG critique tokens relevance support usefulness', k='5') ok 0.25s | [arXiv:2310.11511, 3.3 Self-rag Inference, p.6]; [arXiv:2310.11511, 3.3 Self-rag Inference, p.6]; [arXiv:2310.11511, 3 Self-rag: Learning To
LLM    [research] claude-haiku-5-5 via research-detail (5197 tok)
         1.68s, 9762 in / 209 out, $0.00108
TOOL   [research] search_papers(query='reflection token types Retrieve Yes No ISREL Relevant Irrele', k='4', arxiv_id='2310.11511') ok 0.18s | [arXiv:2310.11511, 3.1 Problem Formalization And Overview, pp.3-4]; [arXiv:2310.11511, 3.3 Self-rag Inference, p.6]; [arXiv:2310.11511, 3.3 
LLM    [research] claude-haiku-5-5 via research-detail (7442 tok)
         4.21s, 13287 in / 815 out, $0.00174
ROUTE  -> finalize (all 1 plan step(s) done)
FINAL  single-agent answer passed through; 4 citations; 0 failed steps
```

**Retrieval decision.** Self-RAG generates a `Retrieve` token (values yes / no / continue) given the input and preceding output, deciding whether to call the retriever [arXiv:2310.11511, Table 1, p.4]. If it predicts Yes, it retrieves passages; if No, it generates the next segment as a standard LM [arXiv:2310.11511, 3.1 Problem Formalization And Overview, p.4]. Inference can also use a threshold: retrieval triggers when the normalized probability of `Retrieve=Yes` exceeds a set value, giving control over retrieval frequency [arXiv:2310.11511, 3.3 Self-rag Inference, p.6].

**Self-critique.** When retrieval happens, the model produces three kinds of critique tokens [arXiv:2310.11511, Table 1, p.4]:
- **ISREL** (relevant / irrelevant): whether a passage provides useful information for the input.
- **ISSUP** (fully / partially / no support): whether the verifiable statements in the segment are supported by the passage.
- **ISUSE** (1–5): whether the response is useful overall. It is also generated after non-retrieval segments [arXiv:2310.11511, 3.1 Problem Formalization And Overview, p.4].

**Using the critiques at inference.** For each segment, the model processes retrieved passages in parallel and runs segment-level beam search. Each candidate is scored by its generation probability plus a weighted sum of the ISREL, ISSUP and ISUSE scores [arXiv:2310.11511, 3.3 Self-rag Inference, p.6]. The weights can be tuned at test time, e.g. raising the ISSUP weight to favour evidence-supported output. Undesirable critiques can also be used as hard filters [arXiv:2310.11511, 3.3 Self-rag Inference, p.6].

**Training.** A separate critic model, trained on GPT-4-generated labels, inserts reflection tokens into the corpus offline. The generator is then trained with the standard LM objective to produce these tokens itself, so no critic is needed at inference [arXiv:2310.11511, 3.1 Problem Formalization And Overview, p.4; 1 Introduction, p.2].

**Limitations.** The corpus contains only the Self-RAG paper, so I found no related RAG methods to compare against, and I did not check other papers' accounts of these mechanisms.



=== [e] Summarize recent news coverage of the Agent2Agent (A2A) protocol.
    43.1s total, first streamed token 0.6s, 7 LLM calls (anthropic, openai), $0.0045, 3/3 citations verified, 0 errors

```
LLM    [supervisor] claude-haiku-5-5 via supervisor-latency (273 tok)
         1.05s, 428 in / 123 out, $0.00010
PLAN   summary: Summarize recent web news coverage of the Agent2Agent (A2A) protocol, 
         why: The question asks for recent news coverage of a specific topic, which the summary agent handles via live web coverage, so a single step suffices.
ROUTE  -> summary (The question asks for recent news coverage of a specific topic, which the summary agent handles via live web c)
LLM    [summary] gpt-6-luna via summary-headings (360 tok)
         2.42s, 1218 in / 101 out, $0.00017
TOOL   [summary] tavily_search [MCP:tavily](query='Agent2Agent A2A protocol recent news releases announcements ', max_results='8', search_depth='advanced', topic='news', time_range='year', include_images='False', include_image_descriptions='False', include_raw_content='False', include_domains='[]', exclude_domains='[]', country='', include_favicon='False', start_date='', end_date='', exact_match='None') ok 4.37s | https://atlan.com/know/google-a2a-protocol, https://www.prnewswire.com/news-releases/a2a-proto, https://tyk.io/learning-center/a2a-protocol-
LLM    [summary] gpt-6-luna via summary-headings (1972 tok)
         2.97s, 2793 in / 200 out, $0.00038
TOOL   [summary] tavily_search [MCP:tavily](query='A2A protocol announcements release specification updates ado', max_results='8', search_depth='advanced', topic='general', time_range='year', include_images='False', include_image_descriptions='False', include_raw_content='False', include_domains='[]', exclude_domains='[]', country='', include_favicon='False', start_date='', end_date='', exact_match='None') ok 3.61s | https://cryptothreads.io/insights/a2a-protocol-lin, https://alicelabs.ai/en/insights/a2a-protocol-guid, https://www.scyscan.com/news/google-
LLM    [summary] gpt-6-luna via summary-headings (3903 tok)
         3.23s, 4753 in / 208 out, $0.00058
TOOL   [summary] tavily_search [MCP:tavily](query='A2A protocol v0.3 release July 2025 specification updates pa', max_results='6', search_depth='advanced', topic='general', time_range='year', include_images='False', include_image_descriptions='False', include_raw_content='False', include_domains='[]', exclude_domains='[]', country='', include_favicon='False', start_date='', end_date='', exact_match='None') ok 2.49s | https://www.preprints.org/manuscript/202604.2147, https://agenticplug.ai/current-state-of-agentic-co, https://semgrep.dev/blog/2025/a-securi
LLM    [summary] gpt-6-luna via summary-headings (6064 tok)
         2.42s, 6978 in / 140 out, $0.00077
TOOL   [summary] tavily_search [MCP:tavily](query='Google Cloud A2A protocol launch April 9 2025 50 partners A2', max_results='5', search_depth='advanced', topic='general', time_range='year', include_images='False', include_image_descriptions='False', include_raw_content='False', include_domains='[]', exclude_domains='[]', country='', include_favicon='False', start_date='', end_date='', exact_match='None') ok 3.86s | https://www.preprints.org/manuscript/202604.2147, https://www.testmuai.com/blog/a2a-protocol-testing, https://agenticplug.ai/current-state-o
LLM    [summary] gpt-6-luna via summary-headings (7953 tok)
         6.34s, 8859 in / 384 out, $0.00108
TOOL   [summary] tavily_extract [MCP:tavily](urls="['https://opensource.googleblog.com/2026/04/a-year-of-open-c", extract_depth='advanced', include_images='False', format='markdown', include_favicon='False', query='A2A protocol launch, partner adoption, Linux Foundation dona') ok 1.0s | https://opensource.googleblog.com/2026/04/a-year-o
TOOL   [summary] tavily_extract [MCP:tavily](urls="['https://www.linuxfoundation.org/press/a2a-protocol-surpass", extract_depth='advanced', include_images='False', format='markdown', include_favicon='False', query='A2A protocol announcements, releases, specification changes,') ok 1.07s | https://www.linuxfoundation.org/press/a2a-protocol, https://www.bleepingcomputer.com/news/artificial-i
LLM    [summary] gpt-6-luna via summary-headings (9864 tok)
         9.16s, 10723 in / 777 out, $0.00146
ROUTE  -> finalize (all 1 plan step(s) done)
FINAL  single-agent answer passed through; 3 citations; 0 failed steps
```

### Problem
A2A addresses a compatibility gap: agents built with different frameworks or by different vendors need a common way to discover one another, exchange tasks and coordinate, without exposing their internal workings. Google announced the protocol on April 9, 2025; the following June, it donated the specification, SDKs and tooling to the Linux Foundation to establish community-led, vendor-neutral stewardship. [web: https://opensource.googleblog.com/2026/04/a-year-of-open-collaboration-celebrating-the-anniversary-of-a2a.html] [web: https://www.bleepingcomputer.com/news/artificial-intelligence/google-cloud-donates-a2a-ai-protocol-to-the-linux-foundation/amp]

### Approach
Coverage describes A2A as an open protocol and project, rather than a product tied to one provider. The Linux Foundation’s announcement of the donation positioned the project around collaborative development, security, extensibility and enterprise usability. Its first stable specification, version 1.0, added multi-protocol support, enterprise multi-tenancy, updated security flows, Signed Agent Cards for cryptographic identity, and a migration path for early adopters. [web: https://www.bleepingcomputer.com/news/artificial-intelligence/google-cloud-donates-a2a-ai-protocol-to-the-linux-foundation/amp] [web: https://www.linuxfoundation.org/press/a2a-protocol-surpasses-150-organizations-lands-in-major-cloud-platforms-and-sees-enterprise-production-use-in-first-year]

### Key results
The Linux Foundation reported that support grew from more than 50 organizations at launch to over 150 by A2A’s first anniversary in April 2026. Google’s anniversary post named AWS, Cisco, Microsoft, Salesforce, SAP and ServiceNow among the founding members, and said more than 100 technology companies supported the project a year later. The Foundation also reported integrations across Google, Microsoft and AWS platforms and production use in supply chain, financial services, insurance and IT operations. [web: https://opensource.googleblog.com/2026/04/a-year-of-open-collaboration-celebrating-the-anniversary-of-a2a.html] [web: https://www.linuxfoundation.org/press/a2a-protocol-surpasses-150-organizations-lands-in-major-cloud-platforms-and-sees-enterprise-production-use-in-first-year]

### Limitations
These reports establish substantial announced support and claimed production use, but do not independently verify deployment scale or demonstrate interoperability performance. Adoption counts also vary by date and source.

# End-to-end run


=== [e] Summarize recent news coverage of the Agent2Agent (A2A) protocol.
    33.1s total, first streamed token 0.7s, 5 LLM calls (anthropic, openai), $0.0023, 4/4 citations verified, 0 errors

```
LLM    [supervisor] claude-haiku-5-5 via supervisor-latency (273 tok)
         1.12s, 428 in / 128 out, $0.00011
PLAN   summary: Summarize recent web news coverage of the Agent2Agent (A2A) protocol, 
         why: The question asks for a summary of recent web coverage of a specific topic, which matches the summary agent's ability to cover recent web coverage of a paper or subject.
ROUTE  -> summary (The question asks for a summary of recent web coverage of a specific topic, which matches the summary agent's )
LLM    [summary] gpt-6-luna via summary-headings (368 tok)
         2.60s, 872 in / 68 out, $0.00012
TOOL   [summary] tavily_search [MCP:tavily](query='Agent2Agent A2A protocol recent announcements releases indus', max_results='8', topic='news', time_range='year', include_domains='[]', exclude_domains='[]', start_date='', end_date='') ok 3.63s | https://www.precedenceresearch.com/insights/ai-age, https://zuplo.com/blog/agent-protocol-stack-mcp-a2, https://tyk.io/learning-center/agent
LLM    [summary] gpt-6-luna via summary-headings (2266 tok)
         2.10s, 2728 in / 78 out, $0.00031
TOOL   [summary] tavily_search [MCP:tavily](query='Google announces Agent2Agent protocol April 2025 launch Linu', max_results='8', topic='general', time_range='year', include_domains='[]', exclude_domains='[]', start_date='', end_date='') ok 4.7s | https://techiehub.blog/what-is-the-a2a-protocol, https://sista.ai/ru/insights/agent2agent-a2a-proto, https://forkbench.com/blog/agent-to-age
LLM    [summary] gpt-6-luna via summary-headings (4248 tok)
         6.16s, 4682 in / 408 out, $0.00067
TOOL   [summary] tavily_extract [MCP:tavily](urls="['https://techiehub.blog/what-is-the-a2a-protocol', 'https:/", query='news coverage timeline, releases, announcements, launch part') ok 1.22s | https://techiehub.blog/what-is-the-a2a-protocol, https://www.precedenceresearch.com/insights/ai-age
LLM    [summary] gpt-6-luna via summary-headings (5308 tok)
         11.49s, 6044 in / 1026 out, $0.00112
ROUTE  -> finalize (all 1 plan step(s) done)
FINAL  single-agent answer passed through; 4 citations; 0 failed steps
```

**Problem** – News and industry coverage frames Agent2Agent (A2A) as an effort to let AI agents built by different vendors find one another and hand off work. The goal is interoperability across otherwise separate agent systems; A2A is commonly described as complementary to MCP, which focuses more on connecting agents to tools and data. [web: https://techiehub.blog/what-is-the-a2a-protocol] [web: https://www.precedenceresearch.com/insights/ai-agent-market-trends-key-players-report]

**Approach** – Google announced A2A on 9 April 2025 with more than 50 launch partners. In June, it donated the specification and SDKs to the Linux Foundation, presenting the move as a step toward vendor-neutral governance. Later coverage reports that IBM’s Agent Communication Protocol (ACP) work was folded into A2A, and that A2A and MCP entered shared governance through the Agentic AI Foundation. [web: https://techiehub.blog/what-is-the-a2a-protocol] [web: https://zuplo.com/blog/agent-protocol-stack-mcp-a2a-acp-2026] [web: https://www.precedenceresearch.com/insights/ai-agent-market-trends-key-players-report]

**Key results** – Coverage reports A2A 1.0 shipped in March 2026, with signed Agent Cards among its features, and describes support as having grown from 50-plus launch partners to more than 150 organizations by April 2026. These figures suggest substantial industry interest, though they are reported snapshots rather than evidence of widespread production use. [web: https://techiehub.blog/what-is-the-a2a-protocol] [web: https://atlan.com/know/google-a2a-protocol] Industry commentary generally presents A2A and MCP as complementary rather than rival standards, and treats Linux Foundation stewardship and ACP’s incorporation as signs of convergence. [web: https://www.precedenceresearch.com/insights/ai-agent-market-trends-key-players-report] [web: https://zuplo.com/blog/agent-protocol-stack-mcp-a2a-acp-2026]

**Limitations** – The coverage found is largely industry explainers and market analysis, not independent reporting on deployments or measured impact. A critique in one explainer is that A2A adoption may have lagged its launch hype, with some overlap at the edges with MCP; the available sources do not quantify that concern. [web: https://techiehub.blog/what-is-the-a2a-protocol]

