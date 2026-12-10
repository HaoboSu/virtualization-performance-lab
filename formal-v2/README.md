# Formal-v2: Bare-Metal Multi-Tenant Virtualization Isolation Study (KVM vs. Docker on Linux 6.8 EEVDF)

**Author:** Haobo Su (`haobosu@outlook.com`)  
**Study Identifier:** `formal-v2` (Release Tag: `v2.0-ebmc6-formal`)  
**Preprint:** [`paper/formal_v2_academic_report.pdf`](paper/formal_v2_academic_report.pdf) | **LaTeX Source:** [`paper/main.tex`](paper/main.tex)

This artifact contains the pre-registered protocol, automation scripts, statistical tables, publication figures, and reproducible preprint source for a **200-trial bare-metal empirical study** evaluating noisy-neighbor CPU contention, tail-latency amplification, and core-pinning isolation across KVM virtual machines and Docker containers (`cgroups v2`) on dual-socket Intel Xeon hardware (Alibaba Cloud `ecs.ebmc6.26xlarge`, 104 vCPU, 192 GiB RAM, 2 NUMA nodes, Ubuntu 24.04 / Linux 6.8 EEVDF).

![Formal-v2 Bare-Metal 2x2 Main Results](paper/figures/fig1_formal_v2_main_2x2.png)

---

## Key Empirical Findings

1. **Physical Core Pinning Eliminates Contention at 0.60% Overhead:** Under 1-pCPU oversubscription (`kvm_shared`), throughput drops strictly monotonically by **-50.10%** (`1088.82 -> 543.29 eps`, Friedman $\chi^2 = 40.00$, Kendall's $W = 1.000$, $p < 10^{-6}$). Dedicated same-NUMA core pinning (`kvm_pin_same_numa`) eliminates throughput degradation ($\chi^2 = 6.77, p = 0.1483$) and locks P95 latency at **0.920 ms** across all 50 trials, with pure KVM compute virtualization overhead of only **0.60%** relative to 0% Docker baseline (`1099.49 eps`).
2. **Same-NUMA vs. Cross-NUMA Pinning:** For compute-bound workloads, `kvm_pin_cross_numa` matches `kvm_pin_same_numa` at an identical **0.920 ms** P95 latency across all 50 trials (Cliff's $\delta = 0.00, p_{\text{holm}} = 1.000$), with a tiny `-0.04%` to `-0.16%` throughput delta attributable to cross-socket QEMU emulator control-plane traffic.
3. **Containers Do Not Prevent Shared-Core Contention & Hide Guest `%steal`:** Under identical 1-pCPU contention, `docker_shared` degrades more steeply at 25%–50% load (`-6.14%` and `-5.34%` vs. KVM, $p_{\text{holm}} = 0.00089$), reaches worse P95 tail latency at 50%–75% load (peaking at **4.910 ms** vs. **4.803 ms**, $p_{\text{holm}} \le 0.00011$), and masks contention completely from guest `/proc/stat` (**0.00% steal** vs. **41.5%–50.1% steal** in KVM).
4. **75% Intermittent Load Out-Spikes 100% Continuous Saturation:** P95 tail latency peaks at **75% intermittent duty-cycle load** rather than 100% continuous saturation in both `kvm_shared` (`+21.72%`, paired Wilcoxon $p = 0.0039$) and `docker_shared` (`+26.22%`, $p = 0.0027$), driven by high-frequency wakeup preemption under Linux 6.8 EEVDF and independently replicated on a local Intel Core Ultra 5 135U E-core pilot testbed.

---

## Repository Structure

```text
formal-v2/
├── README.md                              # Overview, findings, and reproduction guide
├── docs/formal-v2-protocol.md             # Pre-registered experimental protocol
├── paper/
│   ├── formal_v2_academic_report.pdf      # Compiled 7-page academic preprint
│   ├── main.tex, references.bib, main.bbl # arXiv-ready two-column LaTeX source
│   └── figures/                           # Vector PDF & 300 DPI PNG figures (Fig 1 & Fig 2)
├── scripts/                               # Cloud bootstrap, orchestration, parsing & stats scripts
├── experiments/                           # 200-trial randomized complete block schedules (seeds 20261209–20261212)
└── results/
    ├── formal_v2_run_metadata.json        # Dual-NUMA Xeon host topology & run parameters
    ├── formal_v2_console.log              # Complete 3h 59m 10s zero-error execution log
    ├── processed/formal_v2/               # Formal 200-trial CSVs & non-parametric statistical tests
    └── pilot_5450/                        # Strictly isolated local pilot calibration summaries (Core Ultra 5 135U)
```

> **Raw Trial & Hardware Telemetry Archives (~1,716 files):** Full raw `sysbench`, `stress-ng`, `mpstat`, `perf`, `virsh domstats`, and `kvm:kvm_exit` logs (`formal-v2-ebmc6-complete.tar.gz` and `formal-v2-pilot-5450.tar.gz`) are hosted as assets on GitHub Release **`v2.0-ebmc6-formal`** to keep repository clones lightweight.

---

## Reproducing the Analysis or Full Experiment

### 1. Re-run Statistical Analysis from Processed CSVs
```bash
python3 scripts/stats_formal_v2.py --prefix formal_v2
```

### 2. Re-parse Raw Telemetry (after downloading the Release archive)
```bash
tar -xzf formal-v2-ebmc6-complete.tar.gz
python3 scripts/analyze_formal_v2.py --prefix formal_v2
python3 scripts/stats_formal_v2.py --prefix formal_v2
```

### 3. Execute Full 200-Trial Benchmark on Dual-Socket Bare-Metal Ubuntu 24.04
```bash
bash scripts/bootstrap_cloud.sh
python3 scripts/run_formal_v2.py --prefix formal_v2 --resume
```
