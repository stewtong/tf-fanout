<!-- register: public method note | reader: benchmark contributors | consumed: reproduction and interpretation -->
# How the comparison works

## The question is the unit of comparison

We used the Codebase QnA portion of [SWE Atlas v1.1](https://github.com/scaleapi/SWE-Atlas/tree/b3cdddf44414c0ccca50c6e89fe978bb4d844d26). A trial is one scheduled answer from one configuration. A pair is two graded answers to the same question. Reader calls and judge votes contribute to that trial. Counting them as separate observations would inflate the sample.

| Study | Questions | Configurations | Scheduled | Graded | Missing |
|---|---:|---:|---:|---:|---:|
| Pilot | 20 | 5 | 100 | 92 | 8 |
| Verification | 40 | 4 | 160 | 158 | 2 |
| Confirmation | 59 | 2 | 118 | 111 | 7 |

The pilot sampled eligible questions in a fixed hash order. The verification study took 40 unused questions. The confirmation used the remaining 59 in that ranked pool. They came from 11 repositories already represented in the earlier research. Ten repositories contributed a complete pair in the confirmation. This is a test of new questions in familiar repositories.

**Pilot.** We compared GPT-6.1 Sol, DeepSeek V4.1 Flash 1017, and Sol with readers from DeepSeek, Kimi K3.1 Pro or GLM 5.4. Delegation used one batch of up to four file assignments. Their pass counts out of graded trials were 1/19, 2/18, 1/19, 2/19 and 1/17, respectively. Interruptions and missing costs left the original savings question unresolved. The DeepSeek reader version and lead model changed in the next study.

**Verification.** GPT-6.3 Astra High selected files once. We reused its selection for three independent answer contexts. Astra worked alone, received findings from up to two parallel DeepSeek V4.1 Flash 1214 High readers, or received those same findings with a request to investigate one unresolved claim. Sol High also answered independently. We rotated the four positions equally. Two standalone Astra grades were interrupted, leaving 38 pairs for the exploratory reader comparison and 40 for the verification instruction.

**Confirmation.** We retained standard verification with and without the two readers. Astra alone went first 30 times, the reader workflow 29 times. Two questions could run at once. The two answers for a given question ran in sequence. A single attempt per configuration cannot estimate variation across reruns.

## How evidence reached the answer

The [broker](shared/broker.py) searches a read-only index built from pinned repository images. For the Astra comparisons it supplied the same initial selection and up to 42,000 characters of direct excerpts. It divided selected files between readers. Each reader had to provide an exact, nonempty quotation from every assigned source. A failed check withheld that finding while retaining the trial. The lead saw at most 6,500 characters of each serialized finding.

The lead could request one additional search and up to 46,000 more characters before answering. Its follow-up could differ between configurations. Sharing the first selection isolates one source of variation, but the comparison cannot separate the effect of the reader summaries from the searches they prompted.

## How answers were graded

GPT-6.1 Sol High judged criteria in separate sessions through the Codex CLI. The judge did not receive configuration labels. Two agreeing votes decided each criterion, with a third vote on disagreement. Sol also answered in two studies, so a preference for its own answer style cannot be ruled out. A strict pass requires every mandatory criterion. Coverage is the mean of the fractions met within questions. All questions have equal weight regardless of rubric length.

Infrastructure interruptions, provider flags and incomplete judgments stay missing. Valid zeros stay zero. In the pilot, one answer extraction failure had a valid zero but no criterion breakdown. The coverage denominator for that comparison is 18. We have no corresponding breakdown for the pilot comparison against DeepSeek alone.

The seven missing confirmation grades comprise four interrupted attempts and three unstarted attempts. Two provider flags stopped work and each stop also interrupted a concurrent grade. The one extra standalone grade was a failure. The matched table therefore uses 55 pairs even though standalone Astra received 56 grades.

## Reading the aggregate data

[results.json](results.json) groups the full configuration counts under `studies` and matched comparisons under `comparisons`. See [the configuration map](shared/paired.py) for the exact baseline and candidate order. In the arm totals, `held` counts recorded reader findings withheld from the lead. That count can overlap completed answers or omit incomplete work. The same readers supplied both delegated verification configurations. Never sum their holds to count distinct readers.

Each comparison has a three-by-three `counts` matrix. Rows represent the baseline and columns the candidate. Both axes use the order **fail, pass, missing**. Here is the confirmation matrix.

| Baseline / candidate | Fail | Pass | Missing |
|---|---:|---:|---:|
| Fail | 46 | 0 | 1 |
| Pass | 2 | 7 | 0 |
| Missing | 0 | 0 | 3 |

The upper left four cells give the matched comparison. The function in [paired.py](shared/paired.py) divides wins minus losses by all matched questions. It enumerates the exact bootstrap distribution of paired differences to obtain percentile limits. The one-sided sign test considers wins among disagreements only. With zero disagreements it returns no test. The missing-score bounds keep every observed grade fixed.

The confirmation required at least +5 points and a one-sided sign-test p-value at most 0.05. The observed p-value was 1.00. Repository overlap can make the question-level interval too narrow. The operating criteria also required no increase in estimated agent cost per pass and at most 1.5 times the median answer time. The accuracy result alone ruled out adoption.

Timing and coverage arrays are in baseline, candidate order. Timing covers source search through final answer and excludes judging. For each confirmation answer we included the full duration of the shared initial selection, even when the second configuration reused it. The delegated time also includes elapsed time for the parallel reader batch. We use the median and nearest-rank 95th percentile on matched questions. Some trials ran under shared load and the last part of the confirmation used a separate machine for source processing. These timings include transfer overhead. They do not isolate model speed.

## Reproduction limits and attribution

The portable analysis recomputes paired counts, intervals, the sign test and missing-score bounds. Coverage percentages and timing summaries are recorded aggregates. Reproducing those measures or the original grades requires the underlying records. A fresh inference run additionally needs access to the upstream task environments, an indexing pipeline, model clients and grader integration. This package does not include datasets, responses, source snapshots, grader prompts, rubrics or provider adapters.

The [example](example.py) uses two invented files. The broker hands out one file per reader, checks the quoted text against each assignment, and passes accepted findings to the lead. The example deliberately scripts one reply with a number and another with a number and unit. The [tests](shared/test_broker.py) also exercise missing quotations, mismatched selections and evidence limits.

The benchmark is described by Raghavendra et al. in [SWE Atlas](https://arxiv.org/abs/2605.08366). See the upstream [README](https://github.com/scaleapi/SWE-Atlas/blob/b3cdddf44414c0ccca50c6e89fe978bb4d844d26/README.md), [license](https://github.com/scaleapi/SWE-Atlas/blob/b3cdddf44414c0ccca50c6e89fe978bb4d844d26/LICENSE) and [notice](https://github.com/scaleapi/SWE-Atlas/blob/b3cdddf44414c0ccca50c6e89fe978bb4d844d26/NOTICE) for the task distribution and rubric attribution. The results here reflect our own setup and sample.
