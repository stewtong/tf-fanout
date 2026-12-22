"""Exact paired statistics from anonymous counts. No model, files or network required."""

from collections import Counter
from math import comb

STUDIES = {
    "pilot": (20, ["sol", "deepseek", "sol_readers", "sol_kimi", "sol_glm"]),
    "verification": (40, ["sol", "astra", "standard", "targeted"]),
    "confirmation": (59, ["astra", "standard"]),
}
# Study, comparator, candidate. Matrix order on both axes: fail, pass, missing.
PAIRS = {
    "pilot_readers": ("pilot", "sol", "sol_readers"),
    "pilot_coordination": ("pilot", "deepseek", "sol_readers"),
    "targeting": ("verification", "standard", "targeted"),
    "exploratory": ("verification", "astra", "standard"),
    "confirmation": ("confirmation", "astra", "standard"),
}


def matrix(pairs):
    result = [[0] * 3 for _ in range(3)]
    for a, b in pairs:
        if any(x is not None and (type(x) is not int or x not in (0, 1)) for x in (a, b)):
            raise ValueError("Scores must be integer 0, 1 or null")
        result[2 if a is None else a][2 if b is None else b] += 1
    return result


def interval(n, wins, losses):
    """Exact 2.5th and 97.5th percentiles of whole-question bootstrap means."""
    mass = {0: 1}
    for _ in range(n):
        nxt = Counter()
        for k, count in mass.items():
            for change, freq in ((1, wins), (-1, losses), (0, n - wins - losses)):
                if freq:
                    nxt[k + change] += count * freq
        mass = nxt

    def quantile(cut):
        total = 0
        for k in sorted(mass):
            total += mass[k]
            if 40 * total >= cut * n**n:
                return 100 * k / n

    return [quantile(1), quantile(39)]


def estimate(table):
    if len(table) != 3 or any(len(row) != 3 for row in table):
        raise ValueError("Expected 3 by 3 counts")
    if any(type(x) is not int or x < 0 for row in table for x in row):
        raise ValueError("Invalid count")
    (fail, wins, f_missing), (losses, both, p_missing), (missing_f, missing_p, missing_both) = table
    n = fail + wins + losses + both
    planned = sum(map(sum, table))
    if not 0 < n <= planned <= 1000:
        raise ValueError("Expected matched questions in a small study")
    discordant = wins + losses
    p = sum(comb(discordant, i) for i in range(wins, discordant + 1)) / 2**discordant if discordant else None
    # Preserve the observed score in partially graded pairs.
    low = wins - losses - p_missing - missing_f - missing_both
    high = wins - losses + f_missing + missing_p + missing_both
    return dict(
        pairs=n,
        comparator_passes=both + losses,
        candidate_passes=both + wins,
        wins=wins,
        losses=losses,
        ties=both + fail,
        delta_pp=100 * (wins - losses) / n,
        ci95_pp=interval(n, wins, losses),
        p_one_sided=p,
        missing_pairs=planned - n,
        missing_scores=planned - n + missing_both,
        full_range_pp=[100 * low / planned, 100 * high / planned],
    )


def strict(required):
    """Score a synthetic list of mandatory boolean criteria, preserving missing grades."""
    if not required or any(v is None for v in required):
        return None
    if any(type(v) is not bool for v in required):
        raise ValueError("Use booleans")
    return int(all(required))
