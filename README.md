<!-- register: developer guide | reader: coding agent users | consumed: GitHub and terminal -->
# tf-fanout

**Delegate work to open-weight models while keeping your frontier model in charge.**

I built tf-fanout to stretch my context window and token budget in Codex and Claude Code. It runs independent jobs in parallel, checks quotes against the source and verifies that proposed patches apply cleanly before I review them.

On six long synthetic logs, GPT-6.3 Astra used [**70% fewer input tokens**](benchmarks/high.md#retest-with-the-included-runner) with DeepSeek V4.1 Flash 1017 workers. Across six paired batches it scored 36/36 both ways. Median batch time rose from 7 to 11 seconds.

![Two DeepSeek workers read separate logs. Codex suggests checking the search index for one run and the model input for the other. A second example previews a timeout patch without changing the file.](docs/assets/tf-fanout.gif)

*45 seconds, edited for time. I used the installed CLI and shortened the paths and job names.* [Download the MP4](docs/assets/tf-fanout.mp4?raw=true)

[Try two logs](#quickstart) · [Review a patch](#review-a-patch) · [Use your coding agent](#use-codex-or-claude-code) · [Choose a provider](docs/providers.md) · [Compare token use and time](#benchmarks)

## When to use tf-fanout

My rule of thumb is to delegate what’s cheaper for the frontier model to verify than to do itself.

| Task | Who does the work |
|---|---|
| Identify which service failed in each of six long logs | Readers quote the failure and its cause. I check the evidence. |
| Compare 20 experiment reports | Readers extract results and test conditions. I decide which results are comparable. |
| Trace a setting across files that override each other | I keep the whole question with one model. |
| Count lines or check a job’s status | I use a direct command. |

You can [let Codex or Claude Code suggest a batch](docs/automatic-selection.md) without naming the skill in every prompt. The optional project rule stops at a preview. You decide whether to send the files.

## How it works

Say I’m changing a default timeout. I give each worker a different service’s files and ask which callers override it. tf-fanout checks the quotes. I use the frontier model to decide which callers might break.

Run the Python CLI directly or [add the skill to Codex or Claude Code](docs/installation.md#use-codex-or-claude-code). The CLI has no third-party runtime dependencies.

I use [Nebius Token Factory](https://docs.tokenfactory.nebius.com/quickstart). You can [configure another Chat Completions endpoint](docs/providers.md) or [run Codex CLI workers](docs/reference.md#use-your-own-models).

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

A route names a model and how to reach it. The [included configuration](tf-fanout.toml) defines one route, `flash`, for DeepSeek V4.1 Flash 1017 on Nebius Token Factory over HTTPS. You can [choose another endpoint](docs/providers.md) instead.

Each `--job` takes a name and one to eight nonempty UTF-8 files totaling up to 128,000 bytes per job. Assign each file only once. Both workers get the same `--goal`, and `-j 2` sets the worker limit to two.

The preview starts no workers. Check that the plan includes these fields.

```json
{
  "routes": ["flash"],
  "parallelism": 2,
  "jobs": ["first", "second"]
}
```

The full plan also shows file sizes under `inputs` and the URL and key variable names under `targets`. If neither variable is set, `targets.flash.missing` lists `TF_CHAT_URL` and `NEBIUS_API_KEY`.

The starter’s `targets.flash.tool_policy` is `no_local_tools`. For [Codex routes](docs/reference.md#codex-session-checks), tf-fanout requests tool restrictions and audits each session.

### Run the workers

Load a [Token Factory API key](https://docs.tokenfactory.nebius.com/quickstart) into the `NEBIUS_API_KEY` environment variable, for example from your secret manager. Before running the next block, check the [setup script](examples/token-factory.sh). It sets `TF_CHAT_URL` to the [Token Factory Chat Completions endpoint](docs/providers.md#choose-a-worker-endpoint).

**The provider receives the full text of each assigned file.** These samples are synthetic. If you switch to Codex CLI workers, Codex can also include project instructions from `AGENTS.md`.

With the single route in this example, a successful run makes three potentially billable requests. The CLI first asks the model to reply `READY` to check availability, then sends the two jobs.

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

If a worker reports missing evidence, you’ll see `HOLD` with reason `insufficient_evidence`. For any `HOLD` or `NOT_STARTED` job, [inspect the reason](docs/reference.md#review-results-and-handle-interruptions) before comparing the runs. If no summary appears, check the availability record in `readiness.json` or the [setup errors](docs/installation.md#troubleshooting).

## Review a patch

Suppose you want to raise a default timeout from 10 to 20 seconds. Which callers inherit it? Which set their own limit?

[Set up the timeout example](docs/changes.md) with v0.4.1 installed. Give each job one target file with `--edit`. Here the worker reads both files and can propose changes only to `settings.py`.

```sh
tf-fanout propose --goal 'Raise the default to 20. Identify callers with overrides.' \
  --job fix settings.py callers.py --edit settings.py --dry-run
```

Removing `--dry-run` sends both files to the selected provider. On `REVIEW`, inspect `fix.patch` alongside the quotes. The worker returns text. The CLI checks the diff against the original file and leaves your checkout alone.

On a [supported Mac](docs/changes.md#run-a-check-you-control-on-macos), `tf-fanout execute` lets you run your own Python check against the original files and then the proposal. The CLI runs the check in a sandbox without contacting a model. You decide whether to apply the change.

## Use Codex or Claude Code

[Install the CLI](docs/installation.md) and [add the project skill](docs/installation.md#use-codex-or-claude-code). Start a fresh session in the demo project. Your current model coordinates the work. The model in `tf-fanout.toml` reads the files.

In Codex, try this prompt. In Claude Code, move the invocation to the front and use `/tf-fanout` instead.

```text
Preview one job each for run-a.txt and run-b.txt. Did the retrieved passage give the team plan's retention period? Show me the routes and wait for approval. After the run, check the quotes and tell me which failure to investigate first. $tf-fanout
```

Check that every eligible provider may receive the files before approving a live run. If you already ran the quickstart, ask your agent to review that run directory instead. Here's the distinction I expect it to catch.

- **Run A** missed the team plan. Investigate retrieval.
- **Run B** retrieved the right policy. Check whether the passage reached the model and how it selected the plan.

## Choose a provider

| Worker configuration | What I verified |
|---|---|
| [Token Factory](examples/token-factory.toml) | Live HTTPS runs with DeepSeek V4.1 Flash 1017 |
| [OpenRouter](examples/openrouter.toml) | Offline configuration and routing only |
| [Fireworks AI](examples/fireworks.toml) | Offline configuration and routing only |

The [provider guide](docs/providers.md) shows how to use your own endpoint and how fallback works across providers. Standard Codex workers passed live tests with CLI 0.178.0. Other versions may fail the [Codex session checks](docs/reference.md#codex-session-checks).

## Estimate the batch cost

Look for `usage.jsonl` in the run directory. It includes the availability check and both jobs. If you omitted `--export-usage`, rerunning the quickstart sends new requests. The [local export](docs/reference.md#export-batch-usage) keeps model and route labels, timings, status codes and reported token counts. It leaves out job names, file paths, prompts and answers.

[Tokenmaxx](https://github.com/stewtong/Tokenmaxx#inspect-a-tf-fanout-batch) builds a local HTML report with timings, token counts and estimated costs at public list prices. I tested tf-fanout 0.2.0 with Tokenmaxx 0.5.0 from source. From the tf-fanout repository root, where `.tf-fanout` lives, run this with [uv](https://docs.astral.sh/uv/), Git and Python 3.12 or later.

```sh
uvx --from git+https://github.com/stewtong/Tokenmaxx@main tokenmaxx fanout --runs .tf-fanout --no-open
```

Open the HTML file at the printed path. Check **Calls priced** before you use the estimate. If the report says `2/3`, the amount covers only two calls. The export excludes your coordinating session. Add its cost separately when comparing workflows. Tokenmaxx is optional.

## Configure parallelism and fallback

The [included configuration](tf-fanout.toml) limits each batch to four concurrent jobs. Use `-j N` to change the limit or `-j all` to let every job start together. If you write your own configuration and omit both `parallelism` and `-j`, all jobs can start together.

The [warehouse example](docs/warehouse.md) shows how a third job waits for a slot when you set `-j 2`. For unattended runs, [set a time limit](docs/reference.md#review-results-and-handle-interruptions) with `--job-timeout 300`. A worker that exceeds five minutes goes on `HOLD` without a retry.

To [add a fallback model](docs/installation.md#add-a-fallback-model), list your preferred route first and set it as the default. If the availability check hits a temporary error such as HTTP 429, the CLI automatically tries the next route while time remains. By default, all availability checks share 90 seconds. The first route to pass handles the whole batch. tf-fanout [never resubmits a job after dispatch](docs/reference.md#choose-a-starting-model-or-pin-one).

## Benchmarks

**Independent lookups.** I asked each model to find the current retention policy in six long synthetic logs. In one run it read all six logs itself. In the other it got answers and quotes from up to four DeepSeek workers at a time. The coordinator ran in Codex or Claude Code. The workers used the Token Factory API directly. These tests didn’t measure coding session length, patch quality or local checks.

I ran six pairs per model with reasoning effort set to High, then repeated the experiment with the [runner](benchmarks/matched.py). Across the six [retest pairs](benchmarks/results/high-retest.csv), Astra used 354K input tokens alone and 107K with Flash 1017 workers, about 41K fewer per batch. With caching, estimated token cost fell from $2.25 solo to $0.36 including workers.

Read each pair as **first experiment → retest**. Savings compare estimated token costs including workers with the solo run. Extra seconds are the increase in median batch time. Scores count correct answers with workers.

| Model | Saved | Extra (s) | Score / 36 |
|---|---:|---:|---:|
| GPT-6.3 Astra | 87% → 84% | 5.21 → 4.13 | 36 → 36 |
| GPT-6.2 Sol | 81% → 84% | 5.95 → 6.53 | 36 → 36 |
| Claude Fable 5.2 | 93% → 93% | 6.21 → 7.04 | 36 → 30 |

Each coordinator scored 36/36 across six solo batches of long logs in each experiment. Fable wrapped one fan-out reply in Markdown during the retest, so the JSON scorer rejected all six answers in that batch. Every batch repeats the same six decisions. In the first experiment, over 99% of the workers’ long-log input tokens came from cache. Your savings will depend on how much text repeats.

[Check the costs, scores and timing or run the High benchmark](benchmarks/high.md). The [Medium results for Sol and Astra](benchmarks/matched.md) include a case where the workers cost more than they saved on short logs.

**Repository questions.** On 55 matched [SWE Atlas questions](benchmarks/atlas/README.md), Astra gave nine complete answers alone and seven with two DeepSeek readers. Average coverage of required facts rose from 67.09% to 71.65%. I’d keep Astra on its own for this workload. The study used a separate research harness. The accompanying analysis runs offline.

**Long-context questions.** Can two readers help when Astra still sees the full study input? In a [study of five workflows](https://stewtong.github.io/tf-fanout/long-context/) using a separate research harness, each DeepSeek V4.1 Flash 1214 reader covered half the material. Astra’s mean score went from 85.48 to 83.91 on 352 OOLONG-Synth questions. The paired 95% interval for the change included zero. [Compare token prices](https://stewtong.github.io/tf-fanout/long-context/tradeoffs.html) or [reproduce the results offline](benchmarks/long-context/README.md).

### Choosing a worker limit

I’d time a few batches on your own files before raising the worker limit. On December 17, 2026, I tested limits of 4, 8, 12, 16 and 24 workers with DeepSeek V4.1 Flash 1017 on a shared Token Factory endpoint. I ran three batches per limit, each with 24 synthetic four-line ledgers. To pass, a worker had to return the right sum and quote both `POSTED` rows.

I divided the number of passing jobs by the [total time for all three batches](benchmarks/README.md) at each limit, including availability checks. I saw **3.3× as many passing jobs per minute** at 24 workers as at four (80.69 vs. 24.15).

At four workers, 64 of 72 jobs passed. At both eight and 24 workers, 69 of 72 passed. The other three at each of those limits had an extra JSON field and stayed on `HOLD`.

Median batch time fell from 46.73 seconds at four workers to 19.80 at eight and 15.94 at 24. The three batches at `-j 24` ranged from 10.33 to 25.04 seconds, a wider spread than the gap between the two fastest medians. Service load, caching and run order could all affect the comparison.

## Compatibility and testing

| v0.4.1 command | macOS | Linux |
|---|---|---|
| Read files and check quotes | Yes | Yes |
| `propose` a patch | Yes | Yes |
| `execute` a named Python check | Requires framework CPython and `sandbox-exec` | Unavailable |

I tested the [timeout example](docs/changes.md) on macOS with Python 3.12.13. The starter’s DeepSeek V4.1 Flash 1017 over HTTPS and GPT-6.2 Sol through Codex CLI 0.178.0 both proposed changing `TIMEOUT` to 20. The local check failed on the original value of 10 and passed on the proposed value of 20. The checkout stayed unchanged.

### Earlier read tests

For v0.3.0, I ran the two evaluation jobs through Token Factory and through standard Codex workers on macOS. Both runs produced the expected answers and quotes. Fresh Codex and Claude Code sessions previewed the jobs using the installed CLI. I tested the cross-provider example against local HTTPS fixtures, including a 503 followed by a 429 and a third route that passed. No requests went to OpenRouter or Fireworks.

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
