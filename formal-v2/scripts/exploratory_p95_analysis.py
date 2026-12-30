"""Reproduce preprint sections 4.1 and 4.2 using the committed trial CSVs.

The 75% vs 100% contrast was chosen after inspecting the curves. Holm
adjustment covers the two shared Xeon configurations only. The pilot is
reported separately. Python 3.10+ standard library, no files overwritten.
"""

import csv
from decimal import Decimal
from fractions import Fraction
from itertools import product
from pathlib import Path
from statistics import mean, median

RESULTS = Path(__file__).resolve().parents[1] / "results"
FORMAL = RESULTS / "processed/formal_v2/formal_v2_trials.csv"
PILOT = RESULTS / "pilot_5450/rehearsal_v2_n3/rehearsal_v2_n3_trials.csv"
SHARED = ("kvm_shared", "docker_shared")
PINNED = ("kvm_pin_same_numa", "kvm_pin_cross_numa")


def read_trials(path, groups, blocks):
    """Validate the design and read P95 in integer hundredths of a millisecond."""
    values = {}
    with path.open(encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh):
            key = row["group"], int(row["load_percent"]), int(row["run_number"])
            if key in values:
                raise ValueError(f"{path}: duplicate trial {key}")
            value = Decimal(row["p95_latency_ms"]) * 100
            if not value.is_finite() or value <= 0 or value != int(value):
                raise ValueError(
                    f"{path}: invalid P95 or unexpected precision at {key}"
                )
            values[key] = int(value)
    expected = set(product(groups, (0, 25, 50, 75, 100), range(1, blocks + 1)))
    if values.keys() != expected:
        raise ValueError(
            f"{path}: unexpected or missing trials: {values.keys() ^ expected}"
        )
    return values


def exact_signed_rank(differences):
    """Two-sided conditional test with zero differences omitted and ties averaged."""
    diffs = [d for d in differences if d]
    magnitudes = sorted(map(abs, diffs))
    # Twice the midrank is the sum of the first and last rank in each tie.
    ranks2 = [
        2 * magnitudes.index(abs(d)) + magnitudes.count(abs(d)) + 1 for d in diffs
    ]
    total = sum(ranks2)
    positive = sum(r for d, r in zip(diffs, ranks2) if d > 0)
    observed = min(positive, total - positive)
    # At most ten nonzero pairs in this study. Include equally extreme sums.
    extreme = 0
    for signs in product((0, 1), repeat=len(diffs)):
        plus = sum(r * s for r, s in zip(ranks2, signs))
        if min(plus, total - plus) <= observed:
            extreme += 1
    return observed / 2, Fraction(extreme, 2 ** len(diffs))


def holm(p_values):
    adjusted = {}
    running = Fraction(0)
    for i, group in enumerate(sorted(p_values, key=p_values.get)):
        running = max(running, (len(p_values) - i) * p_values[group])
        adjusted[group] = min(Fraction(1), running)
    return adjusted


def paired(data, group, blocks):
    return [
        [data[group, load, block] for block in range(1, blocks + 1)]
        for load in (75, 100)
    ]


def main():
    formal = read_trials(FORMAL, SHARED + PINNED, 10)
    pilot = read_trials(PILOT, SHARED + PINNED[:1], 3)
    print("Xeon: exploratory 75% vs 100% (trial P95 in ms)")
    raw = {}
    for group in SHARED:
        x, y = paired(formal, group, 10)
        diffs = [a - b for a, b in zip(x, y)]
        w, raw[group] = exact_signed_rank(diffs)
        print(group)
        print("  Differences by block:", [d / 100 for d in diffs])
        print(
            f"  Higher: {sum(d > 0 for d in diffs)}, "
            f"lower: {sum(d < 0 for d in diffs)}, tied: {diffs.count(0)}"
        )
        print(f"  Means: {mean(x) / 100:.3f}, {mean(y) / 100:.3f}")
        print(f"  Medians: {median(x) / 100:.2f}, {median(y) / 100:.2f}")
        print(f"  Relative change in medians: {median(x) / median(y) - 1:+.2%}")
        print(f"  W = {w:g}, exact p = {float(raw[group]):.8f}")
    for group, p in holm(raw).items():
        print(f"  {group} Holm-adjusted p = {float(p):.8f}")
    print("Pilot: paired differences in ms (descriptive only)")
    for group in SHARED:
        x, y = paired(pilot, group, 3)
        print(group, [(a - b) / 100 for a, b in zip(x, y)])


if __name__ == "__main__":
    main()
