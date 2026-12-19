---
name: tf-fanout
description: Use when the user requests tf-fanout to analyze independent text inputs in parallel. Keep the current model as coordinator and delegate read-only jobs.
---

# Coordinate a read-only batch

Use the installed `tf-fanout` command in the trusted directory containing the inputs. Read the configuration named by `--config` or use `tf-fanout.toml` in that directory. If the command or configuration is missing, report what’s missing. Never print credentials.

1. Plan jobs from file metadata. Assign each source once and let workers read it first. Keep edits, external actions and final decisions with the coordinator.
2. Use one shared `--goal` and repeat `--job NAME FILE [FILE ...]` for each independent assignment. Use relative paths. Group files only when a worker needs them together to answer the question. Use `-j N` or `-j all` when requested. Otherwise keep the configured limit.
3. Match the request to configured route names. For example, if the configuration defines `primary`, “start with primary” means `--prefer primary` and “primary only” means `--route primary`. For “no fallback” alone, pin the configured default with `--route`. Otherwise omit both flags. Clarify unknown or conflicting choices.
4. Preview with `--dry-run`. If the user asks for a preview only, report the plan and stop. Before a live run, verify the destination of every eligible route separately. Check file paths, byte counts and settings in the preview. HTTPS targets show host and port when configured. Verify full URLs separately without printing them. Confirm each provider may receive the goal, context, full assigned files and any project instructions Codex loads. If you cannot verify that, stop before dispatch.
5. Run the same command without `--dry-run`. Check `readiness.json` for the selected route and fallback reasons. Read `summary.json` and each `NAME.checks.json`. Withhold `HOLD` and `NOT_STARTED` jobs. If the summary is missing, compare `plan.json` with the available checks. Never replay or reroute a dispatched job, even after a timeout.
6. For `REVIEW` jobs, read `NAME.answer.txt` before inspecting decisive source passages. Verify that the quotes support the answer. Check calculations and resolve conflicting claims. Report the selected route, any fallback and unresolved gaps.
