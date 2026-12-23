# Install tf-fanout on macOS or Linux

You need Git and Python 3.11 or later with `venv` and `pip`. The CLI has no third-party runtime dependencies. The HTTPS examples work without Codex, Claude Code or a local model server.

For a reproducible install, clone v0.4.1. If you already cloned the repository for the [quickstart](../README.md#quickstart), you can use that checkout to follow the default branch instead.

```sh
git clone --branch v0.4.1 --depth 1 https://github.com/stewtong/tf-fanout.git
cd tf-fanout
```

Install the command in a virtual environment. Keep this shell open for the rest of the walkthrough.

```sh
python3 --version
python3 -m venv .venv
. .venv/bin/activate
python3 -m pip install .
tf-fanout --help
```

You should see `--goal`, `--job` and `--dry-run` in the help output. In a new shell, activate the environment again from the checkout with `. .venv/bin/activate`. After updating the checkout, rerun `python3 -m pip install .`.

If you’re upgrading from v0.3.0, use a fresh checkout for the new commands. Reads and patch proposals work on macOS and Linux. [Running a local check](changes.md#run-a-check-you-control-on-macos) requires a Mac with a framework build of CPython and `sandbox-exec`.

## Compare two failed evaluations

This uses the same [two sample evaluations](../examples/evals/) as the quickstart. To try the installed command outside the checkout, create a new project next to it. Use a different directory name if `fanout-demo` already exists.

```sh
FANOUT_DIR="$PWD"
mkdir ../fanout-demo &&
  cd ../fanout-demo &&
  cp "$FANOUT_DIR"/examples/evals/run-*.txt . &&
  cp "$FANOUT_DIR/examples/token-factory.toml" tf-fanout.toml
```

The CLI reads `tf-fanout.toml` from the directory where you run it. The demo and the [checkout](../tf-fanout.toml) both use a single HTTPS route called `flash`.

```sh
tf-fanout --dry-run -j 2 \
  --goal 'Did the retrieved text contain the expected answer for the requested plan? Quote the Retrieved and Answer lines.' \
  --job first run-a.txt --job second run-b.txt
```

Expect two jobs, `first` and `second`, on the `flash` route with `parallelism` set to 2. The offline preview also shows each file’s relative path and byte count. You can preview jobs with missing settings.

If you already ran these jobs in the quickstart, you can [set up your agent](#use-codex-or-claude-code) now. The live command below sends a new batch. Load a [Token Factory API key](https://docs.tokenfactory.nebius.com/quickstart) into `NEBIUS_API_KEY` through your secret manager in this shell. Check the [service URL](../examples/token-factory.sh) before sourcing it. The probe and two jobs can incur charges. Each job sends its entire trace and the question to the provider. Keep keys out of prompts, files and shell history.

```sh
. "$FANOUT_DIR/examples/token-factory.sh"
tf-fanout -j 2 \
  --goal 'Did the retrieved text contain the expected answer for the requested plan? Quote the Retrieved and Answer lines.' \
  --job first run-a.txt --job second run-b.txt
```

Open `summary.json` in the printed run directory. For each `REVIEW` result, compare the quotes in `first.answer.txt` or `second.answer.txt` with the trace. Both original runs answered “30 days” for a plan that retains logs for 90 days.

| Trace | What the retriever found | What I’d check |
|---|---|---|
| [Run A](../examples/evals/run-a.txt) | The retrieved passage covers only the starter plan. | Check why retrieval missed the team plan. |
| [Run B](../examples/evals/run-b.txt) | The passage says 90 days for the team plan and 30 for the starter plan. | Check how the model chose between the plans. |

Check the scope of each claim. In one test, a worker correctly said the retrieved passage in Run A omitted the team plan, then said the entire source omitted it. The question on line 1 names that plan. The traces show what the retriever returned. You’d need the full prompt to establish what the model saw.

If either job is on `HOLD`, [inspect its checks](reference.md#review-results-and-handle-interruptions) before drawing a conclusion.

## Use Codex or Claude Code

For [automatic selection](automatic-selection.md), use the [skill from main](https://github.com/stewtong/tf-fanout/blob/main/skills/tf-fanout/SKILL.md). The v0.4.1 tag predates that guidance. If you installed the tagged CLI, keep it and set `FANOUT_DIR` to a checkout of `main` before copying the skill below.

The [skill](../skills/tf-fanout/SKILL.md) tells your current session how to split the work and check the answers. Install it in the demo project from the same shell. Pick the command for your agent. Skip the copy if you already have a skill named `tf-fanout` and check which version your agent discovers.

For [Codex CLI](https://developers.openai.com/codex/skills/), run the following in `fanout-demo`.

```sh
mkdir -p .agents/skills
mkdir .agents/skills/tf-fanout && cp "$FANOUT_DIR/skills/tf-fanout/SKILL.md" .agents/skills/tf-fanout/
```

For [Claude Code](https://code.claude.com/docs/en/skills), use its project directory.

```sh
mkdir -p .claude/skills
mkdir .claude/skills/tf-fanout && cp "$FANOUT_DIR/skills/tf-fanout/SKILL.md" .claude/skills/tf-fanout/
```

Start a fresh session in `fanout-demo` from the activated shell. Your agent needs the installed command on its `PATH`. Try a preview first. It skips worker calls, though the agent itself may still contact its own provider.

**Codex CLI**

```text
Use one job per trace for run-a.txt and run-b.txt. Check whether each retrieved passage gives the team plan’s retention period. Show me the dry run only. $tf-fanout
```

**Claude Code**

```text
/tf-fanout Use one job per trace for run-a.txt and run-b.txt. Check whether each retrieved passage gives the team plan’s retention period. Show me the dry run only.
```

Check that the preview shows `flash` and two jobs. For a live run, confirm that the session can use the configured environment variables without printing them. Ask it to run the batch once and verify each conclusion against the quoted lines.

Codex can filter API keys from the commands it runs, even when you exported the key before starting the session. If the agent reports a missing key before dispatch, run the [live command](#compare-two-failed-evaluations) in your activated terminal instead. Give the agent the printed run directory and ask it to review the existing answers. Keep the key out of the conversation.

On macOS, the Codex sandbox can block the memory check even when the preview succeeds. In our test, Codex needed approval for the live `tf-fanout` command to read host resource statistics and reach Token Factory. Keep the resource checks enabled. If the command already ran, inspect the run directory before authorizing any further work.

For your own project, install the same skill there and supply a project `tf-fanout.toml` or specify `--config`. The CLI, the route configuration and the skill are separate. Updating the CLI leaves copied files unchanged. If your config lists model aliases without a backend, [add the backend and provider](reference.md#use-your-own-models) before running it.

To let your agent suggest a preview without naming the skill, add the [optional project rule](automatic-selection.md#add-the-project-rule) to `AGENTS.md` for Codex or `CLAUDE.md` for Claude Code. Explicit requests still work without the rule.

## Add a fallback model

For different services, start with [the cross-provider example](providers.md#approve-every-route-before-allowing-fallback). Use a distinct key variable per provider.

Use the [two-model HTTPS template](../examples/fallback.toml) with an endpoint that serves both models. From `fanout-demo`, copy it under a new name so the working `flash` example stays intact.

```sh
cp -i "$FANOUT_DIR/examples/fallback.toml" routes.toml
```

Replace `your-primary-model` and `your-backup-model` with the exact IDs your provider serves. Set `FANOUT_URL` to its full HTTPS URL ending in `/chat/completions` (omit the port for 443 or use 1 to 65535) and load `FANOUT_KEY` from your secret manager. These variables are separate from the Token Factory example.

```sh
tf-fanout --config routes.toml --dry-run \
  --goal 'Quote the retention period for each plan in the retrieved text.' \
  --job first run-a.txt --job second run-b.txt
```

Check the model IDs and the order `primary`, `backup`. To add a third model, copy the backup section, rename it `[routes.third]` and change the model ID. For a different destination, specify separate URL and key variable names. Review every eligible destination before removing `--dry-run`. For configured HTTPS routes, the preview shows the hostname and port. It omits credentials and URL paths. Check the full URL yourself. A preview cannot verify model access.

| Choice | What happens before the files go out |
|---|---|
| No flag | Probe `primary`. A temporary failure such as HTTP 429 allows a probe of `backup`. |
| `--prefer backup` | Start at `backup`. Only routes listed after it can follow. |
| `--route primary` | Probe only `primary`. Stop if it fails. |

The first model to pass handles the entire batch. A missing key, rejected login or malformed probe stops the run. Check `readiness.json` for the actual choice and the reason for each attempt.

## Troubleshooting

| Symptom | What to check |
|---|---|
| `tf-fanout: command not found` | Activate the environment in the checkout and run `command -v tf-fanout`. Start your agent from that shell. |
| `command codex-tf not found on PATH` | Your configuration calls a separate wrapper. For HTTPS, use the [starter configuration](../examples/token-factory.toml). For standard Codex, [configure the `codex` backend](reference.md#use-your-own-models). |
| `configuration file not found` | Check the current directory. The CLI resolves input paths from there even when `--config` points elsewhere. |
| A variable is missing | Export the named variable for every eligible route. The CLI checks them before creating a run directory. |
| `cannot check host resources` | Check the terminal error and `emergency-stop.json`. If the sandbox denied the check before the first probe, request approval for the specific live command. If dispatch may have started, [inspect the original run](reference.md#review-results-and-handle-interruptions) and avoid replaying it. |
| `no verified route, no jobs dispatched` | Inspect `readiness.json`. Confirm the endpoint, model ID and access. A probe must return exactly `READY` apart from surrounding whitespace. |
| `http_400` or `http_404` | Check the request format, model ID and full Chat Completions URL. The CLI stops on these probe errors. |
| `http_401` or `http_403` | Verify the host, key variable name and account permissions. Never paste the key into a prompt. These errors also stop the probes. |
| A job is on `HOLD` | Read its `.checks.json` file. For `insufficient_evidence`, compare the assigned files with the question to find what’s missing. For `invalid_evidence`, check the quotes and JSON. Repeated JSON keys fail the [response checks](reference.md#review-results-and-handle-interruptions). |
