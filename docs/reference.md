# Configure and troubleshoot tf-fanout

[Install the CLI](installation.md) to run `tf-fanout` from your project directory. From the checkout you can also use `python3 -m tf_fanout` with the same arguments. Both require Python 3.11 or later on macOS or Linux.

## Choose what runs

| Command | Who does the work | What to review |
|---|---|---|
| `tf-fanout --goal …` | Workers read the supplied text. | Answer and exact quotes |
| `tf-fanout propose --edit FILE --goal …` | Workers return text including a diff. The CLI validates it in memory. | Answer, quotes and `NAME.patch` |
| `tf-fanout execute --manifest PATH --check NAME FILE…` | The local runner starts one isolated Python check on macOS. No model call. | Exit status, output and snapshot hashes |

Neither workers nor checks can apply a patch to your project through the CLI. See the [timeout walkthrough](changes.md) for the patch format, `--proposal`, isolation requirements and exit codes. The batch options below apply to reads and proposals.

## Set the batch size and check the inputs

Give the batch one question with `--goal`. Use `--context` for background every worker needs. Each `--job NAME FILE [FILE ...]` starts a separate worker process when a slot opens.

| If you want to… | Use |
|---|---|
| Review two files together | `--job compare before.txt after.txt` |
| Get independent answers | `--job before before.txt --job after after.txt` |
| Run up to four jobs at once | `-j 4`, or set `parallelism = 4` at the top of the TOML file |
| Allow all jobs to start together | `-j all` or `parallelism = "all"` |

The command line overrides the configuration. The supplied `tf-fanout.toml` sets `parallelism = 4`. If you omit `parallelism` from your file and leave off `-j`, the CLI allows all jobs to start together. Limits apply per batch. Two simultaneous batches with `-j 4` can run eight jobs in total.

Use relative paths under the working directory. Each job accepts one to eight nonempty UTF-8 files totaling at most 128,000 bytes. Assign each file once. Job names must be unique even when you ignore case. Use up to 64 ASCII letters, digits, underscores or hyphens, starting with a letter or digit.

**Check what the provider can see.** tf-fanout rejects symlinks, hard links, duplicate files and [sensitive paths](../tf_fanout/jobs.py) such as `.env` and `.ssh/`. It does not scan file contents for secrets. The Codex read-only sandbox may permit reads outside a job’s files. By the time [the audit](#codex-session-checks) flags unexpected tool use, the provider may already have received the text.

The prompt includes the goal, context and full text of the worker’s assigned files. Codex can also send project instructions from `AGENTS.md`. Before launching, verify that every eligible provider, including fallbacks, may receive that material. Use `--dry-run` to check the `routes` order, `parallelism` limit and `inputs` for each job. Each input shows a relative path and byte count. `targets` reports the backend and model, whether required settings are present and, for HTTPS routes, the URL and key variable names plus the host and port of a configured URL. Codex launchers resolve their own destinations. Check every full endpoint separately. Keep previews private if filenames or service names are sensitive.

## Choose a starting model or pin one

A route names a model and how to reach it. Before sending jobs, tf-fanout probes each candidate by asking it to reply `READY`. The first route that passes handles the entire batch. The file `readiness.json` records each probe and the selected route.

Before the first probe, tf-fanout checks every eligible route for missing settings. A `chat` route needs both environment variables set. A Codex route needs its command on your `PATH`. If one is missing, the CLI names the route and missing variable or command, then exits with code 2 before creating a run directory. It prints variable names only.

Without `--config`, the CLI reads [tf-fanout.toml](../tf-fanout.toml) in your working directory. The checkout has one HTTPS route, `flash`. For a live run, source [the URL setting](../examples/token-factory.sh) and load `NEBIUS_API_KEY` from your secret manager. A single route has no fallback.

To try fallback, copy the [two-model HTTPS template](../examples/fallback.toml) or the [five-route Codex template](../examples/five-routes.toml) and replace the placeholders. Pass the copy with `--config`. Probes follow file order, starting at `default` unless you override it. The table shows the order for the five-route template.

| Option | Routes eligible for this batch |
|---|---|
| Neither flag | `primary`, `second`, `third`, `fourth`, `last` |
| `--prefer fourth` | `fourth`, then `last` |
| `--route fourth` | Only `fourth` |

The probes share up to 90 seconds. Each probe gets the remaining time divided by the number of untried routes. Its prompt omits job text, though Codex can still send project instructions.

HTTPS failures preserve the numeric 4xx or 5xx status in `readiness.json` or the job checks, without the provider error body. If you filter old run records, keep handling `rejected` for errors such as 401 that v0.3.0 reports as `http_401`. Redirects still produce `rejected`. Only 408, 429, 500, 502, 503, 504 and 529, timeouts and recognized connection outages allow HTTPS fallback at the probe stage. Authentication, configuration, permission or validation errors stop dispatch. Once a route passes, tf-fanout never switches models or resubmits jobs. Launchers and providers may retry requests internally.

## Use your own models

For a single Chat Completions endpoint, start with [a provider configuration](providers.md). The example below mixes two backends.

The `backend` tells the CLI how to start a worker. For a direct HTTPS connection, use `chat` on every route as in the [fallback template](../examples/fallback.toml). To run Codex workers, choose `codex` for the standard CLI or `codex-tf` for the separate launcher. Every route needs an explicit `backend`. Both Codex backends also require `provider`.

Save your configuration as `routes.toml` outside the repository and pass its path with `--config`. Replace the placeholders below and remove any unused route. If you keep only the HTTPS route, set `default = "secondary"`.

```toml
default = "primary"
parallelism = 8
probe_seconds = 90

[routes.primary]
backend = "codex"
model = "your-model"
provider = "your-provider"
profile = "your-profile"

[routes.secondary]
backend = "chat"
model = "your-served-model"
url_env = "TF_CHAT_URL"
key_env = "TF_CHAT_KEY"
```

**Standard Codex.** Put `codex` on your PATH. To find `provider`, open a session log for your intended profile under `$CODEX_HOME/sessions/` (by default, `.codex/sessions/` in your home directory). In the `session_meta` record, copy only the value of `payload.model_provider`. Omit `profile` to use your default profile.

**Local `codex-tf` launcher.** This optional wrapper is separate from the standard Codex CLI and does not ship here. If your old configuration specified only a model alias, add `backend = "codex-tf"` and set `provider` to the identifier your wrapper reports. Omit `profile`. tf-fanout sets `CODEX_TF_EVIDENCE_ONLY=1` so a compatible launcher can omit tool definitions from model requests.

**HTTPS.** For the example above, set `TF_CHAT_URL` to the full HTTPS URL ending in `/chat/completions` and load `TF_CHAT_KEY` from your secret manager. Omit query strings and fragments. The port defaults to 443 and must be between 1 and 65535. tf-fanout rejects redirects. Each probe or job sends one non-streaming request with bearer authentication and the endpoint’s reasoning defaults. The [client](../tf_fanout/chat.py) expects one assistant text response with `finish_reason` set to `stop` and no tool calls. This backend runs without local tools or a Codex session audit.

### Codex session checks

Check `targets.<route>.tool_policy` in `--dry-run` for each eligible route. `no_local_tools` means the HTTPS client offers no local tools. `codex_restrictions_and_audit` means tf-fanout requests tool restrictions at launch and checks the session afterward. A preview starts no worker and cannot verify enforcement.

For probes and jobs, both Codex backends request high reasoning effort and a read-only sandbox. The launch flags request that Codex disable its shell tool, code mode host, web search, apps, plugins, image viewer and sub-agents. Codex CLI 0.178.0 can still list tools even when it rejects a call. tf-fanout also requests that each named MCP server be disabled. It reads the top-level `mcp_servers` tables in the Codex home config and `.codex/config.toml` from the working directory through the nearest Git root. Outside Git it checks only the working directory for project settings.

For standard Codex, tf-fanout also checks `<name>.config.toml` in the Codex home when the route explicitly names a profile. It skips profile files selected implicitly by the launcher. For the wrapper it checks `codex-tf.config.toml`. Unreadable, symlinked or malformed configs can stop a launch. Other configuration layers and custom wrappers can change which tools are available. Use a trusted launcher and check its configuration.

Before accepting a Codex reply, tf-fanout checks the model, provider, working directory, sandbox, tool use and recorded reply against the persistent session log. Missing or unexpected records fail the audit. A failed probe audit stops dispatch. A failed job audit puts that answer on `HOLD`.

Standard Codex CLI 0.178.0 can list available tools before a turn and confirm high reasoning effort after the prompt. The audit accepts each of these optional records once, in its expected position, only for that version of the `codex` backend. Other CLI versions that emit those records will fail the audit. A tool call, a tool result or an unrecognized response item still fails the audit.

## Review results and handle interruptions

Open the printed `.tf-fanout/run-…` directory. Treat it and any Codex history as sensitive. Check `plan.json` for the intended jobs, `readiness.json` for the route decision and `summary.json` for each job's status.

| Status | What to do |
|---|---|
| `REVIEW` | Compare `NAME.answer.txt` with the inputs in `NAME.checks.json`. Verify the reasoning and arithmetic. |
| `HOLD` | Withhold the answer. Inspect the reason and any session ID in the checks file. |
| `NOT_STARTED` | Before scheduling more work, check why dispatch stopped. |

tf-fanout compares each source with its original snapshot and the answer with the worker’s recorded output. A mismatch prevents `REVIEW`. Reads require exactly two fields, `answer` and `evidence`. Proposals require a third field, `patch`. A diff that fails validation produces `invalid_patch`. Duplicate keys anywhere in the response, including inside evidence entries, produce `invalid_evidence`. For example, a worker reading [North](../examples/north.txt) could return this JSON.

```json
{
  "answer": "13 items remain because 18 were accepted and 5 shipped.",
  "evidence": [
    {"source": "S1", "quote": "N1 ACCEPT 18"},
    {"source": "S1", "quote": "N3 SHIP 5"}
  ]
}
```

Source IDs start at `S1` in each job and follow file order. The checks file maps each ID to its path and SHA-256 digest. Every input needs at least one exact, nonempty quote. Even a short matching phrase can pass, so verify that the evidence supports the answer.

When required evidence is missing or cut off, the worker can return only `{"status":"insufficient_evidence"}`. This puts the job on `HOLD` with reason `insufficient_evidence` and produces no patch. A worker can still report that an event never appears in a complete log. Check the log’s coverage before accepting that conclusion. Quote matching alone cannot establish completeness.

If you see `invalid_evidence`, check the JSON structure as well as the quotes. For example, a worker that puts uncertainty in an extra field instead of the answer will fail validation even if the total is right. A reason such as `http_529` records an HTTP error from the service. Neither case triggers automatic resubmission.

By default the CLI waits for each worker to finish. Set `--job-timeout 300` to allow each worker five minutes. Use a positive number of seconds up to 2,147,483. The timer starts after the process launches. Queue time and readiness checks are separate. The HTTPS client also has a 600-second socket timeout.

When the job timer expires, the CLI stops the local worker process group and records `HOLD` with reason `timeout`. Other jobs can continue. The CLI never retries the job or switches providers. The provider may still finish the request and bill for it. Inspect the original run before submitting more work.

To block new launches, run `mkdir -p .tf-fanout && touch .tf-fanout/STOP` in the working directory. Active workers finish. Other batches in that directory see the same marker. Remove it when ready to allow new launches. The [host resource checks](../tf_fanout/guard.py) can also block launches when memory or process capacity runs low.

When tf-fanout detects the stop marker or a host resource stop, it records the affected batch in `emergency-stop.json`. If a run ends without a summary, compare `plan.json` with the individual checks and inspect any recorded sessions before deciding what remains to be done.

| Exit code | Meaning |
|---|---|
| 0 | The preview succeeded or every job reached `REVIEW`. |
| 1 | The summary includes a `HOLD` or `NOT_STARTED` job, including when a stop blocks queued jobs. |
| 2 | A batch error occurred, such as a missing input, failed probe with no fallback or initial stop. A usage export can also fail **after** the jobs finish. Check for `summary.json` before retrying. |
| 130 | The CLI caught a keyboard interrupt. The run may be partial. |

## Export batch usage

`--export-usage` writes a private `usage.jsonl` in the run directory when the batch ends. A dry run writes nothing. The export adds no requests. Keep it private because the model and route labels come from your configuration. Use generic route names. If the model ID itself is sensitive, leave the flag off.

Version 1 uses a fixed set of fields. The first line contains the format version (`1`), a random batch ID, planned job count, parallelism limit, elapsed wall time in milliseconds, number of attempt rows and a completion flag. Wall time runs from the start of preflight through result collection. A complete batch can include held or skipped jobs. An interrupted batch may have an incomplete export or none at all.

Each remaining line describes a probe or worker. Probes come first. Workers use the order of the `--job` arguments, numbered from one, even when they finish out of order. Queue time measures the wait for a worker slot. Worker elapsed time includes prompt preparation, launch and checks. Concurrent times overlap.

Input includes cached tokens. Output includes any reasoning tokens the provider counts there. Missing or inconsistent counts can appear as `null`. A failed call can still cost money. The export cannot see retries inside a provider or launcher. An export error returns a nonzero exit code. Check the existing results before you run another batch.

## Test coverage

See the [v0.4.1 compatibility table](../README.md#compatibility-and-testing) for the live proposal and check tests. The earlier runs below cover read jobs.

On December 18, 2026, we installed the CLI from source in clean virtual environments on Linux (x86-64, Python 3.12.3) and macOS (Python 3.14.5). The offline suite passed on both systems. We also ran it on macOS with Python 3.11.15, 3.12.13 and 3.13.13.

**Evaluation quickstart.** We also ran the [two evaluation jobs](../README.md#quickstart) from a fresh checkout on macOS with Python 3.14.5. The jobs, file sizes, route and parallelism matched the offline plan. The live plan also showed the configured host and port. DeepSeek V4.1 Flash 1017 on Token Factory correctly identified that only Run B’s retrieved text gave the team plan’s retention period. Both jobs reached `REVIEW`. We checked the retrieved text and answer lines against each file. In an earlier trial, a broader question about search produced a wrong conclusion for Run B despite a matching quote. The quickstart now names the field to check.

**Warehouse jobs.** We ran the [three warehouse jobs](warehouse.md) on Linux over HTTPS with DeepSeek V4.1 Flash 1017 and on macOS with standard Codex CLI 0.178.0 workers using `gpt-6.2-sol`. All six jobs reached `REVIEW`. We checked the totals and quotes. In a separate two-job test, both standard Codex workers returned correct totals and quotes but added an `uncertainty` field. Both answers stayed on `HOLD`. Put uncertainty inside the `answer` string.

In a separate macOS HTTPS run, a worker combined two nonadjacent lines into a single quote. The CLI held that answer. We changed the warehouse example to request separate quotes for each line. All three jobs in a new batch reached `REVIEW`. The two earlier platform tests used the original wording. In another trial the worker mistook the row ID `S2` for a second source. The CLI held that answer. The example now specifies that both quotes come from `S1`.

**Fallback on macOS.** We tested two models at a time on Token Factory. Each primary model returned `READY`. We replaced that response with an HTTP error before the CLI saw it. The backup probes and jobs went to live models.

- With a simulated 503 from DeepSeek V4.1 Flash 1017, GPT-OSS 120B handled both jobs. Both reached `REVIEW`.
- In an earlier test with a simulated 429 from GPT-OSS 120B, a different DeepSeek backup handled the batch. One job reached `REVIEW`. The other received a real HTTP 529 and stayed on `HOLD` without a retry.

We also ran the warehouse example on macOS over HTTPS and, separately, with the `codex-tf` launcher and Codex CLI 0.178.0. The [worker-limit benchmark](../benchmarks/README.md) used only HTTPS. The [matched comparison](../benchmarks/matched.md) also ran a Codex coordinator.

In separate clean installs on macOS with Python 3.14.5, Codex CLI 0.178.0 and Claude Code 2.1.319 each previewed and ran the [two evaluation jobs](installation.md#compare-two-failed-evaluations). Both agents used the project skill and the `flash` HTTPS route. All four jobs reached `REVIEW`. The Codex test explicitly passed the endpoint and API key variables to tool commands for that session. Codex needed approval for the live command after its sandbox blocked the host resource check.

Those two agents acted as coordinators. Live Linux tests covered only HTTPS. The package requires Python 3.11 or later. The live tests used Python 3.12.3 and 3.14.5. These worker tests covered Codex CLI 0.178.0. In v0.3.0 we simulated cross-provider fallback with local HTTPS fixtures. Live cross-provider fallback and real outages during a probe remain untested.

## Run the offline tests

```sh
python3 -m unittest discover -s tests -v
```

[CI](../.github/workflows/ci.yml) runs the offline suite on Linux and macOS with Python 3.11 through 3.14. See [Contributing](../CONTRIBUTING.md) for Ruff setup.

The tests use a fake Codex launcher and simulated HTTPS responses. Run them in a shell that permits process counts and memory checks. A sandbox that blocks macOS memory pressure queries or Linux process statistics can stop the tests before a worker starts.
