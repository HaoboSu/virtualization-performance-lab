# Virtualization Performance Lab

**Formal-v2 · 200 trials on a dual-socket Intel Xeon server**  
How does CPU contention from a neighboring workload affect throughput and tail latency in KVM and Docker?

[Revised preprint PDF · 13 December 2026](formal-v2/paper/formal_v2_academic_report.pdf) · [Zenodo preprint](https://doi.org/10.5281/zenodo.25152028) · [Protocol](formal-v2/docs/formal-v2-protocol.md) · [Trial data](formal-v2/results/processed/formal_v2/formal_v2_trials.csv) · [Reproduce the analysis](#reproduce-the-formal-v2-analysis)

**Mean P95 latency peaked at an intermediate load.** In shared Docker, the benchmark completed about 549 events per second at both the 75% and 100% neighbor load targets. Yet mean trial P95 latency was **4.91 ms at 75%** and **3.99 ms at 100%**. Testing only idle and fully busy neighbors would have missed the highest P95 in both Docker and KVM.

> **Earlier work · [Formal-v1](#formal-v1)**  
> The first 50 trials measured interference between two VMware Workstation VMs. Formal-v2 extends that experiment to a bare-metal server and tests how CPU placement changes the result.

## Formal-v2

![Formal-v2 results for throughput, P95 latency and host telemetry across four KVM and Docker configurations](formal-v2/paper/figures/fig1_formal_v2_main_2x2.png)

### Results by neighbor load

Each cell shows the **mean of ten trial-level P95 latencies in milliseconds**. Each trial contributes one 95th percentile of individual `sysbench` event times.

| Configuration | 0% | 25% | 50% | 75% | 100% |
|:---|---:|---:|---:|---:|---:|
| KVM, shared CPU | 0.920 | 3.544 | 3.802 | **4.803** | 4.055 |
| Docker, shared CPU | 0.900 | 2.810 | 4.030 | **4.910** | 3.992 |
| KVM, separate cores on the same socket | 0.920 | 0.920 | 0.920 | 0.920 | 0.920 |
| KVM, separate cores on different sockets | 0.920 | 0.920 | 0.920 | 0.920 | 0.920 |

- **CPU sharing.** Mean KVM throughput fell from 1,088.82 to 543.29 events/s between the idle and 100% targets. Mean guest CPU steal time rose from 0.36% to 50.07%. Docker shares the host kernel, so its zero steal reading cannot tell us how long a container waited for CPU time.
- **Core placement.** All 100 trials with separate KVM cores reported a P95 of 0.92 ms. Moving the neighbor across sockets produced no additional P95 improvement at the benchmark’s reporting precision.
- **Scope.** The 75% peak was an exploratory finding on this server. A separate [45-trial mobile CPU pilot](formal-v2/results/pilot_5450/rehearsal_v2_n3/rehearsal_v2_n3_summary.csv) showed a different KVM pattern. Both hardware and trial duration changed. The scheduling mechanism remains an open question.

[Full summary with standard deviations](formal-v2/results/processed/formal_v2/formal_v2_summary.csv) · [VM exits and paired latency differences](formal-v2/paper/figures/fig2_formal_v2_vmexits_crossarch.png)

### Experimental design

The host had 104 logical CPUs, two NUMA nodes and 192 GiB of RAM. A single `sysbench` CPU thread ran for 30 seconds after a 5-second warm-up. In the shared configurations, two neighbor workers competed with the benchmark for one logical CPU whenever the neighbor was active. In the pinned configurations, the KVM neighbor ran on separate cores.

The load target sets the requested duty cycle of each `stress-ng` worker. At 0% the neighbor was idle. Host CPU utilization was measured separately.

Each of the four configurations ran in ten blocks. Each block contained all five targets in randomized order, giving **4 × 10 × 5 = 200 trials**. The configurations ran sequentially, so comparisons between them may still include time effects.

[Randomized schedule](formal-v2/experiments/formal_v2_master_schedule.csv) · [Run metadata](formal-v2/results/formal_v2_run_metadata.json) · [Scripts](formal-v2/scripts/) · [Raw data release](https://github.com/HaoboSu/virtualization-performance-lab/releases/tag/v2.0-ebmc6-formal)

### Reproduce the Formal-v2 analysis

To reproduce the **exploratory 75% vs 100% comparison** in section 4.1, run this command from the repository root with Python 3.10 or later. It uses only the standard library and reads the committed CSVs without changing them.

```bash
python3 formal-v2/scripts/exploratory_p95_analysis.py
```

The median trial P95 was 21.72% higher for shared KVM and 26.22% higher for shared Docker at 75% relative to full load. The table above reports means. See the [paired results and limitations](formal-v2/README.md#exploratory-comparison) for the exact test, the pilot and the limits of this comparison.

For the original baseline and cross-configuration tests, run these commands from the repository root in a fresh Python 3.12 environment. The script reads the committed trial CSV and rewrites the three statistical tables in [the processed results directory](formal-v2/results/processed/formal_v2/). This step requires no virtual machines or raw telemetry downloads.

```bash
python3 -m pip install numpy==1.26.4 scipy==1.13.1
python3 formal-v2/scripts/stats_formal_v2.py --base-dir formal-v2 --prefix formal_v2
```

This environment reproduced the archived [Friedman](formal-v2/results/processed/formal_v2/formal_v2_friedman_tests.csv), [paired Wilcoxon](formal-v2/results/processed/formal_v2/formal_v2_within_group_wilcoxon.csv) and [cross-group](formal-v2/results/processed/formal_v2/formal_v2_cross_group_tests.csv) tables. With SciPy 1.17.0, three paired throughput comparisons produced different p-values. The measured throughput and latency values were unchanged.

For the original run instructions and archive layout, see the [Formal-v2 experiment directory](formal-v2/).

---

## Formal-v1

**Earlier study · 50 trials on VMware Workstation**

The first study asked how a second VM affects a benchmark VM under default host scheduling. Two Ubuntu VMs ran on an Intel Core i3-1005G1 laptop with Windows 10. One ran `sysbench` on a single vCPU while the other varied the load of two `stress-ng` workers. The study used ten matched blocks and the same five neighbor load targets later used in Formal-v2.

| Neighbor CPU load | Mean throughput (events/s) | Change vs baseline | Mean P95 latency (ms) | Throughput CV |
|---:|---:|---:|---:|---:|
| 0% | 2655.85 | — | 0.466 | 1.75% |
| 25% | 2535.40 | -4.54% | 0.531 | 3.74% |
| 50% | 2476.35 | -6.76% | 0.588 | 4.39% |
| 75% | 2399.01 | -9.67% | 0.643 | 5.01% |
| 100% | 2373.76 | -10.62% | 0.601 | 10.22% |

At the highest target, mean throughput fell **10.62%** from baseline and the throughput coefficient of variation rose from **1.75% to 10.22%**. Mean trial P95 was higher at 75% than at 100%. Formal-v2 revisited this pattern with explicit CPU placement and host telemetry. The two studies used different machines and scheduling policies, so the throughput figures do not establish a ranking of hypervisors.

[Experimental setup](docs/experimental-setup.md) · [Protocol](docs/formal-experiment-protocol.md) · [Full results](docs/formal-v1-results.md) · [Validation](docs/formal-v1-final-validation.md) · [Summary CSV](results/processed/formal_v1_summary.csv)

<details>
<summary>Formal-v1 figures, sensitivity checks and reproduction steps</summary>

### Figures

![Formal-v1 mean throughput by neighbor load](figures/formal_v1/throughput_vs_contention.svg)

![Formal-v1 P95 latency by neighbor load](figures/formal_v1/p95_latency_vs_contention.svg)

### Sensitivity checks

The primary analysis retained two low-throughput trials because their benchmark and contention logs passed validation. Excluding those two observations reduced the estimated throughput loss at the highest target from 10.62% to 8.03%.

![Formal-v1 sensitivity analysis with and without the two flagged trials](figures/formal_v1/sensitivity_throughput.svg)

### Reproduce the Formal-v1 analysis

The archive contains 50 benchmark logs and 40 paired contention logs. The ten idle baselines required no contention process. Run the following from the repository root in a separate Python environment.

```bash
python3 -m pip install -r requirements.txt
python3 analysis/analyze_formal_v1.py
```

Earlier checkpoints include the [first workflow check](docs/smoke-v1-validation.md), [warm-up and coverage checks](docs/smoke-v2-validation.md) and [validation of the first 25 trials](docs/formal-v1-session1-validation.md).

</details>

## Author

**[Haobo Su](https://github.com/HaoboSu)** · MSc in High Performance Computing, Trinity College Dublin

This project builds on my [MSc work on parallel numerical computing](https://github.com/HaoboSu/hpc-thesis-project), where I compared native and Docker execution of a three-dimensional Laplace solver using OpenMP and MPI. Here I study how neighboring workloads and CPU placement affect performance predictability.

Both studies use synthetic workloads. The repository contains no customer data or proprietary production configurations.
