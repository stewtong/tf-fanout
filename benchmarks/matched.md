<!-- register: benchmark note | reader: developers | consumed: GitHub with CSV -->
# Sol and Astra at Medium

On six long synthetic logs, sending GPT-6.2 Sol answers and quotes from DeepSeek workers used **68% fewer frontier input tokens** than sending it the logs. Across six paired runs the estimated token cost fell by 73%. Median time rose from 5.99 to 15.88 seconds per batch. See the [High benchmark](high.md) for a separate comparison that includes Claude Fable 5.2.

With shorter logs the cost comparison changed direction between runs. On the first three pairs, the workers cost slightly more than they saved ($0.0860 versus $0.0847 solo). On the repeat they cost less ($0.0305 versus $0.0429). For a few short logs I'd choose the faster solo run.

## GPT-6.2 Sol

On December 19, 2026, I ran two series of three pairs at each length. Each batch used the same six accounts. A correct result required the exact current policy line for that account and the right boolean answer to “Does it match 60 days?” An archived policy always contradicted the current one. Both methods got every case right. With just six distinct decisions this test says little about harder analysis.

| Trace size | Method | Correct | Frontier input | Frontier output | Worker input | Worker output | Estimated USD | Median seconds |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| Short | Solo | 36/36 | 137,726 | 924 | 0 | 0 | $0.1276 | 6.56 |
| Short | Fan-out | 36/36 | 117,948 | 936 | 31,878 | 19,559 | $0.1165 | 15.69 |
| Long | Solo | 36/36 | 365,966 | 912 | 0 | 0 | $0.5835 | 5.99 |
| Long | Fan-out | 36/36 | 116,077 | 936 | 260,118 | 22,579 | $0.1595 | 15.88 |

Tokens, correct answers and costs are totals over six batches per row. Time is the median of the six batch times. [The 24 measurements](results/matched.csv) include cached inputs and held jobs. All 72 worker jobs reached `REVIEW`. No jobs were held or left unstarted.

## GPT-6.3 Astra

I repeated the [same 24 batches](results/astra-medium.csv) with Astra at Medium. I changed the model ID in the Sol runner and used the [Astra rates](high.md#how-to-check-the-costs). All 72 worker answers passed the checks. The six policy decisions stayed the same across models and sizes.

| Logs | Estimated USD for six batches, solo → fan-out | Median seconds, solo → fan-out | Correct out of 36, solo → fan-out |
|---|---:|---:|---:|
| Short | 0.7292 → 0.4638 | 5.37 → 10.90 | 36 → 36 |
| Long | 2.4349 → 0.6255 | 5.57 → 13.26 | 36 → 36 |

## How the two methods worked

- **Solo.** A fresh read-only Codex session running Sol or Astra at Medium received all six traces in one prompt.
- **Fan-out.** The Python [runner](matched.py) sent one trace per job to `deepseek-ai/DeepSeek-V4.1-Flash-1017` on Nebius Token Factory with four concurrent slots. A fresh session with the same coordinator model received only answers and quotes that passed the CLI checks. A held job contributes no evidence and scores zero.

The runner supplied the job split and scored the final answers against the originals. Sol never opened files or used tools. In each pair, both methods got the same question and final output instructions. Within each series I ran solo first, then fan-out first, then solo first. I added the long comparison after seeing the short results. It changes the number of unrelated policy rows per file from 60 to 600 and spreads the two relevant lines across the longer file. The accounts and correct answers stay the same.

For the Sol repeat, I added stop checks between paid steps, recorded cache counts directly and replaced the separate long input generator with a `--long` option. I checked that the generated files matched byte for byte. Both series count in the Sol table.

Timing starts after writing the traces and ends when the runner parses the coordinator reply. It includes process startup, the fan-out probe, worker calls and quote checks where applicable. Scoring, human review and installation are outside the timer. I used macOS 27.2.1 on arm64, Python 3.14.5 and Codex CLI 0.178.0. An earlier setup attempt picked up CLI 0.141.0 and failed before the first answer or any worker dispatch. I selected 0.178.0 and started the comparison from the beginning.

### How to check the cost estimate

I used [Tokenmaxx's December 17 reference rates](https://github.com/stewtong/Tokenmaxx/blob/87784e098bc035562f0b3dd142272c9055a3715c/tokenmaxx/pricing.py#L7-L31) in USD per million tokens. For uncached input, cached input and output respectively, I used $2, $0.10 and $10 for Sol and $0.30, $0.006 and $1.20 for DeepSeek. These are comparison rates. Your bill depends on your provider and plan.

For each model, subtract cached tokens from total input, multiply each of the three counts by its rate, sum and divide by one million. Add both models for fan-out. Worker totals include each readiness probe. The two cache columns in the published CSV come from the Codex `turn.completed` usage and the sum of `cached` in the CLI's `usage.jsonl` request rows. I joined the cache counts and size label to the first set of results after collection. The released runner includes these columns in `pairs.csv`. The published CSV adds `series` to distinguish the two sets of pairs. A blank cache count means unknown. Leave that estimate unpriced.

Cache hits varied across runs. With Sol, the workers reused 216,448 of 260,118 input tokens on the long logs. If every input token were charged at the uncached rate, the long Sol comparison would be $0.7411 solo and $0.3466 with workers. The repeated synthetic text, CLI prompt overhead and shared service load limit what you can infer about your own files. The reduction applies to frontier input. Total tokens across the coordinator and workers increased at both sizes.

## Repeat the comparison

Use a fresh [checkout](../docs/installation.md) and an authenticated Codex CLI with access to `gpt-6.2-sol`. Load `NEBIUS_API_KEY` from your secret manager. Check the CLI version and the [destination](../examples/token-factory.sh) first. One invocation runs three pairs for one size, with six Codex sessions and up to 21 Token Factory requests. For six pairs per size, repeat both commands with a fresh output directory. Both can incur charges.

Run from the checkout. Use a new private output directory outside the repository. The runner keeps local model events and answers there.

To stop before the next coordinator call or worker batch, create `STOP` in the output directory for that size, for example `$out/short/STOP`. **Queued jobs in the current batch can still start and incur charges.** To block those launches too, create `.tf-fanout/STOP` in the active batch directory, for example `$out/short/1-fanout/`. The checkout's stop marker has no effect here. Allow active requests to finish.

```sh
codex --version
. ./examples/token-factory.sh
out=$(mktemp -d)
python3 benchmarks/matched.py "$out/short"
```

For the long comparison, use the same shell and add `--long`.

```sh
python3 benchmarks/matched.py --long "$out/long"
```

To run Astra instead, add `--medium astra` to each Python command and use fresh output paths. The default is `--medium sol`. The runner records the choice in `settings.json`.

A failed probe, interrupted batch or missing worker token counts stops the comparison. Inspect any partial output before starting a new experiment.
