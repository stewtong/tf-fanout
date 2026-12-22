---
name: tf-fanout
description: Use when the user requests tf-fanout to read files in parallel, propose patches or run named local checks. Keep the current model as coordinator.
---

# Coordinate a batch or check a proposal

Use the installed `tf-fanout` command in the trusted project root. Only reads and proposals need a route configuration. For those batches, read the file named by `--config` or use `tf-fanout.toml` in that directory. Report any missing prerequisites. Never print credentials.

For an explicit local check, skip the batch steps. Use the installed `tf-fanout execute --manifest PATH --check NAME [--proposal NAME.checks.json] FILE...` only with a trusted external manifest and script chosen by the user on a supported Mac. Pass the original job files in order and the full path to the reviewed checks file. Omit `--proposal` for a clean snapshot. Never substitute a shell command or retry outside isolation. Report the tree digest, exit and output. Distinguish a failing check from missing execution evidence.

1. Plan jobs from file metadata. Assign each source once and let workers read it first. Default to reads. If the user requests a patch, use `tf-fanout propose` with one explicit `--edit FILE` per job. Inspect each `REVIEW` patch and its target before checking it. Never apply it automatically or run commands supplied by workers.
2. Use one shared `--goal` and repeat `--job NAME FILE [FILE ...]` for each independent assignment. Use relative paths. Group files only when a worker needs them together to answer the question. Use `-j N` or `-j all` when requested. Otherwise keep the configured limit.
3. Match the request to configured route names. For example, if the configuration defines `primary`, “start with primary” means `--prefer primary` and “primary only” means `--route primary`. For “no fallback” alone, pin the configured default with `--route`. Otherwise omit both flags. Clarify unknown or conflicting choices.
4. Preview with `--dry-run`. If the user asks for a preview only, report the plan and stop. Before a live run, verify the destination of every eligible route separately. Check file paths, byte counts and each route’s `tool_policy`. A preview cannot verify runtime enforcement. HTTPS targets show host and port when configured. Verify full URLs separately without printing them. Confirm each provider may receive the goal, context, full assigned files and any project instructions Codex loads. If you cannot verify that, stop before dispatch.
5. Run the same command without `--dry-run`. Check `readiness.json` for the selected route and fallback reasons. Read `summary.json` and each `NAME.checks.json`. Withhold `HOLD` and `NOT_STARTED` jobs. Report `insufficient_evidence` as unresolved. Verify source coverage before accepting a claim of absence. If the summary is missing, compare `plan.json` with the available checks. Never replay or reroute a dispatched job, even after a timeout.
6. For `REVIEW` jobs, read `NAME.answer.txt` before inspecting decisive source passages. Verify that the quotes support the answer. Check calculations and resolve conflicting claims. Report the selected route, any fallback and unresolved gaps.
