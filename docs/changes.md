# Check a timeout change without touching your checkout

[Install tf-fanout v0.4.1](installation.md) and activate its virtual environment. Start in the checkout with a reviewed `tf-fanout.toml`. The example creates a fresh project outside it. Keep the same shell open.

```sh
demo=$(mktemp -d "${TMPDIR:-/tmp}/timeout.XXXXXXXX") &&
  mkdir "$demo/project" &&
  cp tf-fanout.toml "$demo/project/" &&
  cd -P "$demo/project" || exit 1
demo=$(dirname "$PWD")
printf 'TIMEOUT = 10\n' > settings.py
cat > callers.py <<'PY'
from settings import TIMEOUT
# The default used to be 30.
def fetch(seconds=TIMEOUT):
    return seconds

daily = fetch()
fast = fetch(2)
PY
```

## Ask for a patch

Preview the job. Check that `edits` lists only `settings.py` for `fix`.

```sh
tf-fanout propose --goal 'Raise the default to 20. Identify callers with overrides.' \
  --job fix settings.py callers.py --edit settings.py --dry-run
```

Configure the [provider](providers.md) in this shell. Run the same command without `--dry-run` once. The probe and job can incur charges. The worker receives both files.

Open the printed run directory. If `fix.checks.json` says `REVIEW`, inspect `fix.answer.txt` and `fix.patch`. Expect a change from 10 to 20 in `settings.py`. Check that `daily` inherits the default while `fast` still passes 2. A valid patch can solve the wrong problem. For `HOLD` or missing files, [inspect the run](reference.md#review-results-and-handle-interruptions) before proceeding.

For a reviewable proposal, both HTTPS and Codex workers must return the usual answer and exact quotes plus a `patch` string. Supply exactly one `--edit FILE` per job. Choose a different assigned file for each job. Use simple relative paths without links. Edit targets need LF endings and a final newline.

The CLI accepts a unified diff of up to 64,000 bytes for one existing file. Its two headers use the same source ID, such as `--- S1` and `+++ S1`. Each hunk needs an exact range header such as `@@ -1 +1 @@` and matching source lines. No extra headers, renames, mode changes or binary data. The CLI reconstructs the change in memory and writes a review copy with project paths. The checks file records SHA-256 hashes of the inputs, response, patch and proposed file.

## Run a check you control on macOS

Use a framework build of CPython 3.11 or newer with `/usr/bin/sandbox-exec` available. Linux supports reads and proposals only. A nested sandbox may prevent execution. A setup failure stops the command.

Create a check outside the project. This one parses the proposed assignment as data. It accepts any integer literal equal to 20 and rejects extra statements. Review the callers separately.

```sh
cat > "$demo/timeout.py" <<'PY'
import ast
from pathlib import Path

body = ast.parse(Path("settings.py").read_text()).body
assert len(body) == 1
line = body[0]
assert isinstance(line, ast.Assign) and len(line.targets) == 1
assert isinstance(line.targets[0], ast.Name) and line.targets[0].id == "TIMEOUT"
value = ast.literal_eval(line.value)
assert type(value) is int and value == 20
print("default is 20")
PY
cat > "$demo/checks.toml" <<EOF
[checks.timeout]
python = "$(python -I -c 'import pathlib, sys; print(pathlib.Path(sys.executable).resolve())')"
script = "timeout.py"
timeout = 10
EOF
tf-fanout execute --manifest "$demo/checks.toml" --check timeout settings.py callers.py
```

Expect `FAILED` and exit 1 on the original default of 10. Set `run` to the directory printed by `propose`. Supply the same input paths in the same order.

```sh
tf-fanout execute --manifest "$demo/checks.toml" --check timeout \
  --proposal "$run/fix.checks.json" settings.py callers.py
```

For the expected patch, look for `PASSED`, exit 0 and `"changed": ["settings.py"]`. The original file still says 10. Only you apply the reviewed change.

## Read the check receipt

The runner rechecks the answer, patch and inputs, then stages only the listed files in a fresh read-only working directory. It runs the named sibling Python script outside that directory with `-I -B -S`, an empty environment and closed input. The macOS profile permits reads of the snapshot, check and Python and system runtime files. It denies network access, child processes and file writes. The CLI contacts no model.

The JSON receipt on stdout includes the normalized invocation, script and bootstrap hashes, file and tree hashes, changed paths, proposal hashes when applicable, elapsed seconds, exit code and combined output. Compare the patch and tree hashes before relying on a result. Rerun the check after any change. A zero exit reports only what the check observed. See [security limits](../SECURITY.md#before-checking-a-proposal).

Exit 2 means there is no usable check result. Examples include stale evidence, unavailable isolation, a timeout (set 1 to 120 seconds) or output over 65,536 bytes. Keyboard interruption exits 130. Keep receipts private.
