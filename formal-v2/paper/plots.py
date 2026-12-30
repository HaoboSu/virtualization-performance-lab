"""Rebuild both paper figures from the two committed trial tables in a new directory."""

import argparse
from pathlib import Path

import matplotlib as mpl

mpl.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.lines import Line2D


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "output_dir", type=Path, help="New directory for the two vector PDFs"
    )
    base = parser.parse_args().output_dir
    results = Path(__file__).resolve().parents[1] / "results"
    formal = pd.read_csv(results / "processed/formal_v2/formal_v2_trials.csv")
    pilot = pd.read_csv(
        results / "pilot_5450/rehearsal_v2_n3/rehearsal_v2_n3_trials.csv"
    )
    base.mkdir(parents=True, exist_ok=False)
    # Host-wide estimate in thousands/s from the per-logical-CPU rate on the Xeon.
    formal["exits"] = 104 * formal.kvm_exits_per_s / 1000
    mpl.rcParams.update(
        {
            "font.size": 9,
            "axes.spines.right": False,
            "axes.spines.top": False,
            "axes.edgecolor": "#8d959c",
            "axes.linewidth": 0.65,
            "pdf.fonttype": 42,
            "font.family": "DejaVu Sans",
            "text.color": "#182c40",
            "axes.labelcolor": "#182c40",
            "xtick.color": "#384b5e",
            "ytick.color": "#384b5e",
        }
    )
    groups = ["kvm_shared", "docker_shared", "kvm_pin_same_numa", "kvm_pin_cross_numa"]
    styles = list(
        zip(
            ["#115587", "#c64e1c", "#008576", "#76569b"],
            ["o", "s", "^", "D"],
            ["-", "-", "--", ":"],
            ["Shared KVM", "Shared Docker", "KVM · same node", "KVM · cross-node"],
        )
    )

    def lines(ax, key, title, labs, keys):
        ax.set_title(title, loc="left", weight="bold", fontsize=10, pad=7)
        ax.grid(axis="y", color="#dbe2e7", lw=0.65)
        ax.set_axisbelow(True)
        for i in keys:
            c, m, s, _ = styles[i]
            grp = formal[formal.group == groups[i]].groupby("load_percent")[key]
            ax.errorbar(
                grp.mean().index,
                grp.mean(),
                yerr=grp.std(),
                color=c,
                marker=m,
                ls=s,
                ms=4.7 if i != 2 else 6.7,
                mfc=c if i < 3 else "white",
                lw=1.55,
                capsize=2,
                elinewidth=1,
            )
        ax.set_xticks(range(0, 101, 25))
        ax.set_xlim(-4, 104)
        ax.set_ylim(*labs)
        ax.tick_params(length=2.5)

    def legend(fig):
        fig.legend(
            handles=[
                Line2D(
                    [],
                    [],
                    label=name,
                    color=c,
                    marker=m,
                    ls=s,
                    mfc="white" if i == 3 else c,
                    ms=4.6,
                )
                for i, (c, m, s, name) in enumerate(styles)
            ],
            loc="upper center",
            ncol=4,
            frameon=False,
            columnspacing=1.4,
            handlelength=2,
        )

    fig, axes = plt.subplots(2, 2, figsize=(8.15, 4.75))
    for ax, params in zip(
        axes.flat,
        [
            ("throughput_eps", "(a)  Throughput (events/s)", (470, 1150), range(4)),
            ("p95_latency_ms", "(b)  Event P95 (ms)", (0, 5.45), range(4)),
            (
                "guest_steal_pct",
                "(c)  Guest steal time (%) · KVM only",
                (-3, 56),
                [0, 2, 3],
            ),
            (
                "perf_ctx_sw_per_pcpu_s",
                "(d)  Context switches per CPU per second",
                (-70, 2000),
                range(4),
            ),
        ],
    ):
        lines(ax, *params)
    legend(fig)
    fig.subplots_adjust(
        left=0.085, right=0.985, bottom=0.127, top=0.84, wspace=0.24, hspace=0.48
    )
    fig.text(0.52, 0.025, "Neighbor CPU load target (%)", ha="center")
    fig.savefig(base / "fig1_formal_v2_main_2x2.pdf")
    fig, axes = plt.subplots(1, 2, figsize=(8.15, 2.9))
    lines(
        axes[0],
        "exits",
        "(a)  Estimated host VM exits (thousands/s)",
        (0, 18),
        [0, 2, 3],
    )
    axes[0].set_xlabel("Neighbor CPU load target (%)")
    a = axes[1]
    a.set_title(
        "(b)  P95 difference by block (75% − 100%)",
        loc="left",
        weight="bold",
        fontsize=10,
        pad=7,
    )
    a.axhline(0, color="#617083", lw=1, ls="--")
    for i, df in enumerate([formal, formal, pilot, pilot]):
        sub = df[df.group == groups[i % 2]].pivot(
            index="run_number", columns="load_percent", values="p95_latency_ms"
        )
        dif = (sub[75] - sub[100]).round(2)
        for v, k in dif.value_counts().items():
            a.scatter(
                i + 0.065 * (np.arange(k) - (k - 1) / 2),
                [v] * k,
                color=styles[i % 2][0],
                s=17,
                marker=styles[i % 2][1],
            )
    a.set_xticks(range(4), ["KVM\nXeon", "Docker\nXeon", "KVM\nPilot", "Docker\nPilot"])
    a.set_ylabel("Difference (ms)")
    a.set_ylim(-3.6, 4.2)
    a.set_xlim(-0.55, 3.55)
    a.grid(axis="y", alpha=0.24)
    a.set_axisbelow(True)
    a.tick_params(length=2.5)
    legend(fig)
    fig.subplots_adjust(left=0.063, right=0.982, bottom=0.215, top=0.72, wspace=0.29)
    fig.savefig(base / "fig2_formal_v2_vmexits_crossarch.pdf")


if __name__ == "__main__":
    main()
