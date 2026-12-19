# Batch times at five worker limits

**The lowest median batch time was 15.94 seconds at `-j 24`.** In the first round, `-j 8` finished almost seven seconds sooner. Across all three rounds, both limits produced 69 passing jobs out of 72. I’d measure a few batches before choosing a limit for another workload.

| Worker limit | Batch times by round (s) | Median batch (s) | Job p50 (s) | Job p95 (s) | Passed / 72 | Passed per minute |
|---:|---|---:|---:|---:|---:|---:|
| 4 | 34.68, 77.63, 46.73 | 46.73 | 5.82 | 20.06 | 64 | 24.15 |
| 8 | 18.40, 19.80, 34.24 | 19.80 | 4.29 | 12.89 | 69 | 57.16 |
| 12 | 20.63, 18.74, 19.91 | 19.91 | 4.57 | 12.24 | 65 | 65.78 |
| 16 | 16.20, 37.30, 25.03 | 25.03 | 6.03 | 17.70 | 66 | 50.43 |
| 24 | 25.04, 15.94, 10.33 | 15.94 | 5.10 | 14.33 | 69 | 80.69 |

**333 of 360 jobs passed.** The CLI held back 27. Five returned HTTP 529 in the second four-worker batch. We checked the other 22 replies against their ledgers. Each had the right sum and both exact quotes, but an extra `uncertainty` field violated the required two-field JSON format. All 27 count as failures.

## What the timings include

On December 17, 2026 (Pacific time), we ran the [standalone CLI](../README.md) on macOS 27.2.1 (arm64) with Python 3.14.5. We pinned the [HTTPS route](../examples/token-factory.toml) to `deepseek-ai/DeepSeek-V4.1-Flash-1017` on Nebius Token Factory. Each of the 15 batches passed one readiness probe and sent 24 jobs. The CLI did not retry any jobs.

Each batch used the same 24 synthetic four-line ledgers. The worker had to add two POSTED amounts, ignore VOID and PENDING, and quote both complete POSTED rows. A pass required the CLI’s `REVIEW` status plus the [scorer’s](run.py) exact integer string and both quotes in either order. The CLI alone checks the response structure and source matches, so a wrong sum can still reach `REVIEW`.

- [Batch time](results/batches.csv) covers the CLI process from launch to exit, including the probe and all jobs. Input generation and scoring happen outside that interval.
- [Job times](results/jobs.csv) include worker startup and validation after a slot opens. They exclude queue time and the probe. The median and nearest-rank 95th percentile include all 72 attempts per limit, including failures.
- Passed jobs per minute equals 60 times all passes at that limit divided by the sum of its three batch times. The published job CSV adds `cli_status` and `reason` from the CLI checks. We filled in `extra_field` by inspecting the 22 replies held for invalid evidence. The scorer labels those rows `INVALID` and the HTTP errors `HOLD`.

The first round ran 4, 8, 12, 16 and 24 workers in order. Each subsequent round moved the first limit to the end. Three rounds on a shared service cannot separate concurrency from changing load, caching or run order. These results do not establish a capacity limit, a cost saving or performance on longer documents, a dedicated endpoint, other models or Codex backends.

## Repeat the benchmark

Follow the [API key setup](../README.md#run-the-workers). From the repository root, choose a new output directory outside the checkout. A full run makes **375 potentially billable requests**. Each batch has its own working directory, so the repository’s stop marker does not cover it.

```sh
. ./examples/token-factory.sh
python3 -B benchmarks/run.py --config examples/token-factory.toml \
  --route flash --output ../tf-run
```

Read `batches.csv` and `jobs.csv` in the output directory. Your job CSV has seven columns. The published version adds `cli_status`, `reason` and `extra_field` for the failure analysis above. Keep the per-batch run directories private.

The harness exits with 0 if every job passes, 1 if it finishes with any missed checks, and 2 if a batch cannot complete. A CLI exit code in `batches.csv` describes that batch alone. `COMPLETE` means the batch finished, even if some jobs failed.

The harness suppresses CLI output. If a batch reports `ERROR` without a run directory, confirm that both environment variables are set and use the [offline preview](../README.md#preview-the-two-jobs) to check the configuration and route name before starting another benchmark.
