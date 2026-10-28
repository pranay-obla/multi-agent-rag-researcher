# RAGAS evaluation (judge: anthropic)

Means over the answerable questions; unanswerable questions are checked for declining instead.

| mode | faithfulness | answer relevancy | context precision | context recall | factual recall | declines unanswerable | plan as expected | reference chunks retrieved |
|---|---|---|---|---|---|---|---|---|
| routed | 0.93 | 0.81 | 0.88 | 0.93 | 0.70 | 3/3 | 27/28 | 24/34 |
| routed-fastoff | 0.92 | 0.79 | 0.81 | 0.98 | 0.71 | 3/3 | 26/28 | 27/34 |
| openai | 0.95 | 0.79 | 0.90 | 0.89 | 0.66 | 3/3 | 23/28 | 25/34 |
| anthropic | 0.92 | 0.83 | 0.89 | 0.92 | 0.74 | 3/3 | 27/28 | 23/34 |

## By question kind

| mode | kind | faithfulness | answer relevancy | context precision | context recall | factual recall | words | citations per answer |
|---|---|---|---|---|---|---|---|---|
| routed | research | 0.92 | 0.81 | 0.85 | 0.93 | 0.71 | 310 | 4.5 (100% verified) |
| routed | summary | 0.98 | 0.66 | 1.00 | 1.00 | 0.78 | 329 | 4.0 (100% verified) |
| routed | data | 0.96 | 0.93 | 1.00 | 0.96 | 0.78 | 52 | 0.0 |
| routed | multi | 0.91 | 0.81 | 0.91 | 0.80 | 0.47 | 206 | 3.0 (100% verified) |
| routed-fastoff | research | 0.94 | 0.80 | 0.80 | 1.00 | 0.73 | 302 | 4.7 (100% verified) |
| routed-fastoff | summary | 0.98 | 0.61 | 0.92 | 1.00 | 0.62 | 324 | 4.0 (100% verified) |
| routed-fastoff | data | 0.73 | 0.94 | 1.00 | 1.00 | 0.78 | 60 | 0.0 |
| routed-fastoff | multi | 0.93 | 0.72 | 0.61 | 0.81 | 0.52 | 200 | 2.5 (100% verified) |
| openai | research | 0.98 | 0.80 | 0.88 | 0.91 | 0.67 | 177 | 3.2 (100% verified) |
| openai | summary | 0.98 | 0.61 | 1.00 | 1.00 | 0.74 | 328 | 5.0 (100% verified) |
| openai | data | 0.70 | 0.85 | 1.00 | 0.79 | 0.67 | 48 | 0.0 |
| openai | multi | 1.00 | 0.79 | 0.82 | 0.75 | 0.47 | 54 | 1.0 (100% verified) |
| anthropic | research | 0.95 | 0.84 | 0.88 | 0.93 | 0.73 | 313 | 5.3 (100% verified) |
| anthropic | summary | 0.95 | 0.64 | 1.00 | 1.00 | 0.90 | 394 | 9.0 (100% verified) |
| anthropic | data | 0.73 | 0.90 | 1.00 | 0.96 | 0.83 | 65 | 0.0 |
| anthropic | multi | 0.98 | 0.79 | 0.73 | 0.71 | 0.56 | 235 | 2.0 (100% verified) |

## Latency and cost

| mode | TTFT median (max) | total median (max) | cost per question | LLM calls (openai / anthropic) | fallbacks | questions with errors |
|---|---|---|---|---|---|---|
| routed | 4.32 s (16.26) | 7.71 s (18.37) | $0.00168 | 77 (5 / 72) | 0 | 0 |
| routed-fastoff | 6.07 s (15.71) | 9.00 s (19.83) | $0.00217 | 102 (14 / 88) | 0 | 0 |
| openai | 4.19 s (15.57) | 6.75 s (18.72) | $0.00095 | 76 (76 / 0) | 0 | 0 |
| anthropic | 4.55 s (14.97) | 7.65 s (16.68) | $0.00198 | 81 (0 / 81) | 0 | 0 |

## Median time per stage (s)

| mode | data agent | llm | merge | planning | research agent | retrieval | sql | summary agent | web |
|---|---|---|---|---|---|---|---|---|---|
| routed | 1.95 | 7.25 | 3.29 | 1.41 | 6.00 | 0.35 | 0.00 | 9.60 | n/a |
| routed-fastoff | 2.12 | 8.64 | 4.20 | 1.55 | 7.20 | 0.62 | 0.00 | 9.28 | n/a |
| openai | 3.46 | 6.25 | 3.62 | 1.56 | 4.00 | 0.22 | 0.00 | 7.39 | n/a |
| anthropic | 2.59 | 7.37 | 3.62 | 1.40 | 5.57 | 0.30 | 0.00 | 9.63 | 3.29 |

## Per question (routed)

LLM is the summed time of the question's model calls; retrieval, web and SQL are tool time.

| id | kind | plan | TTFT (s) | total (s) | LLM (s) | retrieval (s) | web (s) | SQL (s) | cost |
|---|---|---|---|---|---|---|---|---|---|
| R01 | research | research | 4.02 | 7.34 | 6.83 | 0.49 | 0.00 | 0.00 | $0.00135 |
| R02 | research | research | 4.93 | 7.80 | 6.79 | 0.99 | 0.00 | 0.00 | $0.00114 |
| R03 | research | research | 4.20 | 7.01 | 6.78 | 0.21 | 0.00 | 0.00 | $0.00119 |
| R04 | research | research | 4.14 | 6.76 | 6.51 | 0.23 | 0.00 | 0.00 | $0.00113 |
| R05 | research | research | 4.77 | 7.22 | 6.65 | 0.54 | 0.00 | 0.00 | $0.00129 |
| R06 | research | research | 3.42 | 6.15 | 5.84 | 0.29 | 0.00 | 0.00 | $0.00112 |
| R07 | research | research | 4.30 | 7.82 | 7.53 | 0.48 | 0.00 | 0.00 | $0.00199 |
| R08 | research | research | 4.30 | 7.63 | 7.40 | 0.21 | 0.00 | 0.00 | $0.00129 |
| R09 | research | research | 3.04 | 4.41 | 4.17 | 0.22 | 0.00 | 0.00 | $0.00094 |
| R10 | research | research | 4.34 | 7.54 | 7.10 | 0.41 | 0.00 | 0.00 | $0.00192 |
| R11 | research | research | 5.36 | 9.20 | 8.34 | 0.84 | 0.00 | 0.00 | $0.00154 |
| R12 | research | research | 4.03 | 5.88 | 5.65 | 0.21 | 0.00 | 0.00 | $0.00102 |
| R13 | research | research | 6.14 | 9.36 | 8.53 | 1.07 | 0.00 | 0.00 | $0.00270 |
| R14 | research | research | 4.17 | 7.22 | 7.02 | 0.19 | 0.00 | 0.00 | $0.00121 |
| R15 | research | research | 7.67 | 10.90 | 10.38 | 0.73 | 0.00 | 0.00 | $0.00296 |
| R16 | research | research | 3.42 | 6.45 | 6.15 | 0.29 | 0.00 | 0.00 | $0.00118 |
| R17 | research | summary | 6.44 | 11.60 | 11.52 | 0.04 | 0.00 | 0.00 | $0.00430 |
| R18 | research | research | 8.40 | 12.96 | 12.71 | 0.44 | 0.00 | 0.00 | $0.00214 |
| S01 | summary | summary | 4.03 | 8.16 | 8.12 | 0.02 | 0.00 | 0.00 | $0.00141 |
| S02 | summary | summary | 5.90 | 10.69 | 10.65 | 0.02 | 0.00 | 0.00 | $0.00187 |
| D01 | data | data | 2.33 | 2.51 | 2.48 | 0.00 | 0.00 | 0.00 | $0.00050 |
| D02 | data | data | 2.52 | 2.95 | 2.93 | 0.00 | 0.00 | 0.00 | $0.00057 |
| D03 | data | data | 2.70 | 3.29 | 3.25 | 0.00 | 0.00 | 0.00 | $0.00063 |
| M01 | multi | data+research | 9.15 | 10.60 | 10.20 | 0.35 | 0.00 | 0.00 | $0.00203 |
| M02 | multi | data+research | 16.26 | 18.37 | 18.08 | 0.22 | 0.00 | 0.01 | $0.00312 |
| U01 | unanswerable | research | 9.17 | 11.10 | 10.61 | 0.66 | 0.00 | 0.00 | $0.00211 |
| U02 | unanswerable | research | 5.90 | 8.45 | 7.96 | 0.65 | 0.00 | 0.00 | $0.00201 |
| U03 | unanswerable | research | 6.16 | 8.29 | 7.76 | 0.71 | 0.00 | 0.00 | $0.00232 |
