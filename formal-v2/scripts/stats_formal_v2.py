#!/usr/bin/env python3
"""Run non-parametric statistical tests for formal-v2 datasets."""

from __future__ import annotations

import argparse
import csv
import math
import statistics
from pathlib import Path
from typing import Any, Optional

from scipy import stats

LOADS = (0, 25, 50, 75, 100)
GROUP_ORDER = (
    "kvm_shared",
    "kvm_pin_same_numa",
    "kvm_pin_cross_numa",
    "docker_shared",
)
CROSS_PAIRS = (
    ("kvm_shared", "kvm_pin_same_numa"),
    ("kvm_shared", "docker_shared"),
    ("kvm_pin_same_numa", "kvm_pin_cross_numa"),
)
METRICS = ("throughput_eps", "p95_latency_ms", "guest_steal_pct")


def to_float(raw: Optional[str]) -> Optional[float]:
    if raw is None:
        return None
    s = raw.strip()
    if not s or s.upper() == "NA" or s.lower() == "none":
        return None
    try:
        v = float(s)
        return None if math.isnan(v) else v
    except ValueError:
        return None


def holm_adjust(p_values: list[Optional[float]]) -> list[Optional[float]]:
    valid = [(i, p) for i, p in enumerate(p_values) if p is not None and not math.isnan(p)]
    out: list[Optional[float]] = [None] * len(p_values)
    if not valid:
        return out
    valid.sort(key=lambda x: x[1])
    m = len(valid)
    running_max = 0.0
    for rank, (orig_idx, p) in enumerate(valid):
        adj = min(1.0, (m - rank) * p)
        running_max = max(running_max, adj)
        out[orig_idx] = running_max
    return out


def cliffs_delta(xs: list[float], ys: list[float]) -> tuple[float, str]:
    gt = sum(1 for x in xs for y in ys if x > y)
    lt = sum(1 for x in xs for y in ys if x < y)
    d = (gt - lt) / (len(xs) * len(ys))
    ad = abs(d)
    if ad < 0.147:
        mag = "negligible"
    elif ad < 0.33:
        mag = "small"
    elif ad < 0.474:
        mag = "medium"
    else:
        mag = "large"
    return d, mag


def fmt(val: Optional[float], digits: int = 4) -> str:
    if val is None or math.isnan(val):
        return "NA"
    return f"{val:.{digits}f}"


def save_csv(path: Path, data: list[dict[str, Any]]) -> None:
    if not data:
        return
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(data[0].keys()), lineterminator="\n")
        w.writeheader()
        w.writerows(data)


def main() -> int:
    parser = argparse.ArgumentParser(description="Statistical testing for formal-v2 results.")
    parser.add_argument("--prefix", default="formal_v2")
    parser.add_argument("--base-dir", type=Path, default=Path.home() / "formal-v2")
    args = parser.parse_args()

    proc_dir = args.base_dir / "results" / "processed" / args.prefix
    trials_csv = proc_dir / f"{args.prefix}_trials.csv"
    if not trials_csv.exists():
        raise SystemExit(f"ERROR: trials CSV not found: {trials_csv}")

    with trials_csv.open("r", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))

    present_groups = [g for g in GROUP_ORDER if any(r["group"] == g for r in rows)]

    friedman_rows: list[dict[str, Any]] = []
    for g in present_groups:
        g_rows = [r for r in rows if r["group"] == g]
        runs = sorted({int(r["run_number"]) for r in g_rows})
        for metric in METRICS:
            blocks: list[list[float]] = []
            for rn in runs:
                vals: list[float] = []
                ok = True
                for ld in LOADS:
                    hit = [r for r in g_rows if int(r["run_number"]) == rn and int(r["load_percent"]) == ld]
                    v = to_float(hit[0][metric]) if hit else None
                    if v is None:
                        ok = False
                        break
                    vals.append(v)
                if ok:
                    blocks.append(vals)

            n_blocks = len(blocks)
            if n_blocks < 2:
                chi2 = p_val = kendall_w = None
                note = "n_blocks < 2"
            else:
                cols = [[blk[i] for blk in blocks] for i in range(len(LOADS))]
                flat = [v for blk in blocks for v in blk]
                if len(set(flat)) <= 1:
                    chi2, p_val, kendall_w, note = 0.0, 1.0, 0.0, "constant"
                else:
                    res = stats.friedmanchisquare(*cols)
                    chi2 = float(res.statistic)
                    p_val = float(res.pvalue)
                    kendall_w = chi2 / (n_blocks * (len(LOADS) - 1))
                    note = "ok"

            friedman_rows.append({
                "group": g,
                "metric": metric,
                "n_blocks": n_blocks,
                "chi2_stat": fmt(chi2),
                "p_value": fmt(p_val, 6),
                "kendalls_w": fmt(kendall_w),
                "status": note,
            })

    wilcoxon_rows: list[dict[str, Any]] = []
    for g in present_groups:
        g_rows = [r for r in rows if r["group"] == g]
        runs = sorted({int(r["run_number"]) for r in g_rows})
        for metric in ("throughput_eps", "p95_latency_ms"):
            batch: list[dict[str, Any]] = []
            raw_ps: list[Optional[float]] = []
            for ld in (25, 50, 75, 100):
                base_vals: list[float] = []
                load_vals: list[float] = []
                for rn in runs:
                    h0 = [r for r in g_rows if int(r["run_number"]) == rn and int(r["load_percent"]) == 0]
                    hl = [r for r in g_rows if int(r["run_number"]) == rn and int(r["load_percent"]) == ld]
                    v0 = to_float(h0[0][metric]) if h0 else None
                    vl = to_float(hl[0][metric]) if hl else None
                    if v0 is not None and vl is not None:
                        base_vals.append(v0)
                        load_vals.append(vl)

                n_pairs = len(base_vals)
                if n_pairs < 2:
                    med_diff = pct_chg = w_stat = p_val = None
                else:
                    diffs = [b - a for a, b in zip(base_vals, load_vals)]
                    med_base = statistics.median(base_vals)
                    med_diff = statistics.median(diffs)
                    pct_chg = (100.0 * med_diff / med_base) if med_base != 0 else None
                    if all(d == 0.0 for d in diffs):
                        w_stat, p_val = 0.0, 1.0
                    else:
                        res = stats.wilcoxon(load_vals, base_vals, zero_method="wilcox", alternative="two-sided")
                        w_stat, p_val = float(res.statistic), float(res.pvalue)

                raw_ps.append(p_val)
                batch.append({
                    "group": g,
                    "metric": metric,
                    "load_vs_0": ld,
                    "n_pairs": n_pairs,
                    "median_diff": fmt(med_diff),
                    "median_pct_change": fmt(pct_chg, 2),
                    "wilcoxon_stat": fmt(w_stat),
                    "p_value": fmt(p_val, 6),
                })

            for item, ap in zip(batch, holm_adjust(raw_ps)):
                item["p_holm"] = fmt(ap, 6)
                wilcoxon_rows.append(item)

    cross_rows: list[dict[str, Any]] = []
    for g1, g2 in CROSS_PAIRS:
        if g1 not in present_groups or g2 not in present_groups:
            continue
        for metric in ("throughput_eps", "p95_latency_ms"):
            batch = []
            raw_ps = []
            for ld in LOADS:
                xc = [v for r in rows if r["group"] == g1 and int(r["load_percent"]) == ld for v in [to_float(r[metric])] if v is not None]
                yc = [v for r in rows if r["group"] == g2 and int(r["load_percent"]) == ld for v in [to_float(r[metric])] if v is not None]
                if len(xc) < 2 or len(yc) < 2:
                    u_stat = p_val = d_val = med_g1 = med_g2 = None
                    mag = "NA"
                else:
                    med_g1 = statistics.median(xc)
                    med_g2 = statistics.median(yc)
                    res = stats.mannwhitneyu(xc, yc, alternative="two-sided")
                    u_stat, p_val = float(res.statistic), float(res.pvalue)
                    d_val, mag = cliffs_delta(xc, yc)
                raw_ps.append(p_val)
                batch.append({
                    "group_a": g1,
                    "group_b": g2,
                    "metric": metric,
                    "load_percent": ld,
                    "n_a": len(xc),
                    "n_b": len(yc),
                    "median_a": fmt(med_g1),
                    "median_b": fmt(med_g2),
                    "u_stat": fmt(u_stat),
                    "p_value": fmt(p_val, 6),
                    "cliffs_delta": fmt(d_val),
                    "effect_magnitude": mag,
                })
            for item, ap in zip(batch, holm_adjust(raw_ps)):
                item["p_holm"] = fmt(ap, 6)
                cross_rows.append(item)

    save_csv(proc_dir / f"{args.prefix}_friedman_tests.csv", friedman_rows)
    save_csv(proc_dir / f"{args.prefix}_within_group_wilcoxon.csv", wilcoxon_rows)
    save_csv(proc_dir / f"{args.prefix}_cross_group_tests.csv", cross_rows)

    print(f"=== Friedman Tests ({args.prefix}) ===")
    for r in friedman_rows:
        print(f"{r['group']:18s} {r['metric']:16s} n={r['n_blocks']:<2d} chi2={r['chi2_stat']:>8s} p={r['p_value']:>9s} W={r['kendalls_w']:>6s} ({r['status']})")

    print(f"\n=== Cross-Group Highlights at 75% & 100% ({args.prefix}) ===")
    for r in cross_rows:
        if r["load_percent"] in (75, 100):
            print(
                f"{r['group_a']} vs {r['group_b']} [{r['metric']} @{r['load_percent']}%]: "
                f"med={r['median_a']} vs {r['median_b']}, p_holm={r['p_holm']}, delta={r['cliffs_delta']} ({r['effect_magnitude']})"
            )

    print(f"\nSaved statistical CSVs -> {proc_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
