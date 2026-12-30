# Notes

I wrote these while building the project, one for each stage. They are a record of the work, so early notes describe
plans that later changed. Most end with a "Later changes" section that says how. For the system as it is now, read
[docs/architecture.md](../docs/architecture.md).

| Note | What's in it |
|---|---|
| [step2_api_checks.md](step2_api_checks.md) | Speed, price and reliability of eleven models before any code was written, and why I dropped Gemini |
| [step3_corpus.md](step3_corpus.md) | Choosing the papers, comparing PDF parsers, and ten heading-detection bugs |
| [step4_index.md](step4_index.md) | Embedding chunks with and without the paper title |
| [step5_agents.md](step5_agents.md) | The first agent design |
| [step6_bakeoff.md](step6_bakeoff.md) | gpt-6-luna against Claude Haiku 5.5 on the same tasks, which produced the routing rules |
| [step7_graph_design.md](step7_graph_design.md) | The LangGraph design, failure handling, and options for storing conversations |
| [step8_api_ui.md](step8_api_ui.md) | The API and chat page, and how the Tavily key ended up in the logs |
| [step9_ttft.md](step9_ttft.md) | Making answers start sooner, including a benchmark that measured the wrong server |
| [step10_deploy.md](step10_deploy.md) | Deployment, and a review of the Firestore package that found a bug in how it deletes sessions |

## Raw output

| File | Contents |
|---|---|
| `bakeoff_samples.md`, `bakeoff_results.json`, `bakeoff_log.txt` | Every answer and score from the model comparison |
| `e2e_run.md`, `e2e_run_after_fixes.md`, `e2e_log.txt` | The first full runs, before and after fixes |
| `latency_runs.jsonl` | Timings behind `step9_ttft.md` |
| `extract_samples/` | Text from three papers, extracted by two PDF parsers |
| `recent_candidates.csv`, `proposed_2026*.csv` | How I found the 2026 papers |
| `download_log.txt` | Log of the original PDF download |

The Python files here are the one-off scripts that produced these results. The app doesn't use them.
