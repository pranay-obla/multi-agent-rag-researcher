# Bake-off outputs (gpt-6-luna vs claude-haiku-5-5)

> Raw answers from the model bake-off of 2026-10-19 (`notes/bakeoff.py`): the same prompts and identical tool outputs
> for both models. The scores and the routing rules derived from them are in `notes/step6_bakeoff.md`. The answers
> below are unchanged.

## research | gpt-6-luna | How does ReAct interleave reasoning traces and actions, and why does that help on HotpotQA?

ReAct alternates **thoughts, actions, and observations**: thoughts can break a question into steps and guide or reformulate searches; actions query an external source such as Wikipedia; observations supply information the model can use in later reasoning and its final answer. [arXiv:2210.03629, 3.2 Methods, pp.4-5] The reasoning helps the model plan and update its actions, while the actions let it gather information beyond its own internal knowledge. [arXiv:2210.03629, Abstract, p.1]

For HotpotQA, this can ground answers in retrieved facts and reduce hallucination and error propagation compared with reasoning from internal knowledge alone. [arXiv:2210.03629, Abstract, p.1] In the paper’s sampled examples, ReAct’s false-positive rate was lower than CoT’s (6% vs. 14%), though ReAct also had reasoning errors and uninformative search results. [arXiv:2210.03629, 3.3 Results And Observations, pp.5-6] The benefit is not a uniform accuracy win: ReAct slightly lagged CoT on HotpotQA (27.4 vs. 29.4), while combining ReAct with self-consistency improved prompting results. [arXiv:2210.03629, 3.3 Results And Observations, pp.5-6]

## research | gpt-6-luna | How does Self-RAG decide when to retrieve, and how does it critique its own output?

Self-RAG predicts a **Retrieve** token for each output segment, given the input and preceding text. It retrieves when retrieval is judged useful; at inference, this can be controlled by triggering retrieval when the normalized probability of **Retrieve=Yes** exceeds a chosen threshold. A lower or higher threshold can tune retrieval frequency to the task—for example, favoring retrieval for factual accuracy and less retrieval for open-ended writing. [arXiv:2310.11511, 3.1 Problem Formalization And Overview, p.4] [arXiv:2310.11511, 3.3 Self-rag Inference, p.6]

When retrieval occurs, the model critiques the passage’s **relevance**, whether the generated segment is **supported** by it, and the response’s **overall utility**. It uses these reflection-token scores to rank candidate continuations during segment-level beam search: the scores can be weighted to prioritize a criterion such as evidential support, or used as hard constraints to discard continuations with undesirable critiques. [arXiv:2310.11511, 3.1 Problem Formalization And Overview, p.4] [arXiv:2310.11511, 3.3 Self-rag Inference, p.6]

## research | gpt-6-luna | What failure modes did the 'Why Do Multi-Agent LLM Systems Fail?' study identify?

The study’s MAST taxonomy identifies 14 fine-grained failure modes in three categories. The provided passages name these modes:

- **System design issues:** failing to follow task requirements (11.8%); failing to follow agent roles (1.5%); repeating steps (15.7%); losing context (2.80%); and failing to recognize task completion (12.4%). [arXiv:2503.13657, 4 The Multi-Agent System Failure Taxonomy, p.7]
- **Inter-agent misalignment:** unexpected conversation resets (2.20%); proceeding on wrong assumptions instead of clarifying (6.80%); task derailment (7.40%); withholding crucial information (0.85%); ignoring other agents’ input (1.90%); and mismatches between reasoning and action (13.2%). [arXiv:2503.13657, 4 The Multi-Agent System Failure Taxonomy, pp.7-8]
- **Task verification:** inadequate verification that fails to detect or correct errors, or premature task termination. [arXiv:2503.13657, 4 The Multi-Agent System Failure Taxonomy, pp.7-8]

The provided passages do not name the individual fine-grained modes within the task-verification category. [arXiv:2503.13657, 4 The Multi-Agent System Failure Taxonomy, pp.7-8]

## research | gpt-6-luna | How does RAGAS measure faithfulness and answer relevance?

RAGAS uses LLM-based, reference-free evaluation. **Faithfulness** asks whether the answer’s claims can be inferred from the retrieved context; it first prompts an LLM to split the answer into short statements for assessment. The provided passage does not show the rest of the faithfulness scoring procedure. [arXiv:2309.15217, 3 Evaluation Strategies, pp.2-3]

**Answer relevance** asks whether the answer addresses the question. It penalizes redundant information and incomplete answers, and the described evaluation prompts an LLM to rank two candidate answers for relevance. [arXiv:2309.15217, 3 Evaluation Strategies, pp.2-3] [arXiv:2309.15217, 5 Experiments, p.5]

## research | gpt-6-luna | What is the lost-in-the-middle effect and what causes it?

The **lost-in-the-middle effect** is a U-shaped pattern: language models often use relevant information best when it appears near the beginning or end of a long context, and perform worse when it is in the middle. [arXiv:2307.03172, Front matter, p.1] The authors connect this pattern to the human serial-position effect, in which people tend to recall the first and last items in a list best. [arXiv:2307.03172, 6.3 The Serial-Position Effect, pp.10-11]

**What causes it is not established by the provided passages.** The authors investigate whether model architecture, query-aware contextualization, or instruction fine-tuning plays a role, describing these as preliminary investigations. [arXiv:2307.03172, 4 Why Are Language Models Not Robust to Changes in the Position of Relevant Information?, p.7] The effect is notable because Transformer self-attention is technically equally capable of retrieving any token in the context, so the passages do not point to a definitive cause. [arXiv:2307.03172, 6.3 The Serial-Position Effect, pp.10-11]

## research | gpt-6-luna | How do MCP and A2A differ for coordinating agents?

- **MCP** is aimed primarily at agent-to-tool integration: agents access capabilities through structured tool invocation. In the study’s implementation, coordination takes two stages—transport initialization and tool invocation—using 4 coordination primitives. [arXiv:2607.23884, 2.1 Agentic Communication, p.5] [arXiv:2607.23884, 5.1 Analysis of Implementation and Coordination Complexity, pp.13-14]
- **A2A** is aimed at agent-to-agent collaboration, with protocol-level support for discovery, delegation, task progress, and completion. Its implementation uses 6 stages and 10 coordination primitives, so it has a richer workflow but more orchestration complexity. [arXiv:2607.23884, 2.1 Agentic Communication, p.5] [arXiv:2607.23884, 5.1 Analysis of Implementation and Coordination Complexity, pp.13-14]
- The key practical difference is **stateful, multi-turn work**: A2A supports task states and input-required interactions; MCP does not natively track tasks or conversations, so applications must implement that logic. [arXiv:2607.23884, 5.2 Analysis of Requirements Fulfilment, pp.14-15]
- Both support asynchronous/streaming communication and interoperability, but neither provides native protocol-level tracing for an entire multi-agent collaboration. [arXiv:2607.23884, 5.2 Analysis of Requirements Fulfilment, pp.14-15]

## research | gpt-6-luna | How does Toolformer decide whether an API call is useful?

Toolformer treats an API call as useful when its result helps predict the text that follows. During filtering, it assigns calls an \(L_i^{-}\) score: higher scores typically indicate useful calls, while lower scores indicate the call adds little information for predicting future tokens. [arXiv:2302.04761, 5 Analysis, p.9]

At decoding time, it calls a tool by emitting the `<API>` token; with the modified strategy, it emits that token if it is among the \(k\) most likely next tokens. [arXiv:2302.04761, 5 Analysis, pp.8-9]

The provided passages do not give the exact formula or threshold for \(L_i^{-}\), so they do not specify precisely how the usefulness score is calculated.

## research | gpt-6-luna | What did OpenAI announce at its October 2026 DevDay?

The provided passages do not say what OpenAI announced at its October 2026 DevDay. A source describing that event is missing.

## research | claude-haiku-5-5 | How does ReAct interleave reasoning traces and actions, and why does that help on HotpotQA?

**How ReAct interleaves reasoning and acting**

ReAct generates "reasoning traces and task-specific actions in an interleaved manner," where thoughts help "induce, track, and update action plans," and actions let the model "gather additional information from external sources" [arXiv:2210.03629, Abstract, p.1]. On HotpotQA, each exemplar is a thought-action-observation loop. Thoughts decompose questions, extract information from Wikipedia observations, perform commonsense or arithmetic reasoning, guide search reformulation, and synthesize the final answer. Actions are Wikipedia API searches [arXiv:2210.03629, 3.2 Methods, pp.4-5] [arXiv:2210.03629, Abstract, p.1].

**Why it helps on HotpotQA**

- Grounding: CoT hallucination is its main failure mode (56%), with a higher false-positive rate than ReAct (14% vs. 6%). ReAct's trajectories are "more grounded, fact-driven, and trustworthy, thanks to the access of an external knowledge base" [arXiv:2210.03629, 3.3 Results And Observations, p.6].
- Reasoning guides acting: ReAct beats Act-only, which the authors credit to "the value of reasoning to guide acting, especially for synthesizing the final answer" [arXiv:2210.03629, 3.3 Results And Observations, pp.5-6].

**Caveats and disagreements**

- Raw accuracy does not favor ReAct alone on HotpotQA: ReAct scores 27.4 EM vs. CoT's 29.4 [arXiv:2210.03629, 3.3 Results And Observations, pp.5-6]. The structure costs flexibility, and ReAct's reasoning error rate is higher (47% vs. 16%) [arXiv:2210.03629, 3.3 Results And Observations, p.6].
- Failed searches also hurt: noninformative search accounts for 23% of ReAct's errors [arXiv:2210.03629, 3.3 Results And Observations, p.6].
- The best HotpotQA method is ReAct→CoT-SC, which falls back to CoT-SC when ReAct does not answer within 7 steps [arXiv:2210.03629, 3.2 Methods, p.5]. The passages do not give this combined score, so I cannot report its margin.

## research | claude-haiku-5-5 | How does Self-RAG decide when to retrieve, and how does it critique its own output?

**Deciding when to retrieve**

- SELF-RAG predicts a Retrieve reflection token at each step. For every input and preceding generation, the model decodes this token to evaluate whether retrieval is useful [arXiv:2310.11511, 3.1 Problem Formalization And Overview, p.4]. If retrieval is not needed, it generates the next segment as a standard LM would [arXiv:2310.11511, 3.1 Problem Formalization And Overview, p.4].
- Alternatively, a threshold can be set: retrieval is triggered when the normalized probability of Retrieve=Yes exceeds it [arXiv:2310.11511, 3.3 Self-rag Inference, p.6].
- The ablations compare this adaptive threshold with "Hard constraints" (retrieving whenever Retrieve=Yes) and with always retrieving the top-1 document [arXiv:2310.11511, 5.2 Analysis, p.9]. The paper reports that always using top-1 passages causes a large drop on PopQA and ASQA, but it does not report a direct threshold-versus-hard-constraint comparison in the passages provided.

**Critiquing its own output**

- After retrieval, the model emits critique tokens: ISREL (is the passage relevant), ISSUP (is the segment supported by the passage), and ISUSE (is the overall response useful) [arXiv:2310.11511, 3.1 Problem Formalization And Overview, p.4].
- During tree decoding, each candidate segment is scored by its generation probability plus a weighted sum of critique-token probabilities over ISREL, ISSUP, and ISUSE [arXiv:2310.11511, 3.3 Self-rag Inference, p.6]. The weights can be adjusted at inference time, and undesirable critique tokens (e.g., ISSUP=No support) can be used as hard filters [arXiv:2310.11511, 3.3 Self-rag Inference, p.6].
- Removing ISSUP from the beam search hurts performance on ASQA [arXiv:2310.11511, 5.2 Analysis, p.9].

**Gaps:** The passages do not describe how the critic's training labels are produced beyond saying the critic model C inserts reflection tokens offline [arXiv:2310.11511, 3.1 Problem Formalization And Overview, p.4]. No web results were provided.

## research | claude-haiku-5-5 | What failure modes did the 'Why Do Multi-Agent LLM Systems Fail?' study identify?

The study, as excerpted here, groups failures into three categories (FC1–FC3) within a 14-mode taxonomy called MAST [arXiv:2503.13657, 4 The Multi-Agent System Failure Taxonomy, p.7]. The passages do not give the full list. Only FC1 and FC2 modes are described, and FC3 is named without its modes.

**FC1: System Design Issues** [arXiv:2503.13657, 4 The Multi-Agent System Failure Taxonomy, p.7]
- Failing to follow task requirements (FM-1.1, 11.8%)
- Failing to follow agent roles (FM-1.2, 1.5%)
- Step repetitions (FM-1.3, 15.7%)
- Context loss (FM-1.4, 2.80%)
- Not recognizing task completion (FM-1.5, 12.4%)

The authors argue these often trace to design flaws, not just model limits. In one ChatDev example, improving agent role specifications alone raised success by 9.4% with the same prompt and model [arXiv:2503.13657, 4 The Multi-Agent System Failure Taxonomy, p.7].

**FC2: Inter-Agent Misalignment** [arXiv:2503.13657, 4 The Multi-Agent System Failure Taxonomy, pp.7-8]
- Unexpected conversation resets (FM-2.1, 2.20%)
- Proceeding on wrong assumptions instead of seeking clarification (FM-2.2, 6.80%)
- Task derailment (FM-2.3, 7.40%)
- Withholding crucial information (FM-2.4, 0.85%)
- Ignoring other agents' input (FM-2.5, 1.90%)
- Mismatches between reasoning and action (FM-2.6, 13.2%)

**FC3: Task Verification** [arXiv:2503.13657, 4 The Multi-Agent System Failure Taxonomy, pp.7-8]
- Described generally as inadequate verification that fails to detect or correct errors, or premature task termination. No individual FC3 modes or percentages are given in the passages.

**Gaps:** The passages do not define what the percentages measure, and they do not give the names or rates for FC3 modes or the remaining modes beyond those listed.

## research | claude-haiku-5-5 | How does RAGAS measure faithfulness and answer relevance?

**Faithfulness:** RAGAS treats an answer as faithful if its claims can be inferred from the retrieved context [arXiv:2309.15217, 3 Evaluation Strategies, pp.2-3]. An LLM first decomposes the answer into a set of statements, S(as(q)), using a prompt that splits each sentence into shorter assertions [arXiv:2309.15217, 3 Evaluation Strategies, pp.2-3]. The provided text cuts off before the step that checks each statement against the context, so the scoring formula is not in the material I was given.

**Answer relevance:** The answer should address the question and be appropriate for it. The metric penalizes redundant information or incomplete answers [arXiv:2309.15217, 5 Experiments, p.5]. The provided passage shows a ranking prompt that asks an LLM to rank candidate answers by answer relevancy [arXiv:2309.15217, 5 Experiments, p.5]. The definition sentence is cut off at the start of the passage, and the material does not give a numeric scoring procedure.

**Validation:** On WikiEval, human annotators made pairwise comparisons. For faithfulness, they chose the more faithful of two answers, one generated with context and one without [arXiv:2309.15217, 4 The WikiEval Dataset, pp.4-5]. For answer relevance, a deliberately incomplete answer was generated as the lower-relevance candidate, and annotators picked the more relevant one [arXiv:2309.15217, 4 The WikiEval Dataset, pp.4-5]. The paper reports that RAGAS agrees with humans much more closely than the baselines, especially for faithfulness and answer relevance [arXiv:2309.15217, 6 Conclusions, p.5]. Agreement on answer relevance was lower, which the authors attribute to subtle differences between candidate answers [arXiv:2309.15217, 5 Experiments, p.5].

**Other sources:** The Graph RAG paper names "faithfulness" and "answer relevance" as RAGAS criteria but does not describe how they are measured [arXiv:2404.16130, 2.4 RAG evaluation criteria, pp.3-4].

**Missing:** The full faithfulness verification step, the final score formula, and the complete answer relevance definition.

## research | claude-haiku-5-5 | What is the lost-in-the-middle effect and what causes it?

**Effect:** Performance is often highest when relevant information is at the beginning or end of the input context, and it degrades significantly when the model must use information in the middle of a long context, even for explicitly long-context models [arXiv:2307.03172, Front matter, p.1]. The authors' tasks were multi-document question answering and key-value retrieval [arXiv:2307.03172, Front matter, p.1].

**Cause:** The provided passages do not establish a cause.

- The paper draws an analogy to the human serial-position effect, where people best remember the first and last items of a list [arXiv:2307.03172, 6.3 The Serial-Position Effect, pp.10-11]. This is a comparison, not an explanation of the mechanism.
- The authors note that this is "perhaps surprising" because Transformer self-attention can in principle retrieve any token in its context equally well [arXiv:2307.03172, 6.3 The Serial-Position Effect, pp.10-11]. This points to the gap but does not explain it.
- Section 4 says the authors conducted "preliminary investigations" into model architecture (decoder-only vs. encoder-decoder), query-aware contextualization, and instruction fine-tuning [arXiv:2307.03172, 4 Why Are Language Models Not Robust to Changes in the Position of Relevant Information?, p.7]. The findings from those investigations are not in the provided material.

To answer the causal part, the results of the Section 4 investigations, which are missing here, would be needed.

## research | claude-haiku-5-5 | How do MCP and A2A differ for coordinating agents?

**Core difference:** MCP is aimed mainly at agent-to-tool integration, while A2A targets agent-to-agent collaboration such as delegation, long-running tasks, and progress reporting [arXiv:2607.23884, 2.1 Agentic Communication, p.5].

**Coordination overhead (their implementations):**
- The A2A implementation had 1898 lines of code, 10 coordination primitives, and 6 coordination stages per interaction. The MCP implementation had 1255 lines, 4 primitives, and 2 stages [arXiv:2607.23884, 5.1 Analysis of Implementation and Coordination Complexity, pp.13-14].
- The authors conclude MCP follows a "lighter-weight coordination model with lower orchestration complexity and a smaller coordination failure surface" [arXiv:2607.23884, 5.1 Analysis of Implementation and Coordination Complexity, pp.13-14].

**Requirements:**
- MCP meets 5 requirements, partially meets 1 (observability), and does not meet 1 (multi-turn conversations). A2A meets 6 and partially meets observability [arXiv:2607.23884, 5.2 Analysis of Requirements Fulfilment, pp.14-15].
- The key distinction is multi-turn, stateful task handling. A2A supports task states and input-required interactions at the protocol level, whereas MCP requires explicit application-layer orchestration [arXiv:2607.23884, 5.2 Analysis of Requirements Fulfilment, pp.14-15].
- Discoverability differs in mechanism: MCP uses server-exposed tools and capabilities, while A2A uses Agent Cards and Agent Skills [arXiv:2607.23884, 5.2 Analysis of Requirements Fulfilment, pp.14-15].

**Caveats:**
- The MCP design was evaluated under its official specification. A shared-mailbox or task-queue design over MCP resources could support asynchronous coordination, but would push correlation and context management into the application [arXiv:2607.23884, 4.1 MCP-Based Implementation, p.11].
- The LOC, primitive, and stage counts describe this study's specific implementations, not the protocols in general. The passages provided do not include any other evaluation to confirm them.

## research | claude-haiku-5-5 | How does Toolformer decide whether an API call is useful?

The provided passages only partly answer this. They describe the filtering score and the decoding-time decision, but not how the score is computed.

**Filtering (training data):** Toolformer uses a score L⁻ᵢ as a filtering criterion for API calls. Higher values generally mark calls that are useful for predicting future tokens, and lower values mark calls that add no useful information [arXiv:2302.04761, 5 Analysis, p.9]. The passages do not give the formula for L⁻ᵢ, so I cannot say exactly how it is calculated. There are exceptions: a "Fast train success" call gives no relevant information but still reduces perplexity [arXiv:2302.04761, 5 Analysis, p.9].

**Inference (model behavior):** At decoding time, the model makes a call when the `<API>` token is among its k most likely tokens. Greedy decoding (k = 1) triggers calls for 40.3% of T-REx examples and 8.5% of WebQS examples. This rises to 98.1% and 100% at k = 10 [arXiv:2302.04761, 5 Analysis, pp.8-9]. At k = 1 the model is somewhat calibrated: it calls APIs on examples it would otherwise perform badly on, but this calibration is lost at higher k [arXiv:2302.04761, 5 Analysis, pp.8-9].

**Limitations:** The model is sensitive to the exact wording of its input when deciding whether to call an API [arXiv:2302.04761, 7 Limitations, p.11]. It also does not account for the tool-dependent computational cost of a call [arXiv:2302.04761, 7 Limitations, p.11].

Missing from the material: the definition of L⁻ᵢ and the exact filtering threshold.

## research | claude-haiku-5-5 | What did OpenAI announce at its October 2026 DevDay?

The provided material does not answer this question. None of the passages mention OpenAI, DevDay, or any October 2026 event. All of them come from the OpenHands paper (arXiv:2407.16741), which describes an open platform for AI software developer agents [arXiv:2407.16741, Abstract, p.1]. No web results were included.

To answer, I would need OpenAI's own DevDay 2026 announcements or press coverage, supplied as web results or passages. I have not filled the gap from memory, and I cannot confirm from these materials that such an event took place in October 2026.

## summary | gpt-6-luna | 2210.03629

**Problem** – Language models can reason through chain-of-thought but may hallucinate or propagate errors; action-oriented agents, meanwhile, often lack high-level reasoning and struggle to plan or track state. The paper asks whether combining reasoning with interaction can improve both knowledge-intensive tasks and long-horizon decision making. [arXiv:2210.03629, 1 Introduction, p.1]

**Approach** – ReAct prompts a language model to interleave free-form reasoning traces (“thoughts”) with task-specific actions and environment observations. Thoughts can decompose goals, track progress, or revise plans; actions gather external information or change the environment. The authors evaluate few-shot prompting on HotpotQA, Fever, ALFWorld, and WebShop, and also test combinations with chain-of-thought self-consistency and fine-tuning. [arXiv:2210.03629, 2 Reac T: Synergizing Reasoning + Acting, p.3] [arXiv:2210.03629, 3.2 Methods, p.4]

**Key results** – On knowledge tasks, ReAct beats action-only prompting; on Fever it also exceeds CoT (60.9% vs. 56.3% accuracy), while on HotpotQA it trails CoT slightly (27.4 vs. 29.4 exact match). Combining ReAct with CoT self-consistency performs best among the tested prompting methods, outperforming CoT self-consistency with 21 samples using only 3–5 samples. Human analysis found fewer hallucination-related false positives for ReAct than CoT (6% vs. 14%). [arXiv:2210.03629, 3.3 Results And Observations, p.5] On ALFWorld, the best ReAct trial reaches 71% success, compared with 45% for action-only and 37% for BUTLER; on WebShop, ReAct improves success rate by 10 percentage points over the previous best. [arXiv:2210.03629, 4 Decision Making Tasks, p.7]

**Limitations** – The Wikipedia API retrieves only limited passage information and is weaker than state-of-the-art retrievers. ReAct can loop or make reasoning errors, and uninformative searches can derail it. Few-shot prompting also limits demonstrations for complex tasks; the authors identify high-quality training data and scaling as future needs. [arXiv:2210.03629, 3.1 Setup, p.4] [arXiv:2210.03629, 3.3 Results And Observations, p.5] [arXiv:2210.03629, 6 Conclusion, p.9]

## summary | gpt-6-luna | 2309.11495

**Problem** – Large language models can produce fluent but factually incorrect claims, especially for less common facts; errors can compound in longer generations. The paper asks whether a model can deliberate on its own answers to detect and correct such hallucinations. [arXiv:2309.11495, 1 Introduction, p.1]

**Approach** – Chain-of-Verification (CoVe) has the model draft an answer, generate questions that check its factual claims, answer those questions, then produce a revised response. The authors compare joint verification with variants that separate verification from the draft, including factored verification, where each question is answered independently without access to the original response. They evaluate the method using Llama 65B on list-generation, closed-book MultiSpanQA, and biography-generation tasks; the experiments do not use external tools. [arXiv:2309.11495, 3 Chain-of-verification, p.3] [arXiv:2309.11495, 3.3 Execute Verifications, p.4] [arXiv:2309.11495, 4.1 Tasks, p.5] [arXiv:2309.11495, 4.1.4 Longform Generation Of Biographies, p.6]

**Key results** – CoVe improved results across the evaluated tasks. On Wikidata list questions, precision more than doubled, from 0.17 to 0.36, while hallucinated answers fell from 2.95 to 0.68 on average. On MultiSpanQA, F1 increased 23%, from 0.39 to 0.48. For biographies, FACTSCORE rose from 55.9 for the few-shot baseline to 71.4 with factor+revise; factored CoVe scored 63.7, above joint CoVe’s 60.8. Across tasks, factored or 2-step verification generally outperformed joint verification, consistent with reducing copying of errors from the initial answer. The paper also reports that about 70% of individual verification answers were correct, compared with about 17% of baseline list entities. [arXiv:2309.11495, 4.3 Results, p.6]

**Limitations** – CoVe reduces but does not eliminate factual errors, and the experiments address directly stated factual inaccuracies rather than errors in reasoning or opinions. Its gains depend on the model’s underlying knowledge and capabilities; generating verification steps also adds computational expense. The authors leave tool-assisted verification, such as retrieval, for future work. [arXiv:2309.11495, 6 Limitations, p.9]

## summary | gpt-6-luna | 2607.23884

**Problem** – The paper asks whether MCP, originally designed for connecting LLM applications to tools and data, can also support coordination between agents, or whether a purpose-built inter-agent protocol such as A2A is needed. This matters because multi-agent LLM systems require coordination across heterogeneous components, including delegation, iterative feedback, and task tracking. [arXiv:2607.23884, 1 Introduction, p.2]

**Approach** – The authors implement the same fixed workflow using each protocol: an LLM-based solution agent generates an Emfatic domain model, while syntactic and semantic supervisors validate it and provide feedback for retries. They compare the implementations against seven requirements—discoverability, multi-part messaging, multi-turn conversations, asynchronous communication, observability, interoperability, and access control—and examine implementation and coordination complexity. The implementations were validated with 30 prompts, but the study is framed as a qualitative engineering comparison, not a performance benchmark. [arXiv:2607.23884, 3.1 Software Engineering Task, p.6; 3.2 Requirements, p.8; 5 Evaluation, p.12]

**Key results** – MCP offers a lighter coordination model: its implementation used 1,255 lines of code, 4 coordination primitives, and 2 coordination stages per interaction, versus A2A’s 1,898 lines, 10 primitives, and 6 stages. MCP met 5 requirements, partially met observability, and lacked native support for multi-turn conversations. A2A met 6 requirements and partially met observability; its task lifecycle and input-required states support stateful, multi-turn interactions natively. Neither protocol provides native end-to-end tracing or super-task IDs. The authors conclude that MCP can coordinate agents in constrained settings, but application logic must manage conversation state and task lifecycles; A2A provides richer protocol support at greater complexity. [arXiv:2607.23884, 5.1 Analysis of Implementation and Coordination Complexity, p.13; 5.2 Analysis of Requirements Fulfilment, p.14; 6 Conclusions, p.15]

**Limitations** – The workflow is fixed, and dynamic coordination is out of scope. The evaluated pattern is narrow, so the findings are design observations, not general claims about protocol suitability. The text reports no comparative performance or success-rate results for the 30 prompts. [arXiv:2607.23884, 3.1 Software Engineering Task, p.6; 3.2 Requirements, p.8; 5 Evaluation, p.12; 6 Conclusions, p.15]

## summary | claude-haiku-5-5 | 2210.03629

**Problem.** Large language models have mostly been studied for either reasoning (e.g., chain-of-thought, CoT) or acting (e.g., action plan generation), and the two have rarely been combined. Pure CoT is a static, ungrounded "black box" that hallucinates facts and propagates errors, while action-only agents lack the high-level planning and exception handling that verbal reasoning provides. [arXiv:2210.03629, Introduction, p.1]

**Approach.** ReAct augments an agent's action space with free-form "thoughts" that do not affect the environment but update the context for later steps. A frozen PaLM-540B is prompted with one to six human-written trajectories of thoughts, actions, and observations. Thoughts are dense in reasoning tasks and sparse in decision-making tasks. [arXiv:2210.03629, Section 2, p.3] On HotpotQA and FEVER, the agent uses a simple Wikipedia API (search, lookup, finish). The paper also proposes combining ReAct with CoT-SC, switching in either direction based on heuristics. [arXiv:2210.03629, Section 3.1–3.2, p.4]

**Key results.**
- On HotpotQA, ReAct scores 27.4 EM versus 29.4 for CoT. On FEVER, ReAct scores 60.9 versus 56.3. [arXiv:2210.03629, Section 3.3, p.5]
- Error analysis on HotpotQA: CoT hallucinates in 56% of its failures, while ReAct's main failure mode is reasoning error (47%). [arXiv:2210.03629, Section 3.3, p.5]
- Combining methods yields the best prompting results. ReAct→CoT-SC is best on HotpotQA and CoT-SC→ReAct is best on FEVER, and both reach CoT-SC's 21-sample performance with only 3–5 samples. [arXiv:2210.03629, Section 3.3, p.6]
- Finetuning on 3,000 trajectories makes ReAct the strongest of the four methods on HotpotQA. [arXiv:2210.03629, Section 3.3, p.6]
- On ALFWorld, the best ReAct trial reaches 71% success, versus 45% for Act and 37% for BUTLER. The worst ReAct trial (48%) beats the best of both baselines. [arXiv:2210.03629, Section 4, Results, p.9]
- On WebShop, one-shot ReAct gives an absolute 10% success-rate gain over the previous best imitation/RL method. [arXiv:2210.03629, Section 4, Results, p.9]

**Limitations.** Experiments rely on PaLM-540B, which is not openly available; GPT-3 results are in an appendix. The Wikipedia action space is weak compared with modern retrievers. ReAct's fixed thought-action structure reduces flexibility and can cause repetitive loops. Prompting-only ReAct struggles with large action spaces that exceed the context limit. Finetuning results are preliminary. [arXiv:2210.03629, Section 3.3, p.5; Section 6, p.9]

*Note: this summary covers the main text through the Ethics Statement. Appendices are not included in the provided text.*

## summary | claude-haiku-5-5 | 2309.11495

**Problem.** Large language models often generate plausible but factually incorrect content, called hallucination. This persists across tasks such as summarization and dialogue, and it is not resolved by scaling data or model size [arXiv:2309.11495, Introduction, p.1; Related Work, p.2]. Hallucinations are especially common for rare facts and in long-form generation [arXiv:2309.11495, Introduction, p.1].

**Approach.** The authors propose Chain-of-Verification (CoVe), which uses the same LLM to check its own draft. The four steps are: (1) generate a baseline response; (2) plan verification questions that test the draft's factual claims; (3) answer those questions; and (4) generate a final verified response [arXiv:2309.11495, Section 3, p.3]. The paper compares several execution variants. In *joint* planning and execution, questions and answers share one prompt. In *2-step*, planning and answering use separate prompts, and the answering prompt sees only the questions. In *factored*, each question is answered in its own prompt with no baseline response in context. *Factor+revise* adds an explicit cross-check step [arXiv:2309.11495, Section 3.3, p.4–5]. Experiments use Llama 65B with few-shot prompting and greedy decoding [arXiv:2309.11495, Section 4.2, p.6].

**Key results.**
- *Wikidata list questions:* precision rises from 0.17 to 0.36. Negative (hallucinated) entities fall from 2.95 to 0.68, and positives fall from 0.59 to 0.38 [arXiv:2309.11495, Section 4.3, p.6].
- *MultiSpanQA (closed book):* F1 rises 23%, from 0.39 to 0.48 [arXiv:2309.11495, Section 4.3, p.6].
- *Biographies (FActScore):* the few-shot baseline scores 55.9 and factor+revise scores 71.4, a 28% gain. Factored (63.7) beats joint (60.8). CoVe outperforms ChatGPT, InstructGPT, and PerplexityAI on this metric [arXiv:2309.11495, Section 4.3, p.6].
- Instruction-tuned Llama 2 Chat and chain-of-thought prompting do not reduce hallucinations [arXiv:2309.11495, Section 4.3, p.6].
- On Wikidata, about 17% of baseline entities are correct, but about 70% of individual verification questions are answered correctly [arXiv:2309.11495, Section 4.3, p.6].

**Limitations.** CoVe reduces but does not eliminate hallucinations. The evaluation covers only directly stated factual errors, not faulty reasoning or opinions. Gains are bounded by the model's own knowledge, and the extra verification tokens add computational cost. The authors suggest tool use, such as retrieval, as future work [arXiv:2309.11495, Limitations, p.9; Conclusion, p.9].

*Coverage note:* This summary covers the text through the Limitations section. The references and appendix were not included.

## summary | claude-haiku-5-5 | 2607.23884

**Problem.** Agentic LLM systems increasingly use MCP, designed for tool and data access, for inter-agent coordination, even though A2A was designed specifically for agent-to-agent communication. The paper asks whether MCP can be reused for this role or whether A2A is needed. The literature has not compared the two empirically in this setting [arXiv:2607.23884, Introduction, p.2].

**Approach.** The authors implement the same multi-agent workflow twice, once with MCP and once with A2A. The workflow takes a natural-language prompt and produces an Emfatic domain model. A collaboration agent coordinates a solution agent and syntactic and semantic supervisor agents in a retry-and-refine loop [arXiv:2607.23884, 3.1 Software Engineering Task, p.6]. Each MCP agent is an MCP server exposing one root tool, while the A2A version uses tasks, task and context IDs, status events, and artifacts [arXiv:2607.23884, 4.1 MCP-Based Implementation, p.10; 4.2 A2A-Based Implementation, p.11]. Both are evaluated against seven requirements: discoverability, multi-part messaging, multi-turn conversations, asynchronous communication, observability, interoperability, and access control [arXiv:2607.23884, 3.2 Requirements, p.8].

**Key results.**
- Both versions were validated on 30 prompts (10 simple, 20complex) [arXiv:2607.23884, 5 Evaluation, p.12].
- Code size: 1,255 LOC for MCP versus 1,898 for A2A, about 51% more for A2A [arXiv:2607.23884, 5.1 Analysis of Implementation and Coordination Complexity, p.13].
- Coordination primitives: 4 for MCP versus 10 for A2A. Coordination stages per interaction: 2 versus 6 [arXiv:2607.23884, 5.1, p.13].
- Requirements: MCP fully meets five (R1, R2, R4, R6, R7), partially meets R5, and does not meet R3. A2A fully meets six and partially meets R5 [arXiv:2607.23884, 5.2 Analysis of Requirements Fulfilment, p.14].
- The main gap is multi-turn state. A2A's input-required state supports it natively. With MCP, the application must implement it [arXiv:2607.23884, 5.2, p.14].

**Limitations.**
- The study is an experience report on one narrow coordination pattern, not a benchmark, and the authors explicitly disclaim general claims of protocol superiority [arXiv:2607.23884, Abstract, p.1; 3.2, p.8].
- Requirements are assessed qualitatively. R3 was judged from specifications because the agents did not request clarification [arXiv:2607.23884, 3.2, p.8].
- Only one LLM (qwen2.5-coder:32b) was used, and the text reports no pass rates for the 30 prompts [arXiv:2607.23884, 4.1, p.10].
- An MCP design based on shared resources or queues was not evaluated [arXiv:2607.23884, 4.1, p.10].

This summary covers the full text supplied, from the front matter through the Conclusions.
