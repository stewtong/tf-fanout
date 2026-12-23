"""Reproduce the paired estimates and check the aggregate tables offline (Python 3.10+)."""

import csv
import json
import math
import random
import statistics as st
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ARMS = "ABCDE"
NAMES = ["Astra alone", "Flash alone", "Astra + readers", "Astra + reasoning workers", "Astra + review"]
# USD per million tokens. Writes are an extra charge on top of input.
RATES = {"astra": (8, 0.40, 40, 2), "flash": (0.30, 0.006, 1.20, 0)}
TOKENS = ("uncached", "cached", "output", "writes")
DRAWS = 20000


def read(name):
    with (ROOT / name).open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def require(test, message):
    if not test:
        raise ValueError(message)


def load_items():
    items = defaultdict(dict)
    for row in read("questions.csv"):
        key, arm = row["item"], row["arm"]
        require(arm in list(ARMS) and arm not in items[key], "Unexpected or duplicate arm")
        for field in ("score", "seconds"):
            row[field] = float(row[field])
        require(0 <= row["score"] <= 1 and 0 < row["seconds"] < 1200, "Invalid observation")
        for field in ("timeout", "numeric", "label_request", "shortened", "over_cli", "no_choice"):
            row[field] = int(row[field])
            require(row[field] in (0, 1), "Invalid indicator")
        if row["timeout"] or row["no_choice"]:
            require(row["score"] == 0, "Unexpected credit")
        for model in RATES:
            fields = [model + "_" + k for k in TOKENS]
            calls = int(row[model + "_calls"])
            expected = int(arm != "B") if model == "astra" else (2 if arm in "CD" else int(arm == "B"))
            require(calls == expected, "Wrong call count")
            missing = model == "astra" and row["timeout"]
            for k in fields:
                require((row[k] == "") == bool(missing), "Inconsistent usage coverage")
                # Zero here contributes only to known subtotals. Never price a missing session.
                row[k] = int(row[k] or 0)
                require(row[k] >= 0 and (calls or not row[k]), "Invalid token count")
            row[model + "_calls"] = calls
            row[model + "_usd"] = math.fsum(row[k] * rate for k, rate in zip(fields, RATES[model])) / 1e6
        row["known"] = row["astra_usd"] + row["flash_usd"]
        items[key][arm] = row
    for item in items.values():
        require(set(item) == set(ARMS), "Unpaired observation")
        for k in (
            "benchmark",
            "context",
            "family",
            "pilot_wording",
            "numeric",
            "shortened",
            "over_cli",
            "sequence",
            "label_request",
        ):
            require(len({r[k] for r in item.values()}) == 1, "Inconsistent pairing")
    require(len(items) == 477, "Unexpected item count")
    return list(items.values())


def latency(seconds):
    return [st.median(seconds), sorted(seconds)[math.ceil(0.95 * len(seconds)) - 1]]


def timing_and_cost(items, arm):
    # E itself is the second pass. Its standalone workflow uses both A and E.
    passes = "AE" if arm == "E" else arm
    rows = [x[a] for x in items for a in passes]
    med, tail = latency([sum(x[a]["seconds"] for a in passes) for x in items])
    full = sum(x[arm]["score"] == 1 for x in items)
    missing = sum(r["timeout"] for r in rows)
    total = math.fsum(r["known"] for r in rows)
    stats = dict(
        questions=len(items),
        score=100 * st.mean(x[arm]["score"] for x in items),
        full_credit=full,
        median_s=med,
        p95_s=tail,
        missing_usage=missing,
        final_stage_timeouts=sum(x[arm]["timeout"] for x in items),
        known_usd=total,
        usd_per_question=None if missing else total / len(items),
        usd_per_full=None if missing or not full else total / full,
    )
    for model in RATES:
        for suffix in ("calls", *TOKENS, "usd"):
            k = model + "_" + suffix
            stats[k] = sum(row[k] for row in rows)
    return stats


def add(vectors):
    return tuple(map(sum, zip(*vectors)))


def vector(x):
    # Counts, scores, exact successes, and incremental observed spend by arm.
    return (
        1,
        *(x[a]["score"] for a in ARMS),
        *(int(x[a]["score"] == 1) for a in ARMS),
        *(x[a]["known"] for a in ARMS),
    )


def contrasts(v, complete):
    n, a, b, c, d, e, fa, fb, fc, fd, fe, ca, cb, cc, cd, cr = v
    out = {k + "-A": 100 * (s - a) / n for k, s in zip("BCDE", (b, c, d, e))}
    out["D-C"] = 100 * (d - c) / n
    if complete:
        out["C/A cost per full credit"] = cc * fa / (ca * fc)
        for arm, cost, score in (("C", cc, c), ("D", cd, d)):
            # Match expected total cost with independent, uniform random review.
            p = (cost - ca) / cr
            q = min(1, max(0, p))
            out[arm + " review fraction"] = p
            out[arm + " infeasible"] = int(p != q)
            out[arm + " matched accuracy"] = 100 * (a + q * (e - a)) / n
            out[arm + " minus matched"] = 100 * (score - a - q * (e - a)) / n
    return out


def paired(items, rng):
    clusters = defaultdict(list)
    for x in items:
        clusters[x["A"]["context"]].append(vector(x))
    groups = [add(clusters[k]) for k in sorted(clusters)]
    complete = not any(x[a]["timeout"] for x in items for a in ARMS)
    point = contrasts(add(groups), complete)
    draws = defaultdict(list)
    for _ in range(DRAWS):
        stats = contrasts(add(rng.choices(groups, k=len(groups))), complete)
        for k, value in stats.items():
            draws[k].append(value)
    out = {}
    for k, value in point.items():
        ordered = sorted(draws[k])
        if k.endswith("infeasible"):
            out[k + " draw fraction"] = st.mean(ordered)
        else:
            out[k] = dict(estimate=value, ci95=[ordered[499], ordered[19499]])
    loo = [contrasts(add(groups[:j] + groups[j + 1 :]), complete)["C-A"] for j in range(len(groups))]
    out["C-A leave one context out"] = [min(loo), max(loo)]
    out["clusters"] = len(groups)
    out["equal spending"] = "estimated" if complete else "unknown due to missing usage"
    if complete:
        for arm in "CD":
            p = point[arm + " review fraction"]
            require(
                0 <= p <= 1 and out[arm + " infeasible draw fraction"] <= 0.05, "No supported spending match"
            )
            out[arm + " expected reviews"] = len(items) * p
            out[arm + " matched USD"] = sum(x["A"]["known"] + p * x["E"]["known"] for x in items)
    for k in ("B-A", "C-A", "D-A", "E-A", "D-C"):
        changes = Counter(int(x[k[0]]["score"] == 1) - int(x[k[2]]["score"] == 1) for x in items)
        out[k]["full_gain_loss_tie"] = [changes[j] for j in (1, -1, 0)]
    return out


def check_table(summary):
    table = read("tradeoffs.csv")
    require(len(table) == 15, "Wrong table length")
    labels = ["OOLONG-Synth", "LongBench v2 adapted", "OOLONG-Synth complete cases only"]
    for j, row in enumerate(table):
        g, arm = ("O", "L", "complete_O")[j // 5], ARMS[j % 5]
        require(
            row["workflow"] == NAMES[j % 5] and row["benchmark"] == labels[j // 5],
            "Unexpected table ordering",
        )
        observed = summary[g]["workflows"][arm].copy()
        observed.update(delta=None, lower95=None, upper95=None)
        if arm != "A" and g != "complete_O":
            effect = summary[g]["paired"][arm + "-A"]
            observed.update(delta=effect["estimate"], lower95=effect["ci95"][0], upper95=effect["ci95"][1])
        for k, value in row.items():
            if k in ("workflow", "benchmark"):
                continue
            expected = observed[k]
            tolerance = 0.000501 if k in ("median_s", "p95_s") else 0.00000051
            ok = value == "" if expected is None else abs(float(value) - expected) <= tolerance
            require(ok, f"Table mismatch at row {j + 2}, {k}")


def main():
    items = load_items()
    oolong, longbench = ([x for x in items if x["A"]["benchmark"] == g] for g in "OL")
    uncut = [x for x in longbench if not x["A"]["shortened"]]
    finished = [x for x in oolong if not any(x[a]["timeout"] for a in ARMS)]
    require(list(map(len, (oolong, longbench, uncut, finished))) == [352, 125, 108, 339], "Wrong cohorts")
    pilot = read("pilot.csv")
    require(len(pilot) == len({x["item"] for x in pilot}) == 48, "Wrong pilot sample")
    require(
        Counter(x["context"] for x in pilot) == Counter({x["A"]["context"]: 3 for x in oolong}),
        "Wrong pilot contexts",
    )
    rng = random.Random(631218)
    summary = {}
    for key, pop in (("O", oolong), ("L", longbench), ("uncut_L", uncut), ("complete_O", finished)):
        result = dict(workflows={a: timing_and_cost(pop, a) for a in ARMS})
        result["review_pass_median_p95_s"] = latency([x["E"]["seconds"] for x in pop])
        if key != "complete_O":
            result["paired"] = paired(pop, rng)
        summary[key] = result
    check_table(summary)
    info = summary["diagnostics"] = {}
    info["pilot C-A"] = 100 * st.mean(float(x["C"]) - float(x["A"]) for x in pilot)
    info["families"] = len({x["A"]["family"] for x in oolong})
    info["repeated wording"] = sum(int(x["A"]["pilot_wording"]) for x in oolong)
    info["over CLI limit"] = sum(x["A"]["over_cli"] for x in longbench)
    info["no choice"] = sum(x[a]["no_choice"] for x in longbench for a in ARMS)
    info["timeouts"] = sum(x[a]["timeout"] for x in items for a in ARMS)
    info["sessions"] = sum(x[a][m + "_calls"] for x in items for a in ARMS for m in RATES)
    info["observed USD counted once"] = math.fsum(x[a]["known"] for x in items for a in ARMS)
    for k, pop in (
        ("numeric", [x for x in oolong if x["A"]["numeric"]]),
        ("other", [x for x in oolong if not x["A"]["numeric"]]),
        ("reader timeout only", [x for x in oolong if x["C"]["timeout"] and not x["A"]["timeout"]]),
        ("all", oolong),
    ):
        d = [x["C"]["score"] - x["A"]["score"] for x in pop]
        info[k] = dict(n=len(pop), changed=sum(v != 0 for v in d), credits=sum(d), points=100 * st.mean(d))
    labels = [x for x in oolong if x["A"]["label_request"]]
    info["label substitution"] = dict(
        n=len(labels),
        fraction=len(labels) / len(oolong),
        astra=sum(x["A"]["score"] for x in labels),
        flash=sum(x["B"]["score"] for x in labels),
        delta=100 * sum(x["B"]["score"] - x["A"]["score"] for x in labels) / len(oolong),
    )
    print(json.dumps(summary, indent=2, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
