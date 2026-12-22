"""Audit the compact, portable study summaries and print paired results."""

import json
import math
from pathlib import Path

from shared.paired import PAIRS, STUDIES, estimate

ARM = {"planned", "graded", "passes", "failed", "ungraded", "held", "unstarted"}
PAIR = {"counts", "median_s", "p95_s", "coverage_pct", "coverage_pairs"}


def require(ok, why):
    if not ok:
        raise ValueError(why)


def validate(data):
    require(set(data) == {"studies", "comparisons"}, "Unexpected top-level fields")
    require(set(data["studies"]) == set(STUDIES), "Study list changed")
    require(set(data["comparisons"]) == set(PAIRS), "Comparison list changed")
    for study, (n, names) in STUDIES.items():
        arms = data["studies"][study]
        require(set(arms) == set(names), f"Unexpected arms in {study}")
        for name, row in arms.items():
            require(
                set(row) == ARM and all(type(v) is int and v >= 0 for v in row.values()),
                f"Invalid fields in {name}",
            )
            require(
                row["planned"] == n == row["graded"] + row["ungraded"]
                and row["graded"] == row["passes"] + row["failed"]
                and row["unstarted"] <= row["ungraded"],
                f"Bad denominator in {name}",
            )
    results = {}
    for key, (study, baseline, candidate) in PAIRS.items():
        item = data["comparisons"][key]
        require(set(item) == PAIR, f"Invalid fields in {key}")
        table = item["counts"]
        out = estimate(table)
        for index, name in enumerate((baseline, candidate)):
            arm = data["studies"][study][name]
            totals = list(map(sum, table if index == 0 else zip(*table)))
            require(totals == [arm["failed"], arm["passes"], arm["ungraded"]], f"Counts disagree for {name}")
        for field in ("median_s", "p95_s", "coverage_pct"):
            values = item[field]
            if field == "coverage_pct" and key == "pilot_coordination":
                require(
                    values == [] and type(item["coverage_pairs"]) is int and item["coverage_pairs"] == 0,
                    "No coverage comparison available",
                )
                continue
            require(
                isinstance(values, list)
                and len(values) == 2
                and all(type(v) in (float, int) and math.isfinite(v) and v >= 0 for v in values),
                f"Invalid {field}",
            )
        require(all(m <= p for m, p in zip(item["median_s"], item["p95_s"])), "Bad latency")
        if key != "pilot_coordination":
            require(
                type(item["coverage_pairs"]) is int
                and 0 < item["coverage_pairs"] <= out["pairs"]
                and max(item["coverage_pct"]) <= 100,
                "Bad coverage",
            )
        results[key] = out
    return results


def main():
    raw = json.loads(Path(__file__).with_name("results.json").read_text())
    results = validate(raw)
    print("Comparison         Pairs  Passes (base -> candidate)   W/L/T   Change in points")
    for key, v in results.items():
        print(
            f"{key:20s} {v['pairs']:2}          {v['comparator_passes']:2} -> {v['candidate_passes']:2}"
            f"              {v['wins']}/{v['losses']}/{v['ties']}      {v['delta_pp']:+.2f}"
        )
    c = results["confirmation"]
    row = raw["comparisons"]["confirmation"]
    lo, hi = c["ci95_pp"]
    worst, best = c["full_range_pp"]
    p = c["p_one_sided"]
    sign_test = "no discordant pairs" if p is None else f"one-sided p = {p:.3f}"
    print(f"Confirmation 95% paired interval [{lo:+.2f}, {hi:+.2f}], {sign_test}")
    print(
        f"All completions of {c['missing_scores']} missing grades fall in [{worst:+.2f}, {best:+.2f}] points."
    )
    print("Mandatory coverage (mean per question) %.2f%% -> %.2f%%" % tuple(row["coverage_pct"]))
    print("Median seconds %.1f -> %.1f" % tuple(row["median_s"]))
    if best < 5:
        print("Even the best completion falls below the five-point target.")


if __name__ == "__main__":
    main()
