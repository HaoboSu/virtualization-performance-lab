# Formal-v2 Experiment Protocol

## 1. Objective & Research Questions

Formal-v2 extends Formal-v1 from single-host VMware Workstation experiments to bare-metal Linux KVM and Docker cgroups v2 isolation benchmarks on a dual-socket NUMA server (`ecs.ebmc6.26xlarge`). It investigates four questions under identical neighboring CPU workloads:

1. **RQ1 (CPU Oversubscription):** How does increasing neighboring CPU load (0%–100%) degrade Sysbench CPU throughput, P95 tail latency, and guest `%steal` when competing on a shared physical core (`kvm_shared`)?
2. **RQ2 (Core Pinning Isolation):** Does dedicated physical-core pinning within the same NUMA node (`kvm_pin_same_numa`) eliminate CPU contention degradation?
3. **RQ3 (Cross-NUMA Upper Bound):** Does cross-socket NUMA memory and CPU isolation (`kvm_pin_cross_numa`) eliminate any residual LLC or Turbo-frequency coupling observed in same-NUMA pinning?
4. **RQ4 (KVM vs. Container Isolation):** Under identical 1-pCPU oversubscription (`3 runnable threads / 1 pCPU`), how does Linux 6.8 EEVDF + cgroups v2 container scheduling (`docker_shared`) compare to KVM virtualization (`kvm_shared`) in tail latency and fairness?

## 2. Experiment Groups & Hardware Topology

| Group ID | Runtime | Benchmark Placement | Contention Placement | Shared Hardware Domain |
|---|---|---|---|---|
| `kvm_shared` | KVM / libvirt | 1 vCPU pinned to Node 0 `pCPU_A` | 2 vCPUs pinned to Node 0 `pCPU_A` | Same pCPU, L1/L2/L3, NUMA 0 RAM |
| `kvm_pin_same_numa` | KVM / libvirt | 1 vCPU pinned to Node 0 `pCPU_A` | 2 vCPUs pinned to Node 0 `pCPU_B, pCPU_C` | Same Socket LLC, NUMA 0 RAM, Power/Turbo |
| `kvm_pin_cross_numa` | KVM / libvirt | 1 vCPU pinned to Node 0 `pCPU_A` (strict Node 0 RAM) | 2 vCPUs pinned to Node 1 `pCPU_D, pCPU_E` (strict Node 1 RAM) | Host platform only (full CPU/LLC/RAM isolation) |
| `docker_shared` | Docker (cgroup v2) | `--cpuset-cpus=pCPU_A --cpus=1` | `--cpuset-cpus=pCPU_A --cpus=2` | Same pCPU, L1/L2/L3, host kernel EEVDF scheduler |

QEMU emulator threads and host telemetry collectors (`perf stat`, `mpstat`) are pinned to separate housekeeping/management physical cores outside the measured domain, avoiding CPU 0 interrupt noise and SMT sibling sharing on dual-socket servers.

## 3. Protocol Parameters & Alignment with Formal-v1

| Parameter | Formal-v2 Formal Setting | Alignment / Justification vs. Formal-v1 |
|---|---|---|
| Load conditions | 0%, 25%, 50%, 75%, 100% | Identical to Formal-v1 |
| Repetitions per cell | 10 per condition per group (200 total trials) | Identical per-group power (`n=10`), 4x groups |
| Benchmark workload | `sysbench cpu --threads=1` (prime limit 10000) | Identical to Formal-v1 |
| Warm-up / Measurement | 5 s warm-up + 30 s measurement | Identical to Formal-v1 |
| Contention workload | `stress-ng --cpu 2 --cpu-method int64` | Identical to Formal-v1 (`--temp-path /tmp` for non-root Docker) |
| Contention window | 65 s (10 s settle + 5 s warm-up + 30 s bench + 20 s tail) | Automated SSH orchestration eliminates manual switching buffer while preserving `>= 5 s` pre/post coverage margins |
| Inter-trial cooldown | 10 s after contention finishes | Identical to Formal-v1 |
| Shared contention domain | 1 dedicated physical core (`3 threads / 1 pCPU`) | Pilot testing (`smoke_v2_local`) showed 2-pCPU sharing left 0%–75% uncontended for single-thread Sysbench; 1-pCPU produces monotonic contention gradients |
| Randomization seeds | `20261209` (`kvm_shared`), `20261210` (`kvm_pin_same_numa`), `20261211` (`kvm_pin_cross_numa`), `20261212` (`docker_shared`) | Pre-registered blocked randomization; every block contains all 5 loads once |
| Host telemetry | `perf stat` (1 s CSV), `mpstat -P`, `virsh domstats`, Guest `/proc/stat` `%steal` | Added in Formal-v2 for causal mechanism attribution |

## 4. Pre-Experiment Controls & Validity Gates

1. Host CPU frequency governor locked to `performance`; `kernel.perf_event_paranoid=-1`, `kernel.kptr_restrict=0`, `kernel.sched_schedstats=1`.
2. Automated cold-boot NTP synchronization gate (`wait_vm_clock_sync`) ensures `clock_synchronized: yes` on every KVM and Docker trial.
3. No-overwrite protection on raw/contention logs; `--resume` skips only completed trials.
4. Automated post-run validation (`analyze_formal_v2.py`) enforces: `exit_status == 0`, `clock_synchronized == yes`, complete schedule match, and `pre_warmup_margin >= 5.0 s` & `post_bench_margin >= 5.0 s` on all non-zero load trials.

## 5. Pre-Registered Statistical Analysis Plan (`stats_formal_v2.py`)

* **Within-group load effect:** Blocked Friedman test across the five load levels (`0–100%`) with Kendall's $W$ effect size.
* **Within-group pairwise contrasts vs. baseline (0%):** Paired Wilcoxon signed-rank test (matched by `run_number`) with Holm-Bonferroni correction.
* **Cross-group isolation contrasts at each load level:** Two-sided Mann-Whitney U test with Holm-Bonferroni correction across the five load levels and Cliff's Delta effect size (`kvm_shared` vs. `kvm_pin_same_numa`, `kvm_shared` vs. `docker_shared`, `kvm_pin_same_numa` vs. `kvm_pin_cross_numa`).
* **Normalized telemetry reporting:** Host context switches normalized as counts per monitored physical core per second (`count / pCPU / sec`).
