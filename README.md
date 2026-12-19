# tf-fanout

I built **tf-fanout** so I could use open-weight models on [Nebius Token Factory](https://docs.tokenfactory.nebius.com/quickstart) to read files in parallel. That leaves the model I’m working with in Codex or Claude Code free to compare the evidence and make the judgment calls.

It’s a Python CLI you can run from your terminal or through your coding agent. Give it one question for the batch and a set of files for each job. Workers can use a Chat Completions API or the Codex CLI. Each returns a JSON answer with quotes from its files. tf-fanout checks the quotes against those files and saves the answers for review.

When I’m debugging failed evaluations, I give each worker one log. My agent can then compare the findings and check the passages that matter without reading every log in full.

[Try the example](#quickstart) · [Install the CLI](docs/installation.md) · [Use Codex or Claude Code](#use-codex-or-claude-code) · [Bring your own models](docs/reference.md#use-your-own-models)

## Quickstart

In [two sample evaluations](examples/evals/), a model gave the same wrong answer twice. Asked how long the team plan keeps audit logs, it answered **30 days**. The expected answer was **90 days**.

Each sample file contains the question, the expected answer, the text that search retrieved and the model’s answer. Before I change the prompt, I want to know **whether search found the right information**. Each worker gets one file and a request to quote the `Retrieved` and `Answer` lines.

### Preview the two jobs

You’ll need Git and a Mac or Linux machine. The [package](pyproject.toml) requires Python 3.11 or later. After cloning the repository, you can preview the jobs offline without installing a package or setting an API key.

```sh
git clone https://github.com/stewtong/tf-fanout.git
cd tf-fanout
python3 -m tf_fanout --dry-run -j 2 \
  --goal 'Does Retrieved contain the Expected value? Quote Retrieved and Answer.' \
  --job first examples/evals/run-a.txt \
  --job second examples/evals/run-b.txt
```

A route names a model and how to reach it. The [included configuration](tf-fanout.toml) defines one route, `flash`, for DeepSeek V4.1 Flash 1017 on Nebius Token Factory over HTTPS. You can [use your own models](docs/reference.md#use-your-own-models) instead.

Each `--job` pairs a name with a file. Both workers get the same `--goal`, and `-j 2` sets the worker limit to two. The preview starts no workers. Look for these fields in the plan:

```json
{
  "routes": ["flash"],
  "parallelism": 2,
  "jobs": ["first", "second"]
}
```

The full plan also shows file sizes under `inputs` and route settings under `targets`. If neither variable is set, `targets.flash.missing` lists `TF_CHAT_URL` and `NEBIUS_API_KEY`.

### Run the workers

Load a [Token Factory API key](https://docs.tokenfactory.nebius.com/quickstart) into the `NEBIUS_API_KEY` environment variable, for example from your secret manager. Before running the next block, check the [setup script](examples/token-factory.sh). It sets `TF_CHAT_URL` to `https://api.tokenfactory.nebius.com/v1/chat/completions`.

**The provider receives the full text of each assigned file.** These sample files are synthetic. A successful run makes three potentially billable requests. The CLI first asks the model to reply `READY` to check availability, then sends the two jobs.

The example includes `--export-usage` so you can [estimate the batch cost](#estimate-the-batch-cost). Omit the flag to skip the local export.

```sh
. ./examples/token-factory.sh
python3 -m tf_fanout --export-usage -j 2 \
  --goal 'Does Retrieved contain the Expected value? Quote Retrieved and Answer.' \
  --job first examples/evals/run-a.txt \
  --job second examples/evals/run-b.txt
```

### Check the evidence

Open `summary.json` in the `.tf-fanout/run-…` directory the CLI prints. `REVIEW` means the response passed the automated checks, including quote matching. Open each answer file and compare it with the original.

| Answer file | What the search returned | What I’d investigate |
|---|---|---|
| `first.answer.txt` | [Run A](examples/evals/run-a.txt) mentions only the starter plan in the retrieved text. | Why did search miss the team plan? |
| `second.answer.txt` | [Run B](examples/evals/run-b.txt) includes 90 days for the team plan and 30 for the starter plan. | Did the full prompt include the passage? If so, why did the model pick 30? |

**A quote can match even when the conclusion is wrong.** In an earlier test, I asked whether search found the expected answer. The worker said “No” for Run B and quoted [the line that says 90 days](examples/evals/run-b.txt#L3). That’s why the command now asks about the `Retrieved` line by name.

If a job failed a check or request (`HOLD`) or never ran (`NOT_STARTED`), [inspect the reason](docs/reference.md#review-results-and-handle-interruptions) before comparing the runs. If no summary appears, check the availability record in `readiness.json` or the [setup errors](docs/installation.md#troubleshooting).

## Estimate the batch cost

Look for `usage.jsonl` in the run directory. It includes the availability check and both jobs. If you omitted `--export-usage`, rerunning the quickstart sends new requests. The [local export](docs/reference.md#export-batch-usage) keeps model and route labels, timings, status codes and reported token counts. It leaves out job names, file paths, prompts and answers.

[Tokenmaxx](https://github.com/stewtong/Tokenmaxx#inspect-a-tf-fanout-batch) builds a local HTML report with timings, token counts and estimated costs at public list prices. I tested tf-fanout 0.2.0 with Tokenmaxx 0.5.0 from source. From the tf-fanout repository root, where `.tf-fanout` lives, run this with [uv](https://docs.astral.sh/uv/), Git and Python 3.12 or later.

```sh
uvx --from git+https://github.com/stewtong/Tokenmaxx@main tokenmaxx fanout --runs .tf-fanout --no-open
```

Open the HTML file at the printed path. Check **Calls priced** before you use the estimate. If the report says `2/3`, the amount covers only two calls. The report excludes any tokens your coordinating agent uses to review the results. Tokenmaxx is optional.

## Use Codex or Claude Code

[Install the CLI](docs/installation.md) and [add the project skill](docs/installation.md#use-codex-or-claude-code) to run this comparison from a coding session. Invoke `$tf-fanout` in Codex or `/tf-fanout` in Claude Code. Ask your agent to preview one job per evaluation. Once you approve the plan, have it run the jobs, check the quotes and tell you which search missed the team plan.

Your agent coordinates the batch. You can keep the quickstart’s Chat Completions route, [configure a different endpoint or run Codex CLI workers](docs/reference.md#use-your-own-models). I tested Codex CLI 0.178.0. Other versions may write records that fail [tf-fanout’s Codex session checks](docs/reference.md#codex-session-checks). The provider you configure in Codex may receive project instructions from `AGENTS.md` along with the assigned text.

## Configure parallelism and fallback

The [included configuration](tf-fanout.toml) limits each batch to four concurrent jobs. Use `-j N` to change the limit or `-j all` to let every job start together. If you write your own configuration and omit both `parallelism` and `-j`, all jobs can start together.

The [warehouse example](docs/warehouse.md) shows how a third job waits for a slot when you set `-j 2`. For unattended runs, [set a time limit](docs/reference.md#review-results-and-handle-interruptions) with `--job-timeout 300`. A worker that exceeds five minutes goes on `HOLD` without a retry.

To [add a fallback model](docs/installation.md#add-a-fallback-model), list your preferred route first and set it as the default. If the availability check hits a temporary error such as HTTP 429, the CLI automatically tries the next route while time remains. By default, all availability checks share 90 seconds. The first route to pass handles the whole batch. tf-fanout [never resubmits a job after dispatch](docs/reference.md#choose-a-starting-model-or-pin-one).

## Benchmarks

I’d time a few batches on your own files before raising the worker limit. On December 17, 2026, I tested limits of 4, 8, 12, 16 and 24 workers with DeepSeek V4.1 Flash 1017 on Token Factory. I ran three batches per limit, each with 24 four-line files. For each file, the worker had to add the two `POSTED` amounts and quote both rows.

I timed [each batch](benchmarks/README.md) from CLI launch to exit, including the availability check. The median batch took 46.73 seconds at the supplied limit of four workers. The two fastest medians were 15.94 seconds at `-j 24` and 19.80 seconds at `-j 8`. The three batches at `-j 24` ranged from 10.33 to 25.04 seconds, a wider spread than the gap between medians. At both `-j 8` and `-j 24`, 69 of 72 jobs reached `REVIEW` with the right sum and both quotes. The other three at each limit had an extra JSON field and stayed on `HOLD`.

## Compatibility and testing

On December 18, 2026, I [tested clean installs from source](docs/reference.md#test-coverage). The offline suite passed on macOS with Python 3.11 through 3.14 and on Linux with Python 3.12. Each row below describes one live batch. The [Chat Completions tests](docs/reference.md#test-coverage) used only Token Factory. I haven’t verified other providers.

| Environment | Live workers | Result |
|---|---|---|
| macOS, Python 3.14.5 | DeepSeek V4.1 Flash 1017 over HTTPS | Both quickstart jobs reached `REVIEW` and correctly identified which search found the answer. |
| Linux x86-64, Python 3.12.3 | DeepSeek V4.1 Flash 1017 over HTTPS | All three totals and quotes matched the [warehouse files](docs/warehouse.md). |
| macOS, Python 3.14.5 | Codex CLI 0.178.0 with `gpt-6.2-sol` | All three totals and quotes matched the [warehouse files](docs/warehouse.md). |

In [two fallback tests](docs/reference.md#test-coverage) with two jobs each, simulated availability errors triggered a switch to a live fallback model. Three of the four jobs reached `REVIEW`. One request failed after dispatch with HTTP 529. That job stayed on `HOLD` without a retry.

## Contributing

[Run the offline tests and Ruff](CONTRIBUTING.md) before opening a pull request. For sensitive findings, follow the [security policy](SECURITY.md).

## License

[Apache-2.0](LICENSE) © 2026 stewtong
