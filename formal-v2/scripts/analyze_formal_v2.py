#!/usr/bin/env python3
"""Validate, merge, summarize, and plot formal-v2 benchmark + host telemetry datasets."""

from __future__ import annotations

import argparse
import csv
import math
import re
import statistics
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

try:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    HAS_MPL = True
except ImportError:
    HAS_MPL = False

GROUP_ORDER = [
    "kvm_shared",
    "kvm_pin_same_numa",
    "kvm_pin_cross_numa",
    "docker_shared",
]
GROUP_LABELS = {
    "kvm_shared": "KVM Shared (3vCPU / 1pCPU)",
    "kvm_pin_same_numa": "KVM Pinned (Same NUMA)",
    "kvm_pin_cross_numa": "KVM Pinned (Cross NUMA)",
    "docker_shared": "Docker Shared (3cpu / 1pCPU)",
}


def parse_iso_ns(raw: str) -> datetime:
    s = raw.strip().replace(",", ".")
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    tz_idx = max(s.rfind("+"), s.rfind("-"))
    if tz_idx > 10:
        body, tz = s[:tz_idx], s[tz_idx:]
    else:
        body, tz = s, ""
    if "." in body:
        sec, frac = body.split(".", 1)
        frac = (frac + "000000")[:6]
        body = f"{sec}.{frac}"
    return datetime.fromisoformat(body + tz)


def parse_kv_header(text: str) -> dict[str, str]:
    meta: dict[str, str] = {}
    for line in text.splitlines():
        if ":" in line and not line.startswith(" "):
            key, val = line.split(":", 1)
            key = key.strip()
            if re.fullmatch(r"[a-z0-9_]+", key):
                meta[key] = val.strip()
    return meta


def parse_benchmark_file(path: Path) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8")
    meta = parse_kv_header(text)
    eps = avg_ms = p95_ms = max_ms = None
    in_latency = False
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("events per second:"):
            eps = float(s.split(":", 1)[1].strip())
        elif s.startswith("Latency (ms):"):
            in_latency = True
        elif in_latency and s.startswith("Threads fairness:"):
            in_latency = False
        elif in_latency:
            if s.startswith("avg:"):
                avg_ms = float(s.split(":", 1)[1].strip())
            elif s.startswith("95th percentile:"):
                p95_ms = float(s.split(":", 1)[1].strip())
            elif s.startswith("max:"):
                max_ms = float(s.split(":", 1)[1].strip())
    return {
        "meta": meta,
        "throughput_eps": eps,
        "avg_latency_ms": avg_ms,
        "p95_latency_ms": p95_ms,
        "max_latency_ms": max_ms,
        "guest_steal_pct": float(meta["guest_steal_percent"]) if "guest_steal_percent" in meta else None,
    }


def parse_contention_file(path: Path) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8")
    meta = parse_kv_header(text)
    bogo_ops_real = None
    for line in text.splitlines():
        if "metrc:" in line and " cpu " in line:
            parts = line.split()
            if len(parts) >= 2:
                try:
                    bogo_ops_real = float(parts[-2])
                except ValueError:
                    pass
    return {"meta": meta, "contention_bogo_ops_s": bogo_ops_real}


def parse_perf_csv(path: Path) -> dict[str, Optional[float]]:
    totals = {
        "cycles": 0.0,
        "instructions": 0.0,
        "LLC-loads": 0.0,
        "LLC-load-misses": 0.0,
        "context-switches": 0.0,
        "cpu-migrations": 0.0,
    }
    if not path.exists():
        return {
            "perf_cycles": None,
            "perf_instructions": None,
            "perf_ipc": None,
            "perf_llc_loads": None,
            "perf_llc_misses": None,
            "perf_llc_miss_pct": None,
            "perf_ctx_switches": None,
            "perf_cpu_migrations": None,
            "perf_duration_s": None,
        }

    max_ts = 0.0
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        if not line or line.startswith("#"):
            continue
        parts = line.split(",")
        if len(parts) < 4:
            continue
        try:
            max_ts = max(max_ts, float(parts[0].strip()))
        except ValueError:
            pass
        val_str = parts[1].strip()
        ev_raw = parts[3].strip().rstrip("/")
        if "/" in ev_raw:
            ev_name = ev_raw.split("/", 1)[1]
        else:
            ev_name = ev_raw
        if ev_name not in totals:
            continue
        try:
            totals[ev_name] += float(val_str)
        except ValueError:
            continue

    ipc = (totals["instructions"] / totals["cycles"]) if totals["cycles"] > 0 else None
    llc_pct = (100.0 * totals["LLC-load-misses"] / totals["LLC-loads"]) if totals["LLC-loads"] > 0 else None
    return {
        "perf_cycles": totals["cycles"],
        "perf_instructions": totals["instructions"],
        "perf_ipc": ipc,
        "perf_llc_loads": totals["LLC-loads"],
        "perf_llc_misses": totals["LLC-load-misses"],
        "perf_llc_miss_pct": llc_pct,
        "perf_ctx_switches": totals["context-switches"],
        "perf_cpu_migrations": totals["cpu-migrations"],
        "perf_duration_s": max_ts if max_ts > 0 else None,
    }


def parse_mpstat(path: Path) -> dict[str, Optional[float]]:
    empty = {
        "mpstat_usr_pct": None,
        "mpstat_sys_pct": None,
        "mpstat_guest_pct": None,
        "mpstat_idle_pct": None,
        "mpstat_busy_pct": None,
        "mpstat_monitored_cpus": None,
    }
    if not path.exists():
        return empty

    col_idx: dict[str, int] = {}
    usr_vals: list[float] = []
    sys_vals: list[float] = []
    guest_vals: list[float] = []
    idle_vals: list[float] = []
    seen_cpus: set[str] = set()

    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        parts = line.split()
        if not parts:
            continue
        if "%usr" in parts and "%idle" in parts:
            cpu_pos = parts.index("CPU")
            for idx, tok in enumerate(parts[cpu_pos:], start=0):
                col_idx[tok] = idx
            continue
        if not col_idx or parts[0].startswith("Average"):
            continue
        # Handle both 24h ("03:38:38 4 ...") and 12h ("03:38:38 AM 4 ...")
        cpu_offset = 2 if (len(parts) > 2 and parts[1] in ("AM", "PM")) else 1
        if len(parts) <= cpu_offset:
            continue
        if not parts[cpu_offset].isdigit():
            continue
        seen_cpus.add(parts[cpu_offset])
        row = parts[cpu_offset:]
        try:
            if "%usr" in col_idx:
                usr_vals.append(float(row[col_idx["%usr"]]))
            if "%sys" in col_idx:
                sys_vals.append(float(row[col_idx["%sys"]]))
            if "%guest" in col_idx:
                guest_vals.append(float(row[col_idx["%guest"]]))
            if "%idle" in col_idx:
                idle_vals.append(float(row[col_idx["%idle"]]))
        except (ValueError, IndexError):
            continue

    if not idle_vals:
        return empty
    mean_idle = statistics.fmean(idle_vals)
    return {
        "mpstat_usr_pct": statistics.fmean(usr_vals) if usr_vals else None,
        "mpstat_sys_pct": statistics.fmean(sys_vals) if sys_vals else None,
        "mpstat_guest_pct": statistics.fmean(guest_vals) if guest_vals else None,
        "mpstat_idle_pct": mean_idle,
        "mpstat_busy_pct": 100.0 - mean_idle,
        "mpstat_monitored_cpus": len(seen_cpus) if seen_cpus else None,
    }


def parse_domstats_block(path: Path) -> dict[str, dict[str, int]]:
    data: dict[str, dict[str, int]] = {}
    if not path.exists():
        return data
    cur_dom: Optional[str] = None
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        s = line.strip()
        if s.startswith("Domain:"):
            cur_dom = s.split("'", 2)[1] if "'" in s else s.split(":", 1)[1].strip()
            data[cur_dom] = {}
        elif cur_dom and "=" in s:
            k, v = s.split("=", 1)
            try:
                data[cur_dom][k.strip()] = int(v.strip())
            except ValueError:
                pass
    return data


def parse_domstats_delta(before_path: Path, after_path: Path) -> dict[str, Optional[float]]:
    if not before_path.exists() or not after_path.exists():
        return {"bench_vcpu0_wait_ms": None, "bench_cpu_time_ms": None}
    b = parse_domstats_block(before_path).get("benchmark-vm", {})
    a = parse_domstats_block(after_path).get("benchmark-vm", {})
    wait_ms = None
    cpu_ms = None
    if "vcpu.0.wait" in b and "vcpu.0.wait" in a:
        wait_ms = (a["vcpu.0.wait"] - b["vcpu.0.wait"]) / 1e6
    if "cpu.time" in b and "cpu.time" in a:
        cpu_ms = (a["cpu.time"] - b["cpu.time"]) / 1e6
    return {"bench_vcpu0_wait_ms": wait_ms, "bench_cpu_time_ms": cpu_ms}


def parse_kvm_exits(path: Path, wall_duration_s: Optional[float] = None) -> dict[str, Optional[float]]:
    if not path.exists():
        return {"kvm_exits": None, "kvm_exits_per_s": None, "kvm_exits_wall_per_s": None}
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        if not line or line.startswith("#"):
            continue
        parts = line.split(",")
        if len(parts) >= 4 and "kvm:kvm_exit" in parts[2]:
            try:
                cnt = float(parts[0].strip())
                en_ns = float(parts[3].strip()) if len(parts) > 3 and parts[3].strip() else 0.0
                # perf stat -a aggregates enabled_time across all logical CPUs;
                # kvm_exits_per_s is per-host-vCPU/s, while kvm_exits_wall_per_s is host wall-clock exits/s.
                rate = (cnt / (en_ns / 1e9)) if en_ns > 0 else None
                wall_rate = (cnt / wall_duration_s) if (wall_duration_s and wall_duration_s > 0) else None
                return {"kvm_exits": cnt, "kvm_exits_per_s": rate, "kvm_exits_wall_per_s": wall_rate}
            except ValueError:
                pass
    return {"kvm_exits": None, "kvm_exits_per_s": None, "kvm_exits_wall_per_s": None}


def mean_sd_cv(vals: list[Optional[float]]) -> tuple[str, str, str]:
    clean = [v for v in vals if v is not None and not math.isnan(v)]
    if not clean:
        return "NA", "NA", "NA"
    m = statistics.fmean(clean)
    if len(clean) == 1:
        return f"{m:.4f}", "NA", "NA"
    sd = statistics.stdev(clean)
    cv = (100.0 * sd / m) if m != 0 else 0.0
    return f"{m:.4f}", f"{sd:.4f}", f"{cv:.2f}"


def make_plots(summary_rows: list[dict[str, Any]], fig_dir: Path, prefix: str) -> None:
    if not HAS_MPL:
        print("[WARN] matplotlib not installed; skipping figure generation.")
        return
    fig_dir.mkdir(parents=True, exist_ok=True)
    groups = [g for g in GROUP_ORDER if any(r["group"] == g for r in summary_rows)]

    metrics = [
        ("throughput_eps_mean", "throughput_eps_sd", "Throughput (events/sec)", "Throughput vs Neighbor CPU Load", "throughput_vs_load"),
        ("p95_latency_ms_mean", "p95_latency_ms_sd", "P95 Latency (ms)", "P95 Latency vs Neighbor CPU Load", "p95_latency_vs_load"),
        ("mpstat_busy_pct_mean", "mpstat_busy_pct_sd", "Monitored Pool Busy (%)", "Contention Domain Utilization vs Load", "host_busy_vs_load"),
        ("perf_ctx_sw_per_pcpu_s_mean", "perf_ctx_sw_per_pcpu_s_sd", "Context Switches (count / pCPU / sec)", "Host Context Switches per pCPU vs Load", "ctx_switches_vs_load"),
        ("guest_steal_pct_mean", "guest_steal_pct_sd", "Guest CPU Steal (%)", "Guest CPU Steal vs Neighbor CPU Load", "steal_vs_load"),
    ]

    for mean_k, sd_k, ylabel, title, fname in metrics:
        fig, ax = plt.subplots(figsize=(7.5, 4.6), dpi=160)
        plotted = False
        for g in groups:
            rows = sorted(
                [r for r in summary_rows if r["group"] == g and r[mean_k] != "NA"],
                key=lambda x: int(x["load_percent"]),
            )
            if not rows:
                continue
            xs = [int(r["load_percent"]) for r in rows]
            ys = [float(r[mean_k]) for r in rows]
            es = [float(r[sd_k]) if r[sd_k] != "NA" else 0.0 for r in rows]
            ax.errorbar(xs, ys, yerr=es, marker="o", capsize=4, linewidth=2, label=GROUP_LABELS.get(g, g))
            plotted = True
        if not plotted:
            plt.close(fig)
            continue
        ax.set_xlabel("Configured Neighbor CPU Load (%)")
        ax.set_ylabel(ylabel)
        ax.set_title(f"{title} ({prefix})")
        ax.set_xticks([0, 25, 50, 75, 100])
        ax.grid(True, linestyle="--", alpha=0.4)
        ax.legend(frameon=True)
        fig.tight_layout()
        fig.savefig(fig_dir / f"{fname}.png")
        fig.savefig(fig_dir / f"{fname}.svg")
        plt.close(fig)


def main() -> int:
    parser = argparse.ArgumentParser(description="Analyze formal-v2 datasets.")
    parser.add_argument("--prefix", default="formal_v2", help="Study prefix (e.g. smoke_v2_local or formal_v2).")
    parser.add_argument("--base-dir", type=Path, default=Path.home() / "formal-v2")
    parser.add_argument("--min-margin-sec", type=float, default=5.0)
    args = parser.parse_args()

    res_dir = args.base_dir / "results"
    exp_dir = args.base_dir / "experiments"
    proc_dir = res_dir / "processed" / args.prefix
    fig_dir = args.base_dir / "figures" / args.prefix
    proc_dir.mkdir(parents=True, exist_ok=True)

    trial_rows: list[dict[str, Any]] = []
    coverage_rows: list[dict[str, Any]] = []
    validation_errors: list[str] = []

    for group in GROUP_ORDER:
        study = f"{args.prefix}_{group}"
        raw_dir = res_dir / "raw" / study
        if not raw_dir.exists():
            continue
        sched_path = exp_dir / f"{args.prefix}_{group}_schedule.csv"
        if not sched_path.exists():
            validation_errors.append(f"Missing schedule: {sched_path}")
            continue

        with sched_path.open("r", encoding="utf-8") as fh:
            schedule = list(csv.DictReader(fh))

        for item in schedule:
            load = int(item["load_percent"])
            run_num = int(item["run_number"])
            cond = "baseline" if load == 0 else f"contention_{load}"
            raw_path = raw_dir / f"{cond}_run_{run_num}.txt"
            cont_path = res_dir / "contention" / study / f"contention_{load}_run_{run_num}.txt"
            tel_dir = res_dir / "telemetry" / study

            if not raw_path.exists():
                validation_errors.append(f"Missing raw file: {raw_path}")
                continue

            bench = parse_benchmark_file(raw_path)
            bmeta = bench["meta"]
            if bmeta.get("exit_status") != "0":
                validation_errors.append(f"Non-zero exit_status in {raw_path}")
            if bmeta.get("clock_synchronized") != "yes":
                validation_errors.append(f"Clock not synchronized in {raw_path}: {bmeta.get('clock_synchronized')}")

            pre_margin = post_margin = None
            cont_bogo = None
            margin_ok = True
            if load > 0:
                if not cont_path.exists():
                    validation_errors.append(f"Missing contention file: {cont_path}")
                    margin_ok = False
                else:
                    cont = parse_contention_file(cont_path)
                    cmeta = cont["meta"]
                    cont_bogo = cont["contention_bogo_ops_s"]
                    if cmeta.get("exit_status") != "0":
                        validation_errors.append(f"Non-zero exit_status in {cont_path}")
                    t_c_start = parse_iso_ns(cmeta["started_at"])
                    t_c_end = parse_iso_ns(cmeta["finished_at"])
                    t_b_warm = parse_iso_ns(bmeta["warmup_started_at"])
                    t_b_end = parse_iso_ns(bmeta["finished_at"])
                    pre_margin = (t_b_warm - t_c_start).total_seconds()
                    post_margin = (t_c_end - t_b_end).total_seconds()
                    if pre_margin < args.min_margin_sec or post_margin < args.min_margin_sec:
                        margin_ok = False
                        validation_errors.append(
                            f"Coverage margin < {args.min_margin_sec}s for {study} {cond} run {run_num}: "
                            f"pre={pre_margin:.2f}s, post={post_margin:.2f}s"
                        )

            perf = parse_perf_csv(tel_dir / f"{cond}_run_{run_num}_perf.csv")
            mp = parse_mpstat(tel_dir / f"{cond}_run_{run_num}_mpstat.txt")
            dom = parse_domstats_delta(
                tel_dir / f"{cond}_run_{run_num}_domstats_before.txt",
                tel_dir / f"{cond}_run_{run_num}_domstats_after.txt",
            )
            kexit = parse_kvm_exits(tel_dir / f"{cond}_run_{run_num}_kvm_exits.csv", perf.get("perf_duration_s"))

            coverage_rows.append({
                "group": group,
                "load_percent": load,
                "run_number": run_num,
                "clock_synchronized": bmeta.get("clock_synchronized", "unknown"),
                "pre_warmup_margin_s": f"{pre_margin:.2f}" if pre_margin is not None else "NA",
                "post_bench_margin_s": f"{post_margin:.2f}" if post_margin is not None else "NA",
                "margin_ok": margin_ok,
            })

            row = {
                "group": group,
                "load_percent": load,
                "run_number": run_num,
                "pinned_cpus": bmeta.get("pinned_cpus", ""),
                "throughput_eps": bench["throughput_eps"],
                "avg_latency_ms": bench["avg_latency_ms"],
                "p95_latency_ms": bench["p95_latency_ms"],
                "max_latency_ms": bench["max_latency_ms"],
                "guest_steal_pct": bench["guest_steal_pct"],
                "contention_bogo_ops_s": cont_bogo,
            }
            row.update(perf)
            row.update(mp)
            row.update(dom)
            row.update(kexit)
            n_pcpus = mp.get("mpstat_monitored_cpus") or (1 if group.endswith("_shared") else 3)
            dur_s = perf.get("perf_duration_s")
            ctx_tot = perf.get("perf_ctx_switches")
            row["monitored_pcpus"] = n_pcpus
            row["perf_ctx_sw_per_pcpu_s"] = (ctx_tot / (n_pcpus * dur_s)) if (ctx_tot is not None and dur_s and n_pcpus > 0) else None
            trial_rows.append(row)

    if not trial_rows:
        print(f"ERROR: No trials found for prefix '{args.prefix}' under {res_dir / 'raw'}")
        return 1

    # Write per-trial CSV
    trials_csv = proc_dir / f"{args.prefix}_trials.csv"
    with trials_csv.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(trial_rows[0].keys()), lineterminator="\n")
        w.writeheader()
        w.writerows(trial_rows)

    # Write coverage CSV
    cov_csv = proc_dir / f"{args.prefix}_coverage.csv"
    with cov_csv.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(coverage_rows[0].keys()), lineterminator="\n")
        w.writeheader()
        w.writerows(coverage_rows)

    # Write summary CSV
    summary_rows: list[dict[str, Any]] = []
    metric_cols = [
        "throughput_eps",
        "avg_latency_ms",
        "p95_latency_ms",
        "perf_ipc",
        "perf_llc_miss_pct",
        "perf_ctx_switches",
        "perf_ctx_sw_per_pcpu_s",
        "mpstat_busy_pct",
        "mpstat_guest_pct",
        "guest_steal_pct",
        "bench_vcpu0_wait_ms",
        "kvm_exits_per_s",
        "kvm_exits_wall_per_s",
        "contention_bogo_ops_s",
    ]
    for group in GROUP_ORDER:
        g_rows = [r for r in trial_rows if r["group"] == group]
        if not g_rows:
            continue
        for load in (0, 25, 50, 75, 100):
            sub = [r for r in g_rows if r["load_percent"] == load]
            if not sub:
                continue
            srow: dict[str, Any] = {"group": group, "load_percent": load, "n": len(sub)}
            for col in metric_cols:
                m, sd, cv = mean_sd_cv([r[col] for r in sub])
                srow[f"{col}_mean"] = m
                srow[f"{col}_sd"] = sd
                srow[f"{col}_cv_pct"] = cv
            summary_rows.append(srow)

    sum_csv = proc_dir / f"{args.prefix}_summary.csv"
    with sum_csv.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(summary_rows[0].keys()), lineterminator="\n")
        w.writeheader()
        w.writerows(summary_rows)

    make_plots(summary_rows, fig_dir, args.prefix)

    print(f"\n=== Validation Summary ({args.prefix}) ===")
    print(f"Trials parsed: {len(trial_rows)}   Validation errors: {len(validation_errors)}")
    for err in validation_errors[:10]:
        print(f"  [FAIL] {err}")

    print(f"\n{'Group':18s} {'Load':>4s} {'Thr(eps)':>9s} {'P95(ms)':>8s} {'Steal%':>7s} {'Busy%':>7s} {'IPC':>6s} {'CtxSw':>8s} {'Wait(ms)':>9s} {'BogoOps/s':>10s}")
    print("-" * 96)
    for r in summary_rows:
        print(
            f"{r['group']:18s} {int(r['load_percent']):>3d}% "
            f"{r['throughput_eps_mean']:>9s} {r['p95_latency_ms_mean']:>8s} "
            f"{r['guest_steal_pct_mean']:>7s} {r['mpstat_busy_pct_mean']:>7s} "
            f"{r['perf_ipc_mean']:>6s} {r['perf_ctx_switches_mean']:>8s} "
            f"{r['bench_vcpu0_wait_ms_mean']:>9s} {r['contention_bogo_ops_s_mean']:>10s}"
        )

    print(f"\nSaved CSVs -> {proc_dir}")
    if HAS_MPL:
        print(f"Saved Figs -> {fig_dir}")
    return 1 if validation_errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
