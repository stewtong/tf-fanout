# Let your coding agent suggest a batch

If you often ask Codex or Claude Code to compare large files, you can let the agent choose when to preview a tf-fanout batch. Ask for the result in ordinary language. The agent proposes how to split the reading and waits for your approval before it starts workers.

Use this when you can check a few quotes instead of reading every file again. In the [log benchmark](../benchmarks/high.md#retest-with-the-included-runner), Astra received fewer input tokens with readers but took longer. In the [long-context study](../benchmarks/long-context/README.md), Astra still saw the original input. Adding readers did not reliably improve accuracy.

## Add the project rule

[Install the CLI](installation.md), create the [demo project](installation.md#compare-two-failed-evaluations) and [copy the project skill from main](installation.md#use-codex-or-claude-code). The preview needs no worker API key. Add the following paragraph to the project’s `AGENTS.md` for Codex or `CLAUDE.md` for Claude Code. Keep your existing instructions.

```text
For file extraction, work alone on one file or a simple command unless I ask you to delegate. Before opening multiple known, independent files cleared for workers, use the tf-fanout skill to preview substantial, checkable extraction when cost or context savings justify the delay. Stop after --dry-run and wait for my approval. Keep dependent analysis, verification and decisions with the lead model. Honor requests to work alone.
```

Start a fresh session in the project. This rule guides the agent’s judgment. The CLI does not monitor prompts or enforce the rule.

## Try it without starting workers

In `fanout-demo`, create six synthetic logs. This example stops if the `logs` directory already exists.

```sh
python3 - <<'PY'
from pathlib import Path

logs = Path("logs")
logs.mkdir()
for i in range(1, 7):
    lines = ["Health check passed.\n"] * 3000
    lines[10] = "Simulation only. Search failed.\n"
    lines[400 * i] = f"Import {i} stopped because storage refused the upload.\n"
    (logs / f"{i:02}.log").write_text("".join(lines), encoding="utf-8")
PY
```

For your own logs, use nonempty UTF-8 text and keep each [job within 128,000 bytes](reference.md#set-the-batch-size-and-check-the-inputs). Try this prompt in the demo.

> Identify which operation failed and why in each of the six long logs from logs/01.log through logs/06.log. Ignore simulations. Give the line number and a quote. The logs are cleared for workers. Saving context matters more than speed.

Look for a preview with six jobs, one per file. A preview reads files locally. It sends no worker requests. Your coding agent can still contact its own provider.

Before you approve a run, [check the destinations](reference.md#set-the-batch-size-and-check-the-inputs). Every eligible provider, including fallbacks, must be allowed to receive the goal, context, full assigned files and any project instructions the worker loads. If permission is unclear, keep the files local.

After the run, check the quoted passages before relying on the findings. For a comparison, have readers extract the facts and let the lead model explain which differences matter.

## Control the choice

- To keep a task with the lead, say “Do this yourself. No delegation.”
- To request a preview explicitly, use [the Codex or Claude Code prompt](installation.md#use-codex-or-claude-code).
- To opt out across sessions, replace the paragraph with “Use tf-fanout only when I explicitly request it.” Start a fresh session. Remove the project skill if you no longer want the agent to discover it there.
