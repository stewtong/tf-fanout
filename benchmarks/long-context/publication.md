<!-- register: research note | reader: teams evaluating model delegation | consumed: benchmark results and methods -->
# Does giving an AI model two readers improve its answers?

When a question depends on thousands of records or facts scattered across several documents, a single model can read everything and answer. Another approach is to split the reading between two lower-cost workers and ask a lead model to weigh the evidence. This is one way to **fan out** the work.

For a team building a question-answering system, the trade-off depends on what the lead still has to do. Parallel readers might catch something it would miss. But if the lead reads the full source anyway, the team pays for two extra calls and waits for both reports.

We compared GPT-6.3 Astra alone with Astra assisted by two DeepSeek V4.1 Flash 1214 readers on 477 questions. **Adding readers showed no clear gain in answer quality.** Median completion time rose on both benchmarks. On the multi-document questions, the estimated token cost per correct answer rose from $1.21 to $1.32. Missing usage records prevented a full cost comparison on the other benchmark.

## Who reads the source and who answers?

Each reader received the question and half the material. They worked at the same time. Astra then received both reports and the full input for that question. For 17 questions, all workflows used the same shortened source.

![Astra or Flash can answer alone. Two parallel Flash workers can instead send evidence or partial answers from separate halves to Astra, which also sees the full study input. In review, a fresh Astra session checks the first answer when available.](workflows.svg)

The five workflows let us ask different questions. Could Flash handle the whole task on its own? Would it help more to have the workers propose partial answers instead of extracting evidence? What would a second pass by Astra accomplish? For that last comparison, a fresh Astra session received the full study input and the first answer when available.

We used a separate research harness outside the tf-fanout CLI. Both models ran at high reasoning effort without tools. We measured answer quality, elapsed time and token use. We did not measure general intelligence or sustained throughput for any one workflow.

## What we asked the models to do

**OOLONG-Synth** asks a model to work through long collections of records. A question might require classifying each record and counting how many belong to a category. We scored 352 questions on 16 collections from eight dataset families. A close numeric answer can earn partial credit, so the mean score and the number of perfect answers can move in different directions.

**LongBench v2** asks the model to combine information across documents and choose an answer. We used all 125 multi-document questions. Each correct choice earned one credit. We shortened 17 inputs identically across workflows to fit a study limit. That makes this an adapted evaluation.

**Only the comparison of two readers against Astra alone on OOLONG was confirmatory.** A 48-question pilot suggested a gain of 5.63 points. Before testing the remaining questions, we set a three-point minimum gain and additional requirements for uncertainty, full credit and cost. All other comparisons are descriptive.

## How answer quality changed

With two readers, Astra’s mean OOLONG score went from 85.48 to 83.91. The difference was −1.57 points, with a paired 95% interval of −4.16 to +1.14. That interval excludes the three-point gain under this protocol. On adapted LongBench, accuracy went from 63.2% to 60.8%, a difference of −2.40 percentage points with an interval of −8.00 to +3.20. Both intervals include zero. Neither establishes equivalence.

The tables compare each workflow with Astra alone. Times show the median and 95th percentile (p95) in seconds. Review totals add the two passes for each question. Costs use fixed token prices. A missing cost means at least one usage record was unavailable.

### OOLONG-Synth | 352 questions from 16 contexts across eight dataset families

| Workflow | Mean score | Difference [95% interval] | Full credit | Median / p95 seconds | Cost per full credit |
|---|---:|---:|---:|---:|---:|
| Astra alone | 85.48 | Reference | 280 | 45.6 / 360.6 | Unknown |
| Flash alone | 75.13 | −10.36 [−13.32, −7.46] | 244 | 63.1 / 264.5 | $0.098 |
| Astra + readers | 83.91 | −1.57 [−4.16, +1.14] | 278 | 79.4 / 466.2 | Unknown |
| Astra + reasoning workers | 84.96 | −0.52 [−2.45, +1.59] | 284 | 110.8 / 466.0 | Unknown |
| Astra + review | 85.39 | −0.09 [−1.88, +1.67] | 280 | 83.2 / 699.2 | Unknown |

Readers gained 11 full-credit answers, lost 13 and tied on 328. Omitting one context at a time left the mean difference between −2.33 and −1.00 points. Reasoning workers produced four more perfect answers than Astra alone while the mean fell by 0.52 points. The [OOLONG scorer](https://github.com/abertsch72/oolong/blob/0bb7eabe839218fee7fe8d007f41cfc2fd3ae24c/src/eval/eval_helpers.py#L47-L98) gives numeric answers partial credit equal to 0.75 raised to the absolute error. We multiplied average credit by 100. A workflow can gain exact answers and lose more credit on its remaining errors. The direct reasoning-worker versus reader difference was +1.05 points [−1.20, +2.86] on OOLONG and 0.00 [−5.60, +5.60] on LongBench.

### Adapted LongBench v2 | 125 multi-document questions

| Workflow | Accuracy | Difference [95% interval] | Correct | Median / p95 seconds | Cost per question | Cost per correct |
|---|---:|---:|---:|---:|---:|---:|
| Astra alone | 63.2% | Reference | 79 | 7.0 / 12.2 | $0.764 | $1.21 |
| Flash alone | 56.8% | −6.40 [−13.60, +0.80] | 71 | 3.4 / 9.9 | $0.029 | $0.052 |
| Astra + readers | 60.8% | −2.40 [−8.00, +3.20] | 76 | 11.9 / 18.4 | $0.801 | $1.32 |
| Astra + reasoning workers | 60.8% | −2.40 [−8.80, +4.00] | 76 | 12.6 / 20.9 | $0.798 | $1.31 |
| Astra + review | 64.0% | +0.80 [−1.60, +4.00] | 80 | 14.4 / 22.8 | $1.530 | $2.39 |

Flash alone returned eight fewer correct answers than Astra and had a shorter median time here. Its median was longer on OOLONG. Review corrected two LongBench errors and changed one correct answer to an error. Readers gained five correct answers and lost eight. Their estimated cost per correct answer was 1.09 times Astra's, with a paired 95% interval of [0.995, 1.198].

## How long did an answer take?

The two readers worked in parallel, but Astra waited for both reports. Median time rose from 45.6 to 79.4 seconds on OOLONG and from 7.0 to 11.9 seconds on LongBench. Flash alone took 63.1 seconds on OOLONG and 3.4 seconds on LongBench. Other workloads shared the Flash deployment, so these measurements cannot isolate the time attributable to delegation.

We recorded 2,385 outcomes from 4,293 sessions. The four initial workflows ran in randomized sequences within questions. Reviews ran separately, including five with an empty draft following a timeout. Each of the first four workflows had a 600-second deadline, including any parallel work. The review pass had its own 600 seconds. Timeouts scored zero.

| Benchmark | First Astra pass, median / p95 seconds | Review pass alone, median / p95 seconds | Sum per question, median / p95 seconds |
|---|---:|---:|---:|
| OOLONG-Synth | 45.6 / 360.6 | 42.1 / 377.6 | 83.2 / 699.2 |
| Adapted LongBench v2 | 7.0 / 12.2 | 7.5 / 11.5 | 14.4 / 22.8 |

We timed the two passes in separate phases. The last column estimates total work time by adding the two durations for each question before computing percentiles. It excludes the gap between phases. A two-pass total can therefore exceed 600 seconds. Review costs include both passes.

The study allowed two concurrent questions on OOLONG and four on LongBench and review. We recorded the concurrency change during OOLONG, before either of the four-question phases began. Other workloads used the dedicated eight-B200 Flash deployment. OOLONG telemetry reached 110 simultaneous Flash requests while this study could issue at most four. We saw queues in 947 of 17,208 OOLONG samples, six of 261 LongBench samples and 102 of 1,790 review-phase samples. The longest telemetry gap was 325 seconds on OOLONG. No subscription-limit hold was recorded. The three phases completed 58.7, 1,381.5 and 191.8 trials per hour respectively, including timeouts. Their workloads and concurrency differed. These rates and timings cannot isolate a speed effect or measure sustained throughput for any one workflow.

## How token prices affected cost

[Try your own prices in the calculator](https://stewtong.github.io/tf-fanout/long-context/tradeoffs.html) to see how the same answers compare at different rates. The [offline copy](tradeoffs.html) works after extraction. Cost per full credit divides the workflow’s total estimated token cost by its number of fully correct answers.

Astra ran through a ChatGPT subscription. Dollar amounts are API-equivalent estimates at fixed study assumptions per million uncached input, cached input and output tokens. We used $8, $0.40 and $40 for Astra plus $2 per million reported cache writes, and $0.30, $0.006 and $1.20 for Flash. Output includes reasoning. Actual subscription fees, GPU costs and marginal savings depend on the deployment.

LongBench had complete usage records. Adding readers reduced Astra output from 6,210 to 5,099 tokens across 125 questions. Astra's uncached input rose by 102,816 tokens. At the study rates, the Astra portion rose from $95.53 to $96.30. The readers added $3.88, bringing the total to $100.19. We rounded each amount independently.

On OOLONG, 31 Astra sessions across 13 questions expired without terminal usage. We cannot estimate a complete cost comparison for all 352 questions. As a separate exploratory check, we compared the **same 339 questions where all five workflows finished**.

| Workflow | Mean score | Full credit | Median seconds | Astra cost | Flash cost | Total per full credit |
|---|---:|---:|---:|---:|---:|---:|
| Astra alone | 86.62 | 275 | 43.3 | $314.37 | $0 | $1.14 |
| Flash alone | 76.15 | 242 | 61.8 | $0 | $22.27 | $0.092 |
| Astra + readers | 86.24 | 275 | 76.0 | $310.96 | $18.40 | $1.20 |
| Astra + reasoning workers | 87.63 | 282 | 102.7 | $308.38 | $26.35 | $1.19 |
| Astra + review | 87.17 | 277 | 81.6 | $623.58 | $0 | $2.25 |

On this subset, readers reduced Astra output tokens by 12.7%, from 1,286,023 to 1,122,142. They saved $3.41 in Astra usage and added $18.40 in Flash usage. Total equivalent cost rose 4.8%. Excluding timeouts also changes the quality comparison. Reasoning workers scored 1.01 points above Astra on these questions and 0.52 below on the full sample. Excluding questions on which any workflow timed out can change the ranking. The full sample remains the registered comparison.

### What the same spending would buy on LongBench

Reviewing every answer cost $191.19 in API equivalents. The two-reader workflow cost $100.19, $4.66 above Astra alone. At that budget, a policy that randomly reviews each answer with probability 4.87% would fund 6.09 reviews in expectation across 125 questions. Its estimated accuracy was **63.24%**, compared with **60.80%** for readers. The reader difference was −2.44 percentage points [−8.04, +3.13]. The exploratory reasoning-worker comparison at its own budget gave −2.44 points [−8.76, +3.89].

This is an expected-value calculation using the recorded first and second passes. We estimated the review probability by dividing the extra reader cost by the cost of all second passes. We recomputed the probability in each paired bootstrap draw. All draws allowed a feasible match. We did not run an additional randomized review arm. Incomplete OOLONG usage prevents a combined equal-spending estimate.

## Where answers changed and what the traces can tell us

We selected these diagnostics after examining the results. They describe observed disagreements and cannot identify how a lead used the reports.

Numeric tasks involved finding, classifying and aggregating records. They accounted for 47 of 58 OOLONG score changes with readers. The mean difference was −4.72 points on 96 numeric questions and −0.39 on the other 256. All five Astra-alone timeouts also occurred with readers. Four additional reader-assisted timeouts accounted for 3.25 of the 5.53 net credits lost.

In the separate reasoning condition, 26 of 29 direct label-count questions yielded two explicit, machine-readable counts. The two counts summed to the key once. The lead reached the key on four items with an incorrect sum. These observations cannot distinguish classification errors, arithmetic mistakes and independent recomputation.

An exploratory substitution calculation used Flash on 77 questions explicitly requesting a label and Astra elsewhere. Flash answered 72 of those correctly and Astra 73. Reusing the recorded answers would reduce Astra calls by 21.9% and lower the overall mean by 0.28 points. We chose the rule after seeing outcomes. This estimate cannot establish performance on fresh questions.

## Limits of the comparison

### Which questions were new?

The [OOLONG-Synth](https://huggingface.co/datasets/oolongbench/oolong-synth/tree/81d2f8d9349f6ff329d695f9be494051e9f05cb9) pilot used three questions from each of 16 nominal 128K contexts. Its primary comparison was reasoning workers versus readers. The exploratory reader advantage over Astra alone was 5.63 points. We then privately preregistered that comparison on the remaining 22 questions per context. The holdout was defined by question and context together. Twenty-five confirmation questions repeated pilot wording on different evidence. No question and context pair repeated. All 16 source contexts appeared in the pilot.

Replication required a gain of at least three points, a positive lower confidence bound, no loss in full-credit rate and lower cost per full credit. The OOLONG interval excludes a gain of that size. The LongBench interval still allows one. We drew 20,000 paired bootstrap samples with seed 631218, resampling whole contexts and retaining every workflow together. OOLONG has only 16 such clusters across eight dataset families. Related contexts can share patterns. The intervals describe uncertainty under this sampling scheme and cannot establish how the results would transfer to unrelated domains. The registered testing order left transfer and equal spending descriptive after replication failed.

### How we shortened the longest inputs

We used all 125 Multi-Document QA items from [LongBench v2](https://huggingface.co/datasets/THUDM/LongBench-v2/tree/2b48e494f2c7a2f0af81aae178e05c7e1dde0fe9). Codex CLI 0.172.0 limited the entire prompt to 1,048,576 characters. Before scoring we set a lower cap of 1,000,000 characters for source text to leave room for instructions and reports. Seventeen source texts exceeded the study cap, of which 14 exceeded the CLI limit. We retained the first and last 500,000 characters of all 17 across every workflow. The three that exceeded only the study cap would have fit with the recorded reports. This adaptation limits comparisons with official benchmark results. On the 108 uncut items the reader difference was −2.78 points. The [answer extractor](https://github.com/THUDM/LongBench/blob/2e00731f8d0bff23dc4325161044d0ed8af94c1e/pred.py#L54-L68) found no choice in 24 responses. All rejected the choices or said the evidence was insufficient, so they scored zero.

## Reproducing the comparisons

The [replication guide](README.md) describes the [coded question-level outcomes](questions.csv), [pilot scores](pilot.csv) and [offline Python analysis](analyze.py). It distinguishes calculations readers can reproduce from scoring and trace checks that require the original private records.

In the [aggregate CSV](tradeoffs.csv), each row represents a standalone workflow. Review includes the initial Astra call. The 339-question subset overlaps the full sample. Summing rows would double count usage. Where `missing_usage` is positive, token fields and `known_usd` cover only observed usage, and complete per-question and per-credit costs are blank. Zero reported Astra writes means the calculation adds no write charge. The table reports final-stage timeouts separately from missing usage across all stages.
