# Step 9: Cutting time to first answer token (2026-10-21)

## Changes (switchable with FAST_PATHS=0 for A/B runs)

1. **Research pre-search**: `search_papers(task, k=6)` runs before the Research agent's first model call and the
   passages go into its first message (skipped for web/news/"latest" tasks).
2. **Summary pre-fetch**: when the task names a paper (arXiv ID or double-quoted title), `get_paper` runs before
   the Summary agent's first model call. The supervisor prompt now asks for quoted titles.
3. **Terse middle steps**: in multi-step plans, every step except the last is told its result goes to the next
   step, so it returns only the needed facts.
Kept, by choice: the separate merge (synthesis) call for multi-step answers. Not tried: lower reasoning effort,
rule-based routing shortcut.

## Measurement mistake caught

The first "fast-paths-on" run (15 questions) measured a server without the changes: every first Research call was
~350 prompt tokens (no passages), Summary still made a tool-choosing call, and no timeline showed "(prefetch)".
Most likely another server still held port 8090. `/api/health` now reports `fast_paths`, `pid` and `started_at`,
the server logs the setting at startup, and `notes/measure_latency.py` refuses to run when its `--label` doesn't
match the server.

## A/B result (local, warm, same machine, 3 runs each; `notes/latency_runs.jsonl`)

Server pid 96840 = fast paths off, pid 97886 = on (both confirmed by `/api/health`).

| Question | TTFT off (median, range) | TTFT on (median, range) | Model calls off → on | Notes |
|---|---|---|---|---|
| Summarize the ReAct paper | 4.13 s (3.82-4.37) | 3.61 s (3.25-4.58) | 3 → 2 | pre-fetch removes gpt-6-luna's tool-choosing call; cost $0.00195 → $0.00168 |
| What is the lost-in-the-middle effect? | 7.37 s (6.11-10.02) | 5.44 s (5.34-6.99) | 4-5 → 3 | one search round fewer |
| How does Self-RAG decide when to retrieve? | 5.20 s (4.35-5.96) | 5.94 s (4.78-5.94) | 3-4 → 3 | no gain; agent searched again |
| Which RAG papers are from 2024 and what do they propose? | 13.29 s (12.83-17.07) | 14.71 s (12.24-15.58) | 6-7 → 6-7 | data step faster (1.9-3.9 s vs 3.5-3.9 s), research step slower |
| How many tool-use papers, from which years? | 2.93 s | 2.93 s | 3 → 3 | unaffected (control) |

The 6 earlier unconfirmed runs per question behaved like "off" and agree with these medians (summary 4.30 s,
Self-RAG 5.20 s, lost-in-the-middle 7.37 s, multi-step 13.72 s, data 2.78 s over 9 runs).

## Findings

- After the pre-search, the Research agent still made another `search_papers` call in 6 of 6 corpus runs, so the
  pre-search usually replaced its first search rather than letting it answer straight away.
- In multi-step plans the research task is written before the data step has found the papers, so the pre-search
  query is generic; the agent then searched paper by paper anyway, with a larger prompt.
- With 3 runs per question, differences under about 1 s are within run-to-run noise (single runs of the same
  question varied by 2-5 s).

## Later changes

- **Confirmed on the full test set:** the evaluation (`docs/evaluation.md` §5.3) compared fast paths on and off over
  all 28 questions. Median time to the first answer token was 4.32 s vs 6.07 s, cost per question $0.00168 vs
  $0.00217. Faithfulness, answer relevancy and factual recall stayed within 0.02. Without the pre-fetch the
  agents searched more, so context recall was higher (0.98 vs 0.93) and context precision lower (0.81 vs 0.88).
