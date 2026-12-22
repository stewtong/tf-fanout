<!-- register: public benchmark | reader: developers choosing a repository question workflow | consumed: offline reproduction -->
# Do two extra readers help a coding agent answer repository questions?

**On 55 fresh questions from familiar repositories, Astra passed nine alone and seven with two DeepSeek readers.** With readers, Astra covered 4.56 percentage points more of the required facts. Median time to answer rose from 88.8 to 117.9 seconds, including search and transfer time. For this workload, we would keep Astra on its own.

A repository question can cross several files. One file sets a default, another overrides it, and a third decides whether the override takes effect. Two readers can look in different places at the same time. The lead model still has to connect their findings and decide which exceptions belong in its answer. We wanted to know whether sharing the reading paid for that extra work.

We chose [SWE Atlas v1.1 Codebase QnA](https://github.com/scaleapi/SWE-Atlas/tree/b3cdddf44414c0ccca50c6e89fe978bb4d844d26) because each rubric lets us measure both the share of required facts an answer covers and whether it covers **all** of them. We counted only complete answers as passes. We ran the study with a separate research harness and included its source broker here for inspection.

## Why we ran a confirmation

The first experiment asked whether a lower-cost reader could spare the lead model enough work to justify delegation. Sol alone and Sol with DeepSeek passed the same one of 19 matched questions. In the 18 questions with complete criterion breakdowns, readers improved average coverage by 13.2 percentage points. The gap between finding facts and finishing an answer led us to test the verification step.

We then gave Astra the same initial files and compared two ways of using the same reader findings. Asking it to focus on one unresolved claim lost three passes. A second comparison in that study looked more promising. With ordinary verification, readers added three net passes over Astra alone. We reserved fresh questions to check whether that result held up.

| Comparison | Matched questions | Baseline passes | Candidate passes | Candidate wins / losses / ties |
|---|---:|---:|---:|---:|
| Pilot, Sol vs. Sol with DeepSeek readers | 19 | 1 | 1 | 0 / 0 / 19 |
| Pilot, DeepSeek vs. Sol with DeepSeek readers | 18 | 2 | 1 | 1 / 2 / 15 |
| Verification, standard vs. targeted with readers | 40 | 13 | 10 | 0 / 3 / 37 |
| Exploratory, Astra vs. Astra with readers | 38 | 9 | 12 | 5 / 2 / 31 |
| Confirmation, Astra vs. Astra with readers | 55 | 9 | 7 | 0 / 2 / 53 |

The pilot rows share questions. The verification and exploratory rows also share questions. Each row uses the questions graded on both sides of that comparison. We kept the studies separate.

## Where the extra coverage went

| Fresh matched questions | Astra alone | Astra with two readers |
|---|---:|---:|
| Strict pass rate | 16.36% | 12.73% |
| Average share of mandatory criteria met | 67.09% | 71.65% |
| Median time to final answer | 88.8 s | 117.9 s |
| 95th percentile | 180.3 s | 195.5 s |

The two configurations passed the same seven questions and failed the same 46. Only Astra alone passed the remaining two. The difference in pass rate with readers was **−3.64 percentage points** with a 95% paired bootstrap interval of −9.09 to 0.00. The interval ends at zero because resampling these questions can never produce a win for readers. With only two disagreements, we cannot rule out gains on other samples or conclude that readers generally hurt accuracy.

The coverage result has a practical interpretation. Suppose an answer needs eight facts. Moving from five to seven earns two more checks, yet the answer still fails. Dropping from eight to seven loses a pass. For a developer who needs a complete explanation, those changes have different consequences.

We set a minimum improvement of five percentage points before the confirmation. Four questions lacked a complete pair, leaving seven missing grades. Even the most favorable combination would produce a gain of only 3.39 points over all 59 questions. The missing grades cannot change that decision.

## Recompute the comparison locally

Use Python 3.11 or newer. From this directory run the following commands. They use only the standard library and need no model access.

```sh
python3 -B analyze.py
python3 -B example.py
python3 -B -m unittest discover -s shared
```

[analyze.py](analyze.py) reads [aggregate counts](results.json). Check the confirmation line for 55 pairs, 9 baseline passes, 7 candidate passes and a change of −3.64 points. The [example](example.py) walks an invented two-file repository through the same [source broker](shared/broker.py) used in the Astra experiments. Its replies are scripted to show how one missing unit changes a grade. They contribute no measurements.

[Methods and data definitions](METHODS.md) explain the models, prompts, missing scores, timing and what the aggregate release can reproduce. These are independent experiments on a subset of Codebase QnA. They do not establish an official SWE Atlas ranking.
