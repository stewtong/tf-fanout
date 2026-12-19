# Reporting a security issue

Use **Security → Report a vulnerability** on this repository if the option is available. Otherwise, ask [@stewtong](https://github.com/stewtong) for a private reporting channel in a [new issue](https://github.com/stewtong/tf-fanout/issues/new). Keep the public request to that one question.

In private, include the version or commit, operating system, backend, expected behavior and what happened. Use a small synthetic input to reproduce the problem. Keep credentials, private files, prompts, session logs and run directories out of the report.

## Before you run a batch

- Review the configuration, launcher and destinations for every eligible route. A worker receives the goal, context and full text of its assigned files. Codex may also send project instructions.
- Use files you can share with those providers. The CLI checks paths and file types. It does not detect secrets in the text.
- Keep `.tf-fanout/` and Codex session logs private. They can contain filenames, model answers and verbatim excerpts. Follow your organization’s retention policy.

The [Codex audit](docs/reference.md#codex-session-checks) checks recorded activity after execution. It cannot prevent a provider from seeing text already sent.
