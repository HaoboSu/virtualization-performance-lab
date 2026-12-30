# Formal-v2 · CPU contention in KVM and Docker

[Preprint, revised 13 December 2026](paper/formal_v2_academic_report.pdf) · [Zenodo](https://doi.org/10.5281/zenodo.25152028) · [Trial data](results/processed/formal_v2/formal_v2_trials.csv) · [Analysis scripts](scripts/) · [Paper source](paper/main.tex)

In shared Docker, the benchmark completed **548.92 events/s at 75%** neighbor load and **549.35 events/s at 100%**. The mean of the ten trial P95 event latencies was **4.910 ms** and **3.992 ms**, respectively. A test limited to idle and full load would have missed the highest observed mean P95 in both shared configurations.

![Throughput, P95 event latency, guest steal time and host context switches by neighbor load](paper/figures/fig1_formal_v2_main_2x2.png)

## What the experiment measures

One single-threaded sysbench CPU benchmark ran on a dual-socket Xeon server. At nonzero targets, two stress-ng workers competed with it or ran on separate cores. The load target specifies the requested duty cycle **per worker**. Host utilization was measured separately.

| Configuration | Benchmark logical CPU | Neighbor logical CPUs | Mean trial P95 at 75% | At 100% |
|:---|:---|:---|---:|---:|
| Shared KVM | 1 | Both on 1 | 4.803 ms | 4.055 ms |
| KVM, same socket | 1 | 2 and 3 | 0.920 ms | 0.920 ms |
| KVM, other socket | 1 | 27 and 28 | 0.920 ms | 0.920 ms |
| Shared Docker | 1 | Both on 1 | 4.910 ms | 3.992 ms |

Each of the four configurations ran ten blocks of five targets (0%, 25%, 50%, 75%, 100%), for 200 trials. Load order was randomized within each block. The four configurations ran sequentially. Each trial had a five-second warm-up and a 30-second measurement window. Each P95 describes individual events within one trial.

- All 100 pinned KVM trials reported 0.92 ms at the available precision. Moving the neighbor to the other socket produced no further visible P95 improvement.
- The 0.60% idle throughput gap between shared Docker and same-socket pinned KVM combines runtime and placement differences. These trials cannot isolate virtualization overhead or attribute small throughput differences to inter-socket traffic.
- Docker shares the host kernel. The host's steal counter cannot tell how long the container waited for CPU time.

[Protocol](docs/formal-v2-protocol.md) · [Schedule](experiments/formal_v2_master_schedule.csv) · [Host configuration](results/formal_v2_run_metadata.json) · [Summary with standard deviations](results/processed/formal_v2/formal_v2_summary.csv)

## Exploratory comparison

Section 4.1 compares the two highest targets after inspection of the Xeon curves. The relative increase compares **two medians** using 100% as the reference. The test pairs trials by block within each configuration.

| Shared configuration | Median at 75% | Median at 100% | Increase | Higher / lower / tied at 75% | Exact p | Holm-adjusted p |
|:---|---:|---:|---:|---:|---:|---:|
| KVM | 4.82 ms | 3.96 ms | 21.72% | 9 / 1 / 0 | 0.00390625 | 0.0078125 |
| Docker | 4.91 ms | 3.89 ms | 26.22% | 9 / 0 / 1 | 0.00390625 | 0.0078125 |

The two-sided signed-rank test drops zero differences, averages tied ranks and enumerates every sign assignment. Holm adjustment covers these two comparisons only. Selecting the peak after seeing the data remains a source of bias.

![Estimated host VM exits and paired P95 differences on the server and in the pilot](paper/figures/fig2_formal_v2_vmexits_crossarch.png)

The [45-trial mobile CPU pilot](results/pilot_5450/rehearsal_v2_n3/rehearsal_v2_n3_trials.csv) showed the opposite KVM direction in all three blocks. Docker had one negative, one zero and one positive difference. Hardware and measurement duration both changed, so the pilot cannot separate their effects.

## Reproduce the results

Run from the repository root. The [exploratory script](scripts/exploratory_p95_analysis.py) uses Python 3.10+ and the standard library. It validates both trial tables and prints the results without writing to the repository.

```bash
python3 formal-v2/scripts/exploratory_p95_analysis.py
```

For the original Friedman, paired baseline and cross-configuration tests, use a fresh Python 3.12 environment. This command rewrites three CSV tables in the processed results directory. Use a clean working copy.

```bash
python3 -m pip install numpy==1.26.4 scipy==1.13.1
python3 formal-v2/scripts/stats_formal_v2.py --base-dir formal-v2 --prefix formal_v2
```

Three baseline throughput p-values differed with SciPy 1.17.0. The observed trial measurements were unchanged. The exploratory script computes its exact probabilities independently of SciPy.

[Rebuild the manuscript and plots](paper/README_ARXIV.txt) · [Raw logs and original experiment snapshot](https://github.com/HaoboSu/virtualization-performance-lab/releases/tag/v2.0-ebmc6-formal)

The [original run instructions](https://github.com/HaoboSu/virtualization-performance-lab/blob/13bd3d213609935b0d30ee83a0997dd0ef30df80/formal-v2/README.md#reproducing-the-analysis-or-full-experiment) describe the lab setup and raw-log workflow. The release preserves the original experiment. The revised preprint above supersedes the December 10 report for interpretation. Running the analysis requires no cloud server. The provisioning and orchestration scripts target a dedicated lab host and change its configuration.

## Limitations and next steps

The measurements cover one server and one CPU microbenchmark. Event latency cannot establish end-to-end service performance or energy savings. Aggregate counters do not establish that scheduler wake-ups caused the observed peak. A follow-up could vary the wake-up interval at fixed duty cycle, collect scheduling traces and repeat the comparison on new hosts. A service-level study could then measure missed performance regressions, test cost and energy per successful request under a latency target.
