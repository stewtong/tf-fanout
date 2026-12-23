<!-- register: replication guide | reader: research practitioners | consumed: offline analysis -->
# Comparing five ways to answer questions about long documents

If you build a system that answers questions across many records or documents, can two lower-cost readers help a lead model answer more accurately? We compared GPT-6.3 Astra alone with Astra reading the same material plus reports from two DeepSeek V4.1 Flash 1214 workers. The workers read different halves in parallel. We also tested Flash alone, two workers proposing partial answers and a second pass by Astra.

[Read the study](publication.md) for the results on 477 questions, or [open the online article](https://stewtong.github.io/tf-fanout/long-context/). The study used a separate research harness outside the tf-fanout CLI. The files here let you reproduce the analysis from scored answers without running any models.

[Try your own token prices](https://stewtong.github.io/tf-fanout/long-context/tradeoffs.html) or download the [illustrated brief](tradeoffs.pdf). The [offline calculator](tradeoffs.html) also estimates how often Astra could review an answer at the same expected cost as using two readers. The reported uncertainty interval for this comparison applies only at the original prices.

![Astra or Flash can answer alone. Two parallel Flash workers can instead send evidence or partial answers from separate halves to Astra, which also sees the full study input. In review, a fresh Astra session checks the first answer when available.](workflows.svg)

## Run the analysis

Run the command below from `benchmarks/long-context` in a repository checkout or from the extracted [study ZIP](https://stewtong.github.io/tf-fanout/long-context/long-context-tradeoffs.zip). Use Python 3.10 or later. It uses the standard library and the packaged CSV files. No network, credentials, model access or additional packages are needed.

```sh
python3 -I -B analyze.py
```

The program validates the paired observations, recalculates the statistics and checks the reported values in [tradeoffs.csv](tradeoffs.csv). It prints JSON on success and exits with an error on a mismatch. Compare the output with [estimates.json](estimates.json). Floating-point results can differ in the last digits across Python versions. [SHA256SUMS](SHA256SUMS) lists the digests of the other files in the package.

| Input | Unit of observation | Coverage |
|---|---|---|
| [pilot.csv](pilot.csv) | One discovery question with scores for A through D | 48 questions on the same 16 OOLONG contexts |
| [questions.csv](questions.csv) | One question in one workflow | 477 questions × 5 workflows, 2,385 rows |
| [tradeoffs.csv](tradeoffs.csv) | One workflow in one analysis population | 15 published rows, including the overlapping 339-question subset |

## How to read the rows

Each coded item in questions.csv has five paired observations. Join on `item`. Use `context` to group related observations for resampling. Pilot items have separate identifiers and share OOLONG context labels with the confirmation set. Codes are local to this release.

| Arm | Input and output | What the row includes |
|---|---|---|
| A | Astra alone | One Astra pass |
| B | Flash alone | One Flash pass |
| C | Two evidence readers then Astra | Two parallel Flash calls plus one Astra call |
| D | Two reasoning workers then Astra | Two parallel Flash calls plus one Astra call |
| E | Fresh Astra review of A | Only the second pass on the same question |

We ran GPT-6.3 Astra and DeepSeek V4.1 Flash 1214 through Codex CLI 0.172.0. A and B saw the full study input. C and D also provided their leads with the full study input. The two workers received disjoint portions with shared task instructions and up to 300 words requested per report. For a standalone review workflow, use E's answer and add A and E time and cost within each question. The recorded study incurred A once. Review proceeded even if A timed out. The two passes ran in separate phases under potentially different load.

| Fields | Meaning |
|---|---|
| `benchmark`, `family` | O means OOLONG-Synth. L means adapted LongBench v2. Family codes group the 16 OOLONG contexts into eight source datasets. |
| `pilot_wording`, `numeric`, `label_request` | OOLONG indicators for verbatim overlap with pilot question text, a numeric answer type, or the explicit label format. The wording field is blank on LongBench. The last two flags are zero there. |
| `shortened`, `over_cli` | Source text exceeded the 1,000,000-character study cap or the 1,048,576-character prompt limit in Codex CLI 0.172.0, respectively. Both flags are zero on OOLONG. |
| `sequence`, `arm` | Randomized order of A through D on the question, and the workflow recorded in this row. E ran separately. |
| `score`, `seconds` | Frozen credit from 0 to 1 and elapsed seconds from the start of the attempt through completion or timeout, rounded to microseconds. Parallel worker times overlap. |
| `timeout`, `no_choice` | Deadline failure or LongBench final without an extractable option. Both score zero. |
| `astra_*`, `flash_*` | Calls, uncached input, cached input, output including reasoning, and cache-write tokens for the indicated model. Calls include timeouts. Two workers' usage is summed. Write tokens are already part of input and incur only the extra write rate. |

Blank token fields indicate unavailable usage. A model with no calls contributes zero tokens. A timeout can leave known worker usage alongside missing lead usage. The aggregate file retains known subtotals and leaves incomplete per-question and per-credit prices blank. All monetary estimates use the rates documented in the [article](publication.md).

## Statistical scope

The only confirmatory comparison was C minus A on OOLONG. The script takes 20,000 paired draws of whole contexts, with replacement, in sorted context-code order. It initializes Python Random once with 631218 and processes OOLONG, LongBench and uncut LongBench in that order. Each draw retains all associated questions and arms. The empirical 95% interval uses sorted observations 500 and 19,500, counting from one. The p95 time uses the nearest rank. The 339-item sensitivity analysis excludes all OOLONG questions with a timeout in any workflow.

For the equal-spending estimate, the review fraction is the additional cost of C over A divided by the incremental cost of all E passes. The expected score is the mean of A plus that fraction times the mean change from A to E. The script repeats the calculation for D, recomputes the fractions in every draw, bounds them to [0, 1] and reports infeasible draws. It withholds matched estimates for populations with incomplete usage. The analysis estimates a match for full LongBench and its uncut subset. The exploratory complete-case OOLONG subset cannot recover the missing costs for the registered population.

The calculations reproduce the published outcome statistics from scored records. Context and family codes preserve clustering. Someone with the same tokenized benchmark could match some coded items to their sources using token counts. The export excludes source identifiers, prompts, underlying documents, individual responses, answer keys, private histories, host details and timestamps. It cannot independently regrade the model output or reconstruct worker reports. Aggregate observations about report content, queue telemetry and input delivery come from separate checks of the original records.
