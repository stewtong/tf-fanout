# Contributing to tf-fanout

Use Python 3.11 or later on macOS or Linux. From the repository root, create a virtual environment and install the development tools.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e '.[dev]'
ruff check .
ruff format --check .
python -m unittest discover -s tests -v
```

The tests use a fake Codex launcher and simulated HTTPS responses. You don’t need an API key. Keep the system temporary directory outside the checkout because the benchmark rejects output inside the repository.

For a bug fix, include a regression test with synthetic data. Keep each pull request focused on one change and describe how you verified it. If you change a CLI option, update the [reference](docs/reference.md) and check the [quickstart](README.md#quickstart).

Keep run directories, logs and credentials out of patches and issue reports. Follow the [security policy](SECURITY.md) for sensitive findings.
