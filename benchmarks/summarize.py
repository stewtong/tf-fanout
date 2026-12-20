"""Reprice a complete matched.py --high CSV using the reference rates in high.md."""

import argparse
import csv
import math
import statistics
from collections import defaultdict
from pathlib import Path

# USD per million tokens: ordinary input, cached input, output.
CODEX = {"gpt-6.3-astra": (8, 0.4, 40), "gpt-6.2-sol": (2, 0.1, 10)}
FABLE = "claude-fable-5-2"
WORKER = (0.30, 0.006, 1.20)
PAIRS = {(series, str(i)) for series in ("initial", "repeat") for i in (1, 2, 3)}


def cost(row, uncached=False):
    def price(prefix, rates):
        inputs = int(row[prefix + "_in"])
        hits = int(row[prefix + "_cached"])
        outputs = int(row[prefix + "_out"])
        if not 0 <= hits <= inputs or outputs < 0:
            raise ValueError("Invalid token counts")
        if prefix == "worker" and row["arm"] == "solo":
            if inputs or outputs:
                raise ValueError("Unexpected worker usage")
        elif not inputs or not outputs:
            raise ValueError("Missing token usage")
        if uncached:
            hits = 0
        return ((inputs - hits) * rates[0] + hits * rates[1] + outputs * rates[2]) / 1_000_000

    model = row["model"]
    if model == FABLE:
        # The CLI total already includes cache reads and writes.
        if not 0 <= int(row["frontier_write"]) <= int(row["frontier_in"]) - int(row["frontier_cached"]):
            raise ValueError("Invalid cache writes")
        frontier = float(row["claude_usd"])
        if not math.isfinite(frontier) or frontier <= 0:
            raise ValueError("Missing Claude Code cost")
        if uncached:
            frontier = price("frontier", (8, 0, 40))
    else:
        if int(row["frontier_in"]) > 272_000 or int(row["frontier_write"]) != 0:
            raise ValueError("Outside the measured Codex pricing tier")
        frontier = price("frontier", CODEX[model])
    return frontier + price("worker", WORKER)


def summarize(rows):
    groups = defaultdict(dict)
    for row in rows:
        key = row["model"], row["size"]
        cell = row["series"], row["pair"], row["arm"]
        if row["effort"] != "high" or row["size"] not in ("short", "long") or cell in groups[key]:
            raise ValueError("Expected unique High measurements")
        held = int(row["held"])
        if held < 0 or (held and row["arm"] == "solo") or not 0 <= int(row["correct"]) <= 6 - held:
            raise ValueError("Invalid scores")
        if not 0 < float(row["seconds"]) < math.inf:
            raise ValueError("Invalid timing")
        groups[key][cell] = row
    if not groups:
        raise ValueError("No measurements")
    for model, size in sorted(groups):
        group = groups[model, size]
        if any((model, length) not in groups for length in ("short", "long")) or set(group) != {
            (s, p, arm) for s, p in PAIRS for arm in ("solo", "fanout")
        }:
            raise ValueError(f"Incomplete pairs for {model} {size}")
        for arm in ("solo", "fanout"):
            batch = [v for k, v in group.items() if k[-1] == arm]
            yield (
                model,
                size,
                arm,
                sum(int(r["correct"]) for r in batch),
                sum(int(r["held"]) for r in batch),
                statistics.median(float(r["seconds"]) for r in batch),
                sum(cost(r) for r in batch),
                sum(cost(r, uncached=True) for r in batch),
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path)
    args = parser.parse_args()
    try:
        with args.csv.open(newline="") as f:
            results = list(summarize(csv.DictReader(f)))
    except (ValueError, KeyError, TypeError) as exc:
        parser.error(f"Cannot price this High CSV: {exc}")
    print("model size arm correct held median_s estimated_usd uncached_usd")
    for model, size, arm, correct, held, seconds, estimate, cold in results:
        print(model, size, arm, correct, held, f"{seconds:.4f}", f"{estimate:.6f}", f"{cold:.6f}")
