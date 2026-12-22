# Reporting a security issue

Use **Security → Report a vulnerability** on this repository if the option is available. Otherwise, ask [@stewtong](https://github.com/stewtong) for a private reporting channel in a [new issue](https://github.com/stewtong/tf-fanout/issues/new). Keep the public request to that one question.

In private, include the version or commit, operating system, backend, expected behavior and what happened. Use a small synthetic input to reproduce the problem. Keep credentials, private files, prompts, session logs and run directories out of the report.

## Before you run a batch

- Review the configuration, launcher and destinations for every eligible route. A worker receives the goal, context and full text of its assigned files. Codex may also send project instructions.
- For HTTPS, a pinned route selects the configured API endpoint and requested model. For Codex, check the launcher and profile to confirm the destination. A gateway may route to other upstream providers. Check its [routing and data controls](docs/providers.md#approve-every-route-before-allowing-fallback) before sharing files. The HTTPS usage export records the model you requested.
- Use files you can share with those providers. The CLI checks paths and file types. It does not detect secrets in the text.
- Keep `.tf-fanout/` and Codex session logs private. They can contain filenames, model answers and verbatim excerpts. Follow your organization’s retention policy.

Codex workers request [tool restrictions](docs/reference.md#codex-session-checks) at launch. A custom launcher or additional settings can leave tools available. The audit checks recorded activity after execution. It cannot prevent a provider from seeing text already sent. Use an isolated workspace without unrelated credentials or private files.

## Before checking a proposal

Treat responses, patches and check output as untrusted data. Never paste them into a shell. Review the exact change and keep run artifacts private. Local hashes detect mismatches. They cannot authenticate a run directory supplied by someone else.

Use a trusted installed CLI, Python runtime and external manifest. Keep the manifest and its script outside the checkout, under your control. Run from the project root in a stable workspace without concurrent writers. The [macOS check sandbox](docs/changes.md) limits filesystem, process and network access. It has no separate memory quota. Code imported by a check runs in that check’s process and can falsify the result, including by exiting early. For untrusted proposals, prefer checks that parse source as data.
