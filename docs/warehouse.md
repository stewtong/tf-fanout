# Run three warehouse jobs with two workers at a time

Which warehouse has the most items left to ship? This example shows how to limit concurrency and check a worker’s arithmetic. Each of the three files records how many items the warehouse accepted (`ACCEPT`) and shipped (`SHIP`). Ignore the proposed quantities marked `PREVIEW`.

Start in the [repository checkout](../README.md#preview-the-two-jobs). Preview the batch offline with Python 3.11 or later.

```sh
python3 -m tf_fanout --dry-run -j 2 \
  --goal 'Subtract SHIP from ACCEPT. Ignore PREVIEW. Quote each full row separately. Both quotes use source S1.' \
  --job north examples/north.txt \
  --job south examples/south.txt \
  --job west examples/west.txt
```

The plan should list `north`, `south` and `west` with `"parallelism": 2`. The preview starts no workers. In a live run, at most two jobs run at a time. The third waits for a slot.

## Run with Nebius Token Factory

```mermaid
flowchart TD
    A[You or your coding agent] --> B[Probe the configured model]
    B --> N[North worker]
    B --> S[South worker]
    B --> W[West worker]
    N --> Q[Check quotes against each ledger]
    S --> Q
    W --> Q
    Q --> V[You or your agent verify the totals]
```

Load a [Token Factory API key](https://docs.tokenfactory.nebius.com/quickstart) into `NEBIUS_API_KEY` through your secret manager. The [example](../examples/token-factory.toml) asks DeepSeek V4.1 Flash 1017 to reply `READY` before sending any ledgers. A successful run makes four potentially billable requests, one probe and three jobs.

**The provider receives the full text of each assigned file.** Review the [script](../examples/token-factory.sh) before running it. It sets `TF_CHAT_URL` to the Token Factory endpoint. If you switch to [workers that run the Codex CLI](reference.md#set-the-batch-size-and-check-the-inputs), their provider may also receive project instructions from `AGENTS.md`.

```sh
. ./examples/token-factory.sh
python3 -m tf_fanout -j 2 \
  --goal 'Subtract SHIP from ACCEPT. Ignore PREVIEW. Quote each full row separately. Both quotes use source S1.' \
  --job north examples/north.txt \
  --job south examples/south.txt \
  --job west examples/west.txt
```

The CLI prints a run directory under `.tf-fanout/`. Open `summary.json` there to see which jobs you can review. If the probe failed, check `readiness.json`. If you never got a run directory, [check the setup error](installation.md#troubleshooting).

- `REVIEW` means the response passed the automated checks, including quote matching. Compare `NAME.answer.txt` with the ledger to verify the calculation.
- `HOLD` means the job failed a check or request. `NOT_STARTED` means dispatch stopped before that job ran. [Inspect the reason](reference.md#review-results-and-handle-interruptions) and calculate the missing total from the original file. Wait until you’ve verified all three totals before ranking the warehouses.

For North, the two relevant rows have a `PREVIEW` row between them. Combining the two lines into one quote would fail the exact match. In one live run, `north.answer.txt` included these entries in its `evidence` array. `S1` identifies the first file assigned to that job, the North ledger.

```json
[
  {"source": "S1", "quote": "N1 ACCEPT 18"},
  {"source": "S1", "quote": "N3 SHIP 5"}
]
```

| Job | Calculation | Expected answer |
|---|---|---:|
| [North](../examples/north.txt) | 18 − 5 | 13 |
| [South](../examples/south.txt) | 27 − 6 | 21 |
| [West](../examples/west.txt) | 11 − 3 | 8 |

**South has the largest backlog with 21 items.** A worker could quote both North rows exactly and report 23. The quotes would pass. You still have to check that the worker subtracted the five items that shipped.

[Return to the evaluation quickstart](../README.md#quickstart)
