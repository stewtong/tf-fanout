<!-- register: benchmark note | reader: developers | consumed: GitHub with CSV -->
# What changes when workers read the logs?

I asked each coordinator to find the current retention policy for six accounts. In the **solo** run, it read all six synthetic logs. In the **fan-out** run, DeepSeek workers read one log each and the coordinator saw only the answers and quotes that passed the CLI checks.

On long logs, all three coordinators used fewer input tokens with workers. Total tokens can go up even when cost falls. In the first experiment, Astra used 70% fewer frontier input tokens but 11% more tokens across both models. The workers processed most of the input at a lower rate. Waiting for them added about five seconds to the median batch.

## Results at High reasoning effort

Read each arrow as **solo → fan-out**. Each row covers six pairs of batches. Costs are totals over six batches per method, including worker availability checks. Time is the median per batch. Correct answers count the same six decisions repeated six times. Savings use unrounded costs. The uncached column reprices the same tokens as ordinary input, including cache writes.

### First experiment

I used a small adapter with [v0.3.0](https://github.com/stewtong/tf-fanout/tree/v0.3.0) to select the coordinator and request High. [Download the 72 measurements](results/high.csv).

| Logs | Coordinator | Estimated USD | Saved | Saved if uncached | Seconds | Correct / 36 |
|---|---|---:|---:|---:|---:|---:|
| Long | GPT-6.3 Astra | 2.6029 → 0.3440 | 87% | 66% | 6.70 → 11.91 | 36 → 36 |
| Long | GPT-6.2 Sol | 0.6511 → 0.1233 | 81% | 52% | 5.74 → 11.69 | 36 → 36 |
| Long | Claude Fable 5.2 | 6.0749 → 0.4362 | 93% | 87% | 4.33 → 10.54 | 36 → 36 |
| Short | GPT-6.3 Astra | 0.9528 → 0.4899 | 49% | 15% | 5.23 → 10.22 | 36 → 36 |
| Short | GPT-6.2 Sol | 0.1885 → 0.1022 | 46% | 6% | 5.93 → 11.44 | 36 → 35 |
| Short | Claude Fable 5.2 | 0.8511 → 0.4220 | 50% | 35% | 3.02 → 9.54 | 36 → 36 |

One of 216 worker answers failed validation. In Sol's third short pair of the initial series, worker `r4` quoted the right line but added an `uncertainty` field. The [answer format](../tf_fanout/jobs.py) allows only `answer` and `evidence`. The CLI withheld that answer and the case scored zero.

### Retest with the included runner

I ran the same schedule again using [matched.py](matched.py). [Download the 72 retest measurements](results/high-retest.csv).

| Logs | Coordinator | Estimated USD | Saved | Saved if uncached | Seconds | Correct / 36 |
|---|---|---:|---:|---:|---:|---:|
| Long | GPT-6.3 Astra | 2.2474 → 0.3570 | 84% | 66% | 7.18 → 11.31 | 36 → 36 |
| Long | GPT-6.2 Sol | 0.5410 → 0.0864 | 84% | 52% | 6.01 → 12.54 | 36 → 36 |
| Long | Claude Fable 5.2 | 6.0868 → 0.4517 | 93% | 87% | 4.18 → 11.22 | 36 → 30 |
| Short | GPT-6.3 Astra | 0.4082 → 0.2518 | 38% | 16% | 5.73 → 9.89 | 36 → 36 |
| Short | GPT-6.2 Sol | 0.0949 → 0.0540 | 43% | 7% | 5.42 → 10.26 | 36 → 36 |
| Short | Claude Fable 5.2 | 0.8487 → 0.4308 | 49% | 32% | 2.85 → 9.62 | 36 → 24 |

All 216 worker answers passed validation. Fable wrapped three final replies in Markdown code fences. The runner expected raw JSON and scored each of those batches 0/6. This happened on short logs in initial pair 3 and repeat pair 2, and on long logs in initial pair 1, all with workers. That single formatting error on the long logs accounts for the drop from 36 to 30.

## What the test measures

Each log contains one current policy for the requested account, a conflicting archived policy and either 60 or 600 unrelated rows. The runner requires the exact current line and a JSON boolean indicating whether retention is 60 days. Each held answer scores zero. An unreadable coordinator response costs the entire batch. The runner never repairs answers.

The runner splits the work and limits concurrency to four. Each fan-out batch starts with one readiness check and sends six jobs to `deepseek-ai/DeepSeek-V4.1-Flash-1017` on Nebius Token Factory. The coordinator gets the same final question and JSON instructions in both methods. Codex runs in a fresh read-only session. The runner rejects tool activity. Claude Code runs one turn with tools and MCP servers disabled.

Each experiment has two series of three pairs per size and model. Solo goes first in pairs one and three. Fan-out goes first in pair two. The second series reverses the model order for each size. Coordinators run one at a time. Timing starts after the runner writes the logs and ends when it parses the reply. It includes process startup, worker requests and quote checks. It excludes installation, scoring and human review.

I ran both experiments on December 19, 2026, on macOS 27.2.1 (arm64) with Python 3.14.5, Codex CLI 0.178.0 and Claude Code 2.1.319. High is the effort setting requested in each CLI. The clients have different prompts, tokenizers and cache behavior. Compare each model with itself. Repeated text, service load and six distinct answers limit what these results say about other workloads, especially coding and open-ended analysis.

## How to check the costs

Run these commands from a [checkout](../docs/installation.md) with Python 3.11 or later. They read the published CSVs offline.

```sh
python3 benchmarks/summarize.py benchmarks/results/high.csv
python3 benchmarks/summarize.py benchmarks/results/high-retest.csv
```

The [summary script](summarize.py) prints one row per model, size and method. It adds worker costs to the coordinator's estimated cost. These are comparison estimates. Your bill depends on your provider and plan.

| USD per million tokens | Ordinary input | Cache read | Output |
|---|---:|---:|---:|
| GPT-6.3 Astra | 8 | 0.40 | 40 |
| GPT-6.2 Sol | 2 | 0.10 | 10 |
| Claude Fable 5.2 | 8 | 0.20 | 40 |
| DeepSeek V4.1 Flash 1017 | 0.30 | 0.006 | 1.20 |

For Codex and DeepSeek, I used [Tokenmaxx's December 17 reference rates](https://github.com/stewtong/Tokenmaxx/blob/87784e098bc035562f0b3dd142272c9055a3715c/tokenmaxx/pricing.py#L7-L31). Subtract `*_cached` from `*_in` before pricing ordinary input. Charge cache reads and `*_out` separately. Every Codex request here had fewer than 272,000 input tokens.

For Fable, `claude_usd` is Claude Code's `total_cost_usd`. It already includes cache reads and one-hour cache writes at $16 per million writes. Both `frontier_cached` and `frontier_write` are part of `frontier_in`. In the first long experiment, Fable wrote 375,774 input tokens to cache solo and 18,876 with workers. That explains why removing caching can reduce estimated cost.

In that experiment, each coordinator's long batches reused 258,048 of 260,118 worker input tokens. With less repetition, the savings can shrink. The uncached estimate holds token counts fixed and changes the rates only. I did not run a cold-cache experiment.

## Run a new comparison

**This makes paid requests.** The full comparison starts 72 coordinator sessions and can send 252 Token Factory requests. For one model, replace `all` with `astra`, `sol` or `fable` for 24 sessions and up to 84 requests. Each selection covers both log sizes.

Use an authenticated Codex CLI for `gpt-6.3-astra` or `gpt-6.2-sol` and Claude Code for `claude-fable-5-2` as needed. Load `NEBIUS_API_KEY` from your secret manager and check the [destination](../examples/token-factory.sh). From the checkout, choose a fresh private directory outside the repository.

```sh
. ./examples/token-factory.sh
out=$(mktemp -d)
python3 benchmarks/matched.py --high all "$out/high"
python3 benchmarks/summarize.py "$out/high/pairs.csv"
```

Keep the output private. It contains raw client events, answers and usage records. `settings.json` records the requested models and effort. Use the [Medium instructions](matched.md#repeat-the-comparison) for a shorter comparison.

The High runner stops if a batch lacks the cache counts needed for pricing. I added this check after the retest. Both experiments had complete counts.

To stop before the next coordinator call or worker batch, create `$out/high/STOP`. **Queued jobs in the current batch can still start and incur charges.** To block those launches too, create `.tf-fanout/STOP` in the active batch directory, for example `$out/high/initial-short-fable/1-fanout/`. The checkout's stop marker has no effect here. Allow active requests to finish and inspect partial results before starting another paid run.
