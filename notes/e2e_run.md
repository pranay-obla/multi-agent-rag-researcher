# End-to-end run

> First end-to-end run of the graph with real models, tools and Tavily (2026-10-20, `notes/run_questions.py`),
> before the fixes listed in `notes/step7_graph_design.md` ("Implementation results"). Question [a] shows the
> Chroma cold-start race (errors on parallel `search_papers` calls), and [e] shows "advanced"-depth Tavily calls and
> an HTTP 429. Both were fixed afterwards; see `notes/e2e_run_after_fixes.md`. The logged output below is unchanged.


=== [a] How does Self-RAG decide when to retrieve, and how does it check its own output?
    17.3s total, first streamed token 0.7s, 6 LLM calls (anthropic), $0.0035, 5/5 citations verified, 0 errors

```
LLM    [supervisor] claude-haiku-5-5 via supervisor-latency (274 tok)
         1.43s, 426 in / 186 out, $0.00014
PLAN   research: Explain how Self-RAG decides when to retrieve (its retrieval-on-demand
         why: This is a conceptual question about a method's mechanisms, which the research specialist handles via semantic search over the corpus, so no data or summary step is needed.
ROUTE  -> research (This is a conceptual question about a method's mechanisms, which the research specialist handles via semantic )
LLM    [research] claude-haiku-5-5 via research-detail (331 tok)
         1.52s, 2067 in / 169 out, $0.00029
TOOL   [research] search_papers(query='Self-RAG critique tokens relevance support utility', k='6') ERROR AttributeError: 'RustBindingsAPI' object has no attribute 'bindings' 0.1s | {}
TOOL   [research] search_papers(query='Self-RAG reflection tokens retrieve on demand', k='6') ERROR KeyError: 'chroma_index' 0.1s | {}
LLM    [research] claude-haiku-5-5 via research-detail (485 tok)
         1.18s, 2347 in / 189 out, $0.00033
TOOL   [research] search_papers(query='Self-RAG critique tokens relevance support utility', k='6') ERROR AttributeError: 'RustBindingsAPI' object has no attribute 'bindings' 0.03s | {}
TOOL   [research] search_papers(query='Self-RAG reflection tokens retrieve on demand', k='6') ERROR KeyError: 'chroma_index' 0.03s | {}
LLM    [research] claude-haiku-5-5 via research-detail (653 tok)
         1.81s, 2647 in / 270 out, $0.00040
TOOL   [research] search_papers(query='Self-RAG', k='5') ok 0.69s | [arXiv:2310.11511, 3 Self-rag: Learning To Retrieve, Generate And Critique, p.3]; [arXiv:2310.11511, 3.3 Self-rag Inference, p.6]; [arXiv:23
TOOL   [research] tavily_search [MCP:tavily](query='Self-RAG Asai reflection tokens retrieve critique IsRel IsSu', max_results='4') ok 2.08s | https://medium.com/@sahin.samia/self-rag-self-refl, https://www.alphaxiv.org/abs/2310.11511, https://www.projectpro.io/article/self-rag/1176
LLM    [research] claude-haiku-5-5 via research-detail (3258 tok)
         2.09s, 6916 in / 380 out, $0.00088
LLM    [research] claude-haiku-5-5 via research-detail (3464 tok)
         6.95s, 7398 in / 1484 out, $0.00148
ROUTE  -> finalize (all 1 plan step(s) done)
FINAL  single-agent answer passed through; 5 citations; 0 failed steps
```

**Retrieval on demand.** Self-RAG trains one LM to emit reflection tokens that "signal the need for retrieval or confirm the output's relevance, support, or completeness" [arXiv:2310.11511, 3 Self-rag: Learning To Retrieve, Generate And Critique, p.3]. Retrieval is adaptive: the model can retrieve multiple times during generation or skip it entirely [web: https://selfrag.github.io]. A Retrieve token decides yes, no, or continue [web: https://www.alphaxiv.org/abs/2310.11511]. If retrieval is needed, the model calls an external retriever with the input query and previous generation [web: https://selfrag.github.io]. If not, it generates the next segment as a standard LM [web: https://selfrag.github.io].

**Self-critique.** After retrieval, the model emits critique tokens:
- **ISREL:** whether a passage is useful for the query [web: https://www.alphaxiv.org/abs/2310.11511].
- **ISSUP:** whether the output's claims are fully, partly, or not supported [web: https://www.alphaxiv.org/abs/2310.11511].
- **ISUSE:** overall usefulness, rated 1 to 5 [web: https://www.alphaxiv.org/abs/2310.11511].

At inference, candidate segments are scored by a weighted sum of the probabilities of the preferred critique tokens over ISREL, ISSUP, and ISUSE. The weights can be tuned at test time, and undesirable tokens can be used as hard filters [arXiv:2310.11511, 3.3 Self-rag Inference, p.6].

**Gaps and caveats.**
- I could not retrieve the paper passages defining the Retrieve token's trigger criteria or Table 1's exact token values. The retrieval details above come from web summaries, not the paper text.
- Web sources name tokens inconsistently (e.g., REL/SUP/USE/RET in [web: https://www.projectpro.io/article/self-rag/1176]). These are secondary sources, so the paper's Table 1 is the authoritative reference.
- My paper search tool hit errors and then a call limit, so this answer is incomplete.



=== [b] What changed in the most recent Model Context Protocol specification release?
    12.7s total, first streamed token 0.5s, 4 LLM calls (anthropic), $0.0027, 6/7 citations verified, 0 errors

```
LLM    [supervisor] claude-haiku-5-5 via supervisor-latency (267 tok)
         1.07s, 420 in / 127 out, $0.00011
PLAN   research: Use live web search to find the most recent Model Context Protocol (MC
         why: This asks about a recent specification release, which is outside the static paper corpus and requires live web search, so the research agent is the right choice.
ROUTE  -> research (This asks about a recent specification release, which is outside the static paper corpus and requires live web)
LLM    [research] claude-haiku-5-5 via research-detail (303 tok)
         1.22s, 2010 in / 229 out, $0.00032
TOOL   [research] tavily_search [MCP:tavily](query='Model Context Protocol specification latest release changes', max_results='5') ok 1.94s | https://blog.modelcontextprotocol.io/posts/2026-07, https://www.speakeasy.com/mcp/release-notes, https://github.com/modelcontextprotocol/mod
TOOL   [research] tavily_search [MCP:tavily](query='modelcontextprotocol specification changelog 2025', max_results='5') ok 2.52s | https://github.com/modelcontextprotocol/modelconte, https://blog.modelcontextprotocol.io/posts/2025-11, https://forgecode.dev/blog/mcp-spec-
LLM    [research] claude-haiku-5-5 via research-detail (3672 tok)
         1.23s, 7294 in / 165 out, $0.00081
TOOL   [research] tavily_search [MCP:tavily](query='MCP 2026-07-28 specification changelog removed sessions init', max_results='5') ok 2.02s | https://workos.com/blog/mcp-2026-spec-agent-authen, https://flaviocopes.com/mcp-2026-07-28-stateless, https://importstatic.com/ai/mcp-statel
LLM    [research] claude-haiku-5-5 via research-detail (5323 tok)
         4.58s, 9823 in / 1064 out, $0.00151
ROUTE  -> finalize (all 1 plan step(s) done)
FINAL  single-agent answer passed through; 7 citations; 0 failed steps
```

The most recent MCP specification I found is **2026-07-28**, released as a stable version on July 28, 2026. It is the largest change to the protocol since launch, according to the maintainers' release candidate post. I relied on secondary summaries and the official blog snippets, not the full changelog, so check the official changelog before relying on details.

**Timeline:** The release candidate was published May 21, 2026 ([web: https://www.workos.com/blog/mcp-2026-spec-agent-authentication]; [web: https://thenewstack.io/mcp-release-candidate-rewrite]). The previous stable version was 2025-11-25 ([web: https://modelcontextprotocol.info/specification]).

**Key removals**
- The `initialize`/`initialized` handshake is removed (SEP-2575) ([web: https://blog.modelcontextprotocol.io/posts/2026-07-28-release-candidate]).
- The `Mcp-Session-Id` header and protocol-level sessions are removed (SEP-2567). Any server instance can now handle any request, so sticky routing is no longer needed at the protocol layer ([web: https://blog.modelcontextprotocol.io/posts/2026-07-28-release-candidate]).
- Three core features are deprecated ([web: https://www.workos.com/blog/mcp-2026-spec-agent-authentication]). I did not find their names in the material.

**Key additions and modifications**
- Protocol version, client info, and capabilities now travel in `_meta` on every request. A new `server/discover` method lets clients fetch server capabilities on demand ([web: https://blog.modelcontextprotocol.io/posts/2026-07-28-release-candidate]).
- Clients send `Mcp-Method` and `Mcp-Name` headers on each call ([web: https://www.scalekit.com/blog/mcp-spec-update-july-2026]).
- Other items listed in the release include Multi Round-Trip Requests, cacheable list results, authorization hardening, and a formal extensions framework ([web: https://blog.modelcontextprotocol.io/posts/2026-07-28]).
- Tasks, which shipped as experimental in 2025-11-25, has been moved out of core into an extension ([web: https://thenewstack.io/mcp-release-candidate-rewrite]).

**Compatibility:** This is a breaking change. Servers that want to support older clients can keep answering `initialize` ([web: https://importstatic.com/ai/mcp-stateless-spec-migration]).

**Gap:** I did not open the official 2026-07-28 changelog, so this summary is secondhand. The full list of deprecated features and error-code renumbering needs that source.



=== [c] Summarize the Chain-of-Verification paper.
    10.8s total, first streamed token 0.7s, 3 LLM calls (anthropic, openai), $0.0015, 6/6 citations verified, 0 errors

```
LLM    [supervisor] claude-haiku-5-5 via supervisor-latency (265 tok)
         1.31s, 417 in / 126 out, $0.00010
PLAN   summary: Summarize the paper "Chain-of-Verification Reduces Hallucination in La
         why: The user asks for a summary of one specific paper, which is exactly the summary agent's role.
ROUTE  -> summary (The user asks for a summary of one specific paper, which is exactly the summary agent's role.)
LLM    [summary] gpt-6-luna via summary-headings (360 tok)
         1.68s, 1217 in / 35 out, $0.00014
TOOL   [summary] get_paper(paper='Chain-of-Verification Reduces Hallucination in Large Languag', section='None') ok 0.01s | {'arxiv_id': '2309.11495', 'title': 'Chain-of-Verification Reduces Hallucination in Large Language Models', 'section_filter': None, 'truncat
LLM    [summary] gpt-6-luna via summary-headings (8013 tok)
         7.72s, 8825 in / 677 out, $0.00122
ROUTE  -> finalize (all 1 plan step(s) done)
FINAL  single-agent answer passed through; 6 citations; 0 failed steps
```

**Problem** – Large language models can produce plausible but factually incorrect claims, especially about less common facts; the problem is amplified in long-form generation. The paper asks whether an LLM can use deliberation to catch and correct errors in its own answers [arXiv:2309.11495, 1 Introduction, p.1].

**Approach** – Chain-of-Verification (CoVe) has four steps: generate a baseline response, plan questions that check its factual claims, answer those questions, and produce a revised response using the verification results [arXiv:2309.11495, 3 Chain-of-verification, p.3]. The authors compare ways to answer verification questions. In the factored variant, each question is answered independently without the original response in context, reducing the chance that the model simply repeats its earlier claims. Factor+revise adds an explicit step to identify inconsistencies before generating the final answer [arXiv:2309.11495, 3.3 Execute Verifications, p.4; 3.4 Final Verified Response, p.5]. Experiments use Llama 65B without external tools, across list questions, closed-book MultiSpanQA, and biography generation [arXiv:2309.11495, 4.1 Tasks, p.5; 4.2 Baselines, p.6].

**Key results** – CoVe more than doubled precision on Wikidata list questions, from 0.17 to 0.36, while reducing average hallucinated entities from 2.95 to 0.68; correct entities fell only from 0.59 to 0.38. On MultiSpanQA, F1 rose 23%, from 0.39 to 0.48. On biographies, FACTSCORE improved 28% over the few-shot baseline, from 55.9 to 71.4, with average facts decreasing from 16.6 to 12.3. Factored verification outperformed joint verification, and explicit cross-checking further improved biography FACTSCORE from 63.7 to 71.4. CoVe also surpassed ChatGPT and PerplexityAI on that metric, though PerplexityAI did better on very rare facts [arXiv:2309.11495, 4.3 Results, p.6].

**Limitations** – CoVe does not eliminate errors and is evaluated on directly stated factual inaccuracies, not other forms such as faulty reasoning or opinions. It costs more computation and remains bounded by what the model knows; the authors suggest combining it with external tools such as retrieval [arXiv:2309.11495, 6 Limitations, p.9].



=== [d] Which multi-agent papers in the corpus were published in 2025 or later, and what do they find?
    20.6s total, first streamed token 0.7s, 7 LLM calls (anthropic), $0.0042, 7/7 citations verified, 0 errors

```
LLM    [supervisor] claude-haiku-5-5 via supervisor-latency (277 tok)
         1.33s, 430 in / 168 out, $0.00013
PLAN   data: List all papers in the corpus on multi-agent systems that were publish -> research: For the multi-agent system papers in the corpus published in 2025 or l
         why: The question needs a corpus filter by topic and year (data) followed by a synthesis of what those specific papers find (research).
ROUTE  -> data (The question needs a corpus filter by topic and year (data) followed by a synthesis of what those specific pap)
LLM    [data] claude-haiku-5-5 via data-latency (631 tok)
         1.26s, 1628 in / 213 out, $0.00027
TOOL   [data] run_sql(sql='SELECT p.arxiv_id, p.title, p.year, p.published, GROUP_CONCA') ok 0.0s | {'sql': "SELECT p.arxiv_id, p.title, p.year, p.published, GROUP_CONCAT(a.name, '; ') AS authors FROM papers p LEFT JOIN paper_authors pa ON 
LLM    [data] claude-haiku-5-5 via data-latency (861 tok)
         1.50s, 2041 in / 268 out, $0.00034
TOOL   [data] run_sql(sql='SELECT p.arxiv_id, p.title, p.year, p.published, GROUP_CONCA') ok 0.0s | {'sql': "SELECT p.arxiv_id, p.title, p.year, p.published, GROUP_CONCAT(a.name, ' | ') AS authors FROM papers p LEFT JOIN paper_authors pa ON
LLM    [data] claude-haiku-5-5 via data-latency (1286 tok)
         3.20s, 2825 in / 693 out, $0.00063
ROUTE  -> research (plan step 2 of 2 (step 1 succeeded))
LLM    [research] claude-haiku-5-5 via research-detail (657 tok)
         1.65s, 2619 in / 247 out, $0.00039
TOOL   [research] search_papers(query='Bilevel Coordinated Reflection game-theoretic multi-agent re', arxiv_id='2609.02750', k='4') ok 0.24s | [arXiv:2609.02750, 5 Conclusion, p.7]; [arXiv:2609.02750, Front matter, p.1]; [arXiv:2609.02750, 1 Introduction, p.2]
TOOL   [research] search_papers(query='Why Do Multi-Agent LLM Systems Fail? failure taxonomy', arxiv_id='2503.13657', k='4') ok 0.24s | [arXiv:2503.13657, 4 The Multi-Agent System Failure Taxonomy, pp.7-8]; [arXiv:2503.13657, 4 The Multi-Agent System Failure Taxonomy, p.7]; [
LLM    [research] claude-haiku-5-5 via research-detail (4646 tok)
         6.23s, 9164 in / 1397 out, $0.00161
ROUTE  -> finalize (all 2 plan step(s) done)
LLM    [finalize] claude-haiku-5-5 via synthesis-detail (1270 tok)
         5.16s, 2025 in / 1317 out, $0.00086
FINAL  synthesis of 2 agent results; 7 citations; 0 failed steps
```

The corpus has two multi-agent papers from 2025 or later. One is from 2025 and analyzes why multi-agent LLM systems fail. The other is listed as 2026 and proposes a game-theoretic reflection method.

**1. Why Do Multi-Agent LLM Systems Fail? (2503.13657, 2025)**
Authors: Mert Cemri, Melissa Z. Pan, Shuyi Yang, et al.
- The paper builds MAST, an empirically derived taxonomy of 14 failure modes in three categories: system design, inter-agent misalignment, and task verification [arXiv:2503.13657, 4 The Multi-Agent System Failure Taxonomy, pp.7-8].
- Failures often trace to architecture and role or prompt specifications, not only the base model. Improving agent role specifications alone raised ChatDev's success rate by 9.4% with the same prompt and GPT-4o [arXiv:2503.13657, 4 The Multi-Agent System Failure Taxonomy, p.7].
- The authors argue that context or communication-protocol fixes are often insufficient for misalignment, and that sole reliance on final-stage verification is inadequate [arXiv:2503.13657, 4 The Multi-Agent System Failure Taxonomy, pp.7-8].
- The authors claim MAST-Data and MAST are the first empirically derived, comprehensive dataset and taxonomy focused on MAS failures [arXiv:2503.13657, 2.3 Related Datasets and Taxonomy, p.4].

**2. Bilevel Coordinated Reflection: A Game-Theoretic Approach to Multi-Agent LLM Systems (2609.02750, listed as 2026)**
Authors: Yihang Chen, Yuxiang Chen, Yuxuan Huang, et al.
- The paper models orchestrator–worker interaction as a bilevel coordination game and analyzes reflection-based memory updates as stochastic movement over memory states [arXiv:2609.02750, Front matter, p.1].
- It proves that no gate observing only the generated transcript can improve uniformly across text-indistinguishable environments, while an environment-grounded gate can [arXiv:2609.02750, 1 Introduction, p.1].
- The proposed method, Stochastic Reflective Memory Ascent (SRMA), converges exactly under calibration and non-degenerate corrective mass [arXiv:2609.02750, Front matter, p.1].
- On 500 SWE-bench instances, the Kimi-based system resolves 72.2%, versus 70.8% for a public mini-SWE-agent reference. The authors note this is not a controlled comparison [arXiv:2609.02750, Front matter, p.1; 5 Conclusion, p.7].

**Caveats:** These findings come from abstracts and selected passages. I did not check the full results sections. The search covered only papers with the `multi-agent` topic label, so 2025+ multi-agent work filed under other topics may be missing.



=== [d] Summarize the first one you listed.
    11.9s total, first streamed token 1.2s, 3 LLM calls (anthropic, openai), $0.0017, 5/5 citations verified, 0 errors

```
LLM    [supervisor] claude-haiku-5-5 via supervisor-latency (457 tok)
         1.80s, 712 in / 288 out, $0.00022
PLAN   summary: Summarize the paper 'Why Do Multi-Agent LLM Systems Fail?' (arXiv:2503
         why: The user wants a summary of one specific paper, which is the summary specialist's job, and the task names the paper explicitly with its arXiv ID.
ROUTE  -> summary (The user wants a summary of one specific paper, which is the summary specialist's job, and the task names the )
LLM    [summary] gpt-6-luna via summary-headings (401 tok)
         1.65s, 1257 in / 27 out, $0.00014
TOOL   [summary] get_paper(paper='2503.13657', section='None') ok 0.01s | {'arxiv_id': '2503.13657', 'title': 'Why Do Multi-Agent LLM Systems Fail?', 'section_filter': None, 'truncated': False, 'error': None}
LLM    [summary] gpt-6-luna via summary-headings (8621 tok)
         8.40s, 9413 in / 782 out, $0.00133
ROUTE  -> finalize (all 1 plan step(s) done)
FINAL  single-agent answer passed through; 5 citations; 0 failed steps
```

**Problem** – Multi-agent LLM systems promise benefits such as task decomposition and parallel reasoning, yet often achieve only modest gains over single-agent systems and simple baselines. The authors report failure rates of 41%–86.7% across seven open-source systems, motivating a systematic account of why these systems fail. [arXiv:2503.13657, 1 Introduction, p.1]

**Approach** – The authors develop MAST, a taxonomy grounded in analysis of more than 150 execution traces and refined through expert annotation, reaching inter-annotator agreement of κ = 0.88. They use it to label MAST-Data, a collection of 1,642 traces from seven frameworks, with an LLM annotator that achieves 94% accuracy and κ = 0.77 against experts. [arXiv:2503.13657, 3.1 Data Collection with Grounded Theory Analysis, p.5; 3.2 Standardizing Failure Labels via Inter-Annotator Agreement, p.5; 3.3 Enabling Scalable Annotation: The LLM-as-a-Judge Pipeline, p.6; 3.4 Constructing the Multi-Agent Dataset, p.6]

**Key results** – MAST defines 14 failure modes in three categories. **System design issues** include disobeying task or role specifications, repeating steps, losing conversation history, and missing termination conditions. **Inter-agent misalignment** includes conversation resets, failure to clarify, task derailment, withholding information, ignoring another agent’s input, and reasoning–action mismatches. **Task verification** covers premature termination, absent or incomplete verification, and incorrect verification. [arXiv:2503.13657, 4 The Multi-Agent System Failure Taxonomy, p.7] In a 210-trace breakdown, failures were attributed to system design (41.8%), inter-agent misalignment (36.9%), and task verification (21.3%). Targeted workflow changes improved ChatDev success by up to 15.6%; results also varied by system, so there is no one-size-fits-all fix. [arXiv:2503.13657, 5.1 Failure Breakdown in MAST-Data, p.8; 5.3 Beyond Model Capabilities: The Primacy of System Design, p.9]

**Limitations** – The authors explicitly say MAST is a foundational first step, not exhaustive. Initial interventions left unresolved failure modes and low completion rates, suggesting that more substantial design and model-level changes are needed. [arXiv:2503.13657, 4 The Multi-Agent System Failure Taxonomy, p.7; 5.3 Beyond Model Capabilities: The Primacy of System Design, p.9]



=== [e] Summarize recent news coverage of the Agent2Agent (A2A) protocol.
    26.6s total, first streamed token 1.3s, 5 LLM calls (anthropic, openai), $0.0023, 3/3 citations verified, 0 errors

```
LLM    [supervisor] claude-haiku-5-5 via supervisor-latency (273 tok)
         1.81s, 428 in / 123 out, $0.00010
PLAN   summary: Summarize recent web news coverage of the Agent2Agent (A2A) protocol, 
         why: The question asks for a summary of recent news coverage of a specific topic, which the summary agent handles via live web coverage, so a single step suffices.
ROUTE  -> summary (The question asks for a summary of recent news coverage of a specific topic, which the summary agent handles v)
LLM    [summary] gpt-6-luna via summary-headings (358 tok)
         1.65s, 1216 in / 96 out, $0.00017
TOOL   [summary] tavily_search [MCP:tavily](query='Agent2Agent A2A protocol recent news releases announcements ', max_results='6', search_depth='advanced', topic='news', time_range='year', include_images='False', include_image_descriptions='False', include_raw_content='False', include_domains='[]', exclude_domains='[]', country='', include_favicon='False', start_date='', end_date='', exact_match='None') ok 3.72s | https://www.precedenceresearch.com/insights/ai-age, https://www.linuxfoundation.org/press/a2a-protocol, https://tech-insider.org/ie/model-co
LLM    [summary] gpt-6-luna via summary-headings (2413 tok)
         2.74s, 3224 in / 172 out, $0.00041
TOOL   [summary] tavily_search [MCP:tavily](query='Google A2A protocol announcement latest 2025 version release', max_results='8', search_depth='advanced', topic='general', time_range='year', include_images='False', include_image_descriptions='False', include_raw_content='False', include_domains='[]', exclude_domains='[]', country='', include_favicon='False', start_date='', end_date='', exact_match='None') ERROR  0.86s | {'preview': 'Tavily tavily_search failed: Search failed (HTTP 429): Your request has been blocked due to excessive requests. Please reduce t
LLM    [summary] gpt-6-luna via summary-headings (2600 tok)
         4.38s, 3449 in / 405 out, $0.00055
TOOL   [summary] tavily_extract [MCP:tavily](urls="['https://opensource.googleblog.com/2026/04/a-year-of-open-c", extract_depth='advanced', include_images='False', format='markdown', include_favicon='False', query='A2A release history adoption version features launch Linux F') ERROR  0.89s | {'preview': 'Tavily tavily_extract failed: Extract failed (HTTP 429): Your request has been blocked due to excessive requests. Please reduce
TOOL   [summary] tavily_extract [MCP:tavily](urls="['https://thenextweb.com/news/google-cloud-next-ai-agents-ag", extract_depth='advanced', include_images='False', format='markdown', include_favicon='False', query='A2A protocol industry commentary production adoption Cloud N') ok 0.99s | https://thenextweb.com/news/google-cloud-next-ai-a
TOOL   [summary] tavily_search [MCP:tavily](query='A2A protocol version 1.0 announcement release Linux Foundati', max_results='4', search_depth='basic', topic='general', time_range='year', include_images='False', include_image_descriptions='False', include_raw_content='False', include_domains='[]', exclude_domains='[]', country='', include_favicon='False', start_date='', end_date='', exact_match='None') ok 2.39s | https://insights.bostonidentity.com/research/a2a-p, https://www.instagram.com/p/DcghrHvlJ1p, https://arstechnica.com/ai/2025/12/big-tech-joi
LLM    [summary] gpt-6-luna via summary-headings (5048 tok)
         8.99s, 5896 in / 887 out, $0.00103
ROUTE  -> finalize (all 1 plan step(s) done)
FINAL  single-agent answer passed through; 3 citations; 0 failed steps
```

### Recent coverage of Google’s Agent2Agent (A2A) protocol

Coverage traces A2A from Google’s launch on April 9, 2025, as a proposed “common language” for agents built on different frameworks, to its donation to the Linux Foundation in June 2025. Google presented the handover as a move toward vendor-neutral, community governance. [web: https://opensource.googleblog.com/2026/04/a-year-of-open-collaboration-celebrating-the-anniversary-of-a2a.html]

The most prominent recent announcement is the Linux Foundation’s first-year update, which said A2A had support from more than 150 organizations, integrations across Google, Microsoft, and AWS platforms, and production deployments. The Foundation highlighted A2A 1.0 as its first stable specification, citing multi-protocol support, enterprise multi-tenancy, updated security flows, signed Agent Cards for identity verification, and a migration path for early adopters. These are project-reported milestones rather than independent measurements. [web: https://www.linuxfoundation.org/press/a2a-protocol-surpasses-150-organizations-lands-in-major-cloud-platforms-and-sees-enterprise-production-use-in-first-year]

Industry reporting frames the protocol as part of Google’s broader enterprise-agent strategy—and as less visible to users than the company’s product announcements, but strategically significant for connecting agents across platforms. The Next Web reported production use at Microsoft, AWS, Salesforce, SAP, and ServiceNow, and described A2A as version 1.2, with cryptographically signed agent cards. That account differs in version numbering from the Foundation’s first-year release announcement, which emphasizes version 1.0. [web: https://thenextweb.com/news/google-cloud-next-ai-agents-agentic-era]

Commentary broadly treats A2A’s open governance and cross-vendor aim as an answer to fragmented agent ecosystems, not merely a Google feature. Still, the coverage offers stronger evidence of partner participation and announced deployments than of independently verified scale or interoperability in everyday production use. The reports also leave open how broadly the protocol is adopted beyond the named organizations. [web: https://opensource.googleblog.com/2026/04/a-year-of-open-collaboration-celebrating-the-anniversary-of-a2a.html]

