#!/usr/bin/env python3
"""Dual-mode (local-5450 / aliyun-ebmc6) orchestrator for formal-v2 experiments."""

from __future__ import annotations

import argparse
import csv
import json
import os
import signal
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

BASE_DIR = Path.home() / "formal-v2"
SCRIPTS_DIR = BASE_DIR / "scripts"
EXPERIMENTS_DIR = BASE_DIR / "experiments"
RESULTS_DIR = BASE_DIR / "results"
SSH_KEY = Path.home() / ".ssh" / "formal_v2_ed25519"
DOCKER_IMAGE = "formal-v2-workload:24.04"
VM_USER = "lab"
BENCH_VM = "benchmark-vm"
CONT_VM = "contention-vm"
ALL_GROUPS = ["kvm_shared", "kvm_pin_same_numa", "kvm_pin_cross_numa", "docker_shared"]


def run_cmd(cmd: list[str], check: bool = True, capture: bool = True) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(
            cmd,
            check=check,
            text=True,
            stdout=subprocess.PIPE if capture else None,
            stderr=subprocess.PIPE if capture else None,
        )
    except subprocess.CalledProcessError as exc:
        if exc.stdout:
            print(f"[CMD STDOUT]\n{exc.stdout}", file=sys.stderr)
        if exc.stderr:
            print(f"[CMD STDERR]\n{exc.stderr}", file=sys.stderr)
        raise


def csv_cpus(cpus: list[int]) -> str:
    return ",".join(str(c) for c in cpus)


def detect_topology(profile: str) -> dict:
    """Detect physical core topology cleanly for hybrid laptop (5450) or dual-NUMA server (ebmc6)."""
    res = run_cmd(["lscpu", "-e=CPU,CORE,SOCKET,NODE,MAXMHZ"])
    rows = []
    for line in res.stdout.splitlines()[1:]:
        parts = line.split()
        if len(parts) < 4:
            continue
        cpu = int(parts[0])
        core = int(parts[1])
        socket = int(parts[2])
        node = int(parts[3])
        try:
            maxmhz = float(parts[4]) if len(parts) >= 5 else 0.0
        except ValueError:
            maxmhz = 0.0
        rows.append({"cpu": cpu, "core": core, "socket": socket, "node": node, "maxmhz": maxmhz})

    nodes = sorted({r["node"] for r in rows})
    mhz_tiers = sorted({round(r["maxmhz"]) for r in rows if r["maxmhz"] > 0})
    is_hybrid = len(nodes) == 1 and len(mhz_tiers) > 1

    if profile == "auto":
        resolved_profile = "local-5450" if is_hybrid else "server-homogeneous"
    else:
        resolved_profile = profile

    if resolved_profile == "local-5450":
        # Pick the largest homogeneous physical core tier (on 5450: 8 E-cores CPUs 4..11 at 3600 MHz)
        by_mhz: dict[int, list[dict]] = {}
        for r in rows:
            by_mhz.setdefault(round(r["maxmhz"]), []).append(r)
        best_tier = max(by_mhz.values(), key=lambda grp: len({x["core"] for x in grp}))
        seen_cores: set[tuple[int, int]] = set()
        homog_cpus: list[int] = []
        for r in sorted(best_tier, key=lambda x: x["cpu"]):
            key = (r["socket"], r["core"])
            if key not in seen_cores:
                seen_cores.add(key)
                homog_cpus.append(r["cpu"])

        if len(homog_cpus) < 5:
            raise RuntimeError(f"Insufficient homogeneous cores detected: {homog_cpus}")

        shared_cpus = [homog_cpus[0]]       # e.g. [4] (1 shared pCPU)
        pin_same_bench = [homog_cpus[0]]    # e.g. [4]
        pin_same_cont = homog_cpus[1:3]     # e.g. [5, 6]
        emulator_cpus = homog_cpus[4:6] if len(homog_cpus) >= 6 else [homog_cpus[-1]]
        used = set(shared_cpus + pin_same_bench + pin_same_cont + emulator_cpus)
        other_cpus = [r["cpu"] for r in sorted(rows, key=lambda x: x["cpu"]) if r["cpu"] not in used]
        mgmt_cpus = other_cpus[-2:] if len(other_cpus) >= 2 else other_cpus[-1:]

        return {
            "profile": "local-5450",
            "num_nodes": len(nodes),
            "nodes": nodes,
            "shared_cpus": shared_cpus,
            "pin_same_bench": pin_same_bench,
            "pin_same_cont": pin_same_cont,
            "pin_cross_bench": None,
            "pin_cross_cont": None,
            "emulator_cpus": emulator_cpus,
            "mgmt_cpus": mgmt_cpus,
        }

    # Homogeneous / Multi-NUMA server (e.g. Aliyun ecs.ebmc6.26xlarge)
    node_phys_cpus: dict[int, list[int]] = {}
    for n in nodes:
        seen_cores = set()
        phys = []
        for r in sorted([x for x in rows if x["node"] == n], key=lambda x: x["cpu"]):
            key = (r["socket"], r["core"])
            if key not in seen_cores:
                seen_cores.add(key)
                phys.append(r["cpu"])
        node_phys_cpus[n] = phys

    n0 = node_phys_cpus[nodes[0]]
    if len(n0) < 6:
        raise RuntimeError(f"Node {nodes[0]} has fewer than 6 physical cores: {n0}")

    # Skip index 0 on Node 0 (IRQ0 / housekeeping heavy) when plenty of cores exist
    start = 1 if len(n0) >= 8 else 0
    shared_cpus = [n0[start]]
    pin_same_bench = [n0[start]]
    pin_same_cont = n0[start + 1 : start + 3]
    emulator_cpus = n0[-4:-2]
    mgmt_cpus = n0[-2:]

    pin_cross_bench = None
    pin_cross_cont = None
    if len(nodes) >= 2 and len(node_phys_cpus[nodes[1]]) >= 3:
        n1 = node_phys_cpus[nodes[1]]
        n1_start = 1 if len(n1) >= 4 else 0
        pin_cross_bench = [n0[start]]
        pin_cross_cont = n1[n1_start : n1_start + 2]

    return {
        "profile": resolved_profile,
        "num_nodes": len(nodes),
        "nodes": nodes,
        "shared_cpus": shared_cpus,
        "pin_same_bench": pin_same_bench,
        "pin_same_cont": pin_same_cont,
        "pin_cross_bench": pin_cross_bench,
        "pin_cross_cont": pin_cross_cont,
        "emulator_cpus": emulator_cpus,
        "mgmt_cpus": mgmt_cpus,
    }


def host_clock_sync() -> str:
    res = run_cmd(["timedatectl", "show", "--property=NTPSynchronized", "--value"], check=False)
    val = res.stdout.strip()
    return val if val else "unknown"


def check_governor() -> None:
    gov_path = Path("/sys/devices/system/cpu/cpu0/cpufreq/scaling_governor")
    if gov_path.exists():
        gov = gov_path.read_text(encoding="utf-8").strip()
        if gov != "performance":
            print(
                f"[WARN] CPU governor is '{gov}' (recommended: 'performance'). "
                "Lock with: echo performance | sudo tee /sys/devices/system/cpu/cpu*/cpufreq/scaling_governor"
            )
    schedstat = Path("/proc/sys/kernel/sched_schedstats")
    if schedstat.exists() and schedstat.read_text(encoding="utf-8").strip() != "1":
        print("[WARN] kernel.sched_schedstats != 1; virsh vcpu.wait may report 0. Enable with: sudo sysctl -w kernel.sched_schedstats=1")


def vm_state(name: str) -> str:
    return run_cmd(["virsh", "domstate", name]).stdout.strip().lower()


def vm_ip(name: str, timeout: int = 60) -> str:
    deadline = time.time() + timeout
    while time.time() < deadline:
        res = run_cmd(["virsh", "domifaddr", name], check=False)
        for line in res.stdout.splitlines():
            if "ipv4" in line:
                return line.split()[3].split("/")[0]
        time.sleep(2)
    raise RuntimeError(f"Timed out waiting for DHCP IP on {name}")


def ssh_base(ip: str) -> list[str]:
    return [
        "ssh",
        "-i", str(SSH_KEY),
        "-o", "StrictHostKeyChecking=no",
        "-o", "UserKnownHostsFile=/dev/null",
        "-o", "BatchMode=yes",
        "-o", "ConnectTimeout=5",
        f"{VM_USER}@{ip}",
    ]


def wait_vm_ssh(name: str, timeout: int = 90) -> str:
    ip = vm_ip(name, timeout=timeout)
    deadline = time.time() + timeout
    while time.time() < deadline:
        res = run_cmd(ssh_base(ip) + ["true"], check=False)
        if res.returncode == 0:
            return ip
        time.sleep(2)
    raise RuntimeError(f"Timed out waiting for SSH on {name} ({ip})")


def ensure_vms_shutoff() -> None:
    for vm in (BENCH_VM, CONT_VM):
        if "running" in vm_state(vm):
            print(f">>> Shutting down {vm}...")
            run_cmd(["virsh", "shutdown", vm], check=False)
            deadline = time.time() + 45
            while time.time() < deadline:
                if "shut off" in vm_state(vm):
                    break
                time.sleep(2)
            if "shut off" not in vm_state(vm):
                run_cmd(["virsh", "destroy", vm], check=False)


def wait_vm_clock_sync(name: str, ip: str, timeout: int = 90) -> None:
    deadline = time.time() + timeout
    restarted = False
    while time.time() < deadline:
        res = run_cmd(
            ssh_base(ip) + ["timedatectl show --property=NTPSynchronized --value"],
            check=False,
        )
        if res.stdout.strip() == "yes":
            print(f">>> {name} clock synchronized.")
            return
        if not restarted and (deadline - time.time()) < (timeout - 20):
            run_cmd(ssh_base(ip) + ["sudo systemctl restart systemd-timesyncd"], check=False)
            restarted = True
        time.sleep(2)
    raise RuntimeError(f"Timed out waiting for NTP clock sync on {name} ({ip})")


def ensure_vms_running_and_synced() -> tuple[str, str]:
    ips = {}
    for vm in (BENCH_VM, CONT_VM):
        if "running" not in vm_state(vm):
            print(f">>> Starting {vm}...")
            run_cmd(["virsh", "start", vm])
        ips[vm] = wait_vm_ssh(vm)
        wait_vm_clock_sync(vm, ips[vm])

    # Sync v2 scripts into VMs
    for vm, script in ((BENCH_VM, "run_benchmark_v2.sh"), (CONT_VM, "run_contention_v2.sh")):
        ip = ips[vm]
        run_cmd(ssh_base(ip) + ["mkdir -p ~/vpl/scripts ~/vpl/results"])
        run_cmd([
            "scp",
            "-i", str(SSH_KEY),
            "-o", "StrictHostKeyChecking=no",
            "-o", "UserKnownHostsFile=/dev/null",
            str(SCRIPTS_DIR / script),
            f"{VM_USER}@{ip}:~/vpl/scripts/{script}",
        ])
        run_cmd(ssh_base(ip) + [f"chmod +x ~/vpl/scripts/{script}"])
    return ips[BENCH_VM], ips[CONT_VM]


def configure_kvm_group(group: str, topo: dict) -> tuple[str, str, list[int], str, str]:
    """Configure NUMA memory policy (if multi-NUMA) and vCPU/emulator pinning for a KVM group."""
    if group == "kvm_shared":
        b_cpus = topo["shared_cpus"]
        c_cpus = topo["shared_cpus"]
        b_node, c_node = topo["nodes"][0], topo["nodes"][0]
        monitor_cpus = topo["shared_cpus"]
    elif group == "kvm_pin_same_numa":
        b_cpus = topo["pin_same_bench"]
        c_cpus = topo["pin_same_cont"]
        b_node, c_node = topo["nodes"][0], topo["nodes"][0]
        monitor_cpus = sorted(set(b_cpus + c_cpus))
    elif group == "kvm_pin_cross_numa":
        b_cpus = topo["pin_cross_bench"]
        c_cpus = topo["pin_cross_cont"]
        b_node, c_node = topo["nodes"][0], topo["nodes"][1]
        monitor_cpus = sorted(set(b_cpus + c_cpus))
    else:
        raise ValueError(f"Unsupported KVM group: {group}")

    # On multi-NUMA servers, reboot cleanly with strict numatune so guest RAM lives strictly on target node
    if topo["num_nodes"] >= 2:
        ensure_vms_shutoff()
        run_cmd(["virsh", "numatune", BENCH_VM, "--mode", "strict", "--nodeset", str(b_node), "--config"])
        run_cmd(["virsh", "numatune", CONT_VM, "--mode", "strict", "--nodeset", str(c_node), "--config"])

    b_ip, c_ip = ensure_vms_running_and_synced()

    # Pin vCPUs and QEMU emulator threads
    emu_csv = csv_cpus(topo["emulator_cpus"])
    run_cmd(["virsh", "vcpupin", BENCH_VM, "0", csv_cpus(b_cpus), "--live"])
    if group == "kvm_shared":
        run_cmd(["virsh", "vcpupin", CONT_VM, "0", csv_cpus(c_cpus), "--live"])
        run_cmd(["virsh", "vcpupin", CONT_VM, "1", csv_cpus(c_cpus), "--live"])
    else:
        run_cmd(["virsh", "vcpupin", CONT_VM, "0", str(c_cpus[0]), "--live"])
        run_cmd(["virsh", "vcpupin", CONT_VM, "1", str(c_cpus[1]), "--live"])

    run_cmd(["virsh", "emulatorpin", BENCH_VM, emu_csv, "--live"])
    run_cmd(["virsh", "emulatorpin", CONT_VM, emu_csv, "--live"])

    print(
        f">>> Configured {group}: {BENCH_VM} vCPU0={csv_cpus(b_cpus)} (node {b_node}), "
        f"{CONT_VM} vCPU0-1={csv_cpus(c_cpus)} (node {c_node}), emulator={emu_csv}"
    )
    return b_ip, c_ip, monitor_cpus, csv_cpus(b_cpus), csv_cpus(c_cpus)


class StreamMonitor:
    """Reads subprocess stdout/stderr continuously to prevent pipe deadlock and detect trigger lines."""

    def __init__(self, proc: subprocess.Popen, trigger_prefix: str = "started_at:"):
        self.proc = proc
        self.trigger_prefix = trigger_prefix
        self.triggered = threading.Event()
        self.lines: list[str] = []
        self._thread = threading.Thread(target=self._pump, daemon=True)
        self._thread.start()

    def _pump(self) -> None:
        assert self.proc.stdout is not None
        for line in self.proc.stdout:
            self.lines.append(line)
            if line.startswith(self.trigger_prefix):
                self.triggered.set()

    def wait_trigger(self, timeout: float = 30.0) -> bool:
        return self.triggered.wait(timeout=timeout)

    def join(self) -> None:
        self._thread.join(timeout=10)


class HostTelemetry:
    """Runs perf stat (1s CSV) + mpstat on isolated management CPUs and captures KVM domstats."""

    def __init__(self, out_dir: Path, prefix: str, mgmt_cpus: list[int], monitor_cpus: list[int], is_kvm: bool):
        self.out_dir = out_dir
        self.prefix = prefix
        self.mgmt_csv = csv_cpus(mgmt_cpus)
        self.mon_csv = csv_cpus(monitor_cpus)
        self.is_kvm = is_kvm
        self.perf_proc: subprocess.Popen | None = None
        self.mpstat_proc: subprocess.Popen | None = None
        self.mpstat_fh = None
        self.kvm_exit_proc = None

    def start(self) -> None:
        self.out_dir.mkdir(parents=True, exist_ok=True)
        if self.is_kvm:
            res = run_cmd(["virsh", "domstats", BENCH_VM, CONT_VM, "--cpu-total", "--vcpu"], check=False)
            (self.out_dir / f"{self.prefix}_domstats_before.txt").write_text(res.stdout, encoding="utf-8")

        perf_out = self.out_dir / f"{self.prefix}_perf.csv"
        perf_cmd = [
            "taskset", "-c", self.mgmt_csv,
            "perf", "stat",
            "-C", self.mon_csv,
            "-I", "1000",
            "-x,",
            "-e", "cycles,instructions,LLC-loads,LLC-load-misses,context-switches,cpu-migrations",
            "-o", str(perf_out),
            "--", "sleep", "3600",
        ]
        self.perf_proc = subprocess.Popen(
            perf_cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )

        self.mpstat_fh = (self.out_dir / f"{self.prefix}_mpstat.txt").open("w", encoding="utf-8")
        mpstat_cmd = ["taskset", "-c", self.mgmt_csv, "mpstat", "-P", self.mon_csv, "1"]
        self.mpstat_proc = subprocess.Popen(
            mpstat_cmd,
            stdout=self.mpstat_fh,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        if self.is_kvm:
            exit_out = self.out_dir / f"{self.prefix}_kvm_exits.csv"
            exit_cmd = [
                "sudo", "-n", "taskset", "-c", self.mgmt_csv,
                "perf", "stat", "-a", "-e", "kvm:kvm_exit", "-x,",
                "-o", str(exit_out), "--", "sleep", "3600",
            ]
            self.kvm_exit_proc = subprocess.Popen(
                exit_cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )

    def stop(self) -> None:
        for proc in (self.perf_proc, self.mpstat_proc):
            if proc and proc.poll() is None:
                try:
                    os.killpg(proc.pid, signal.SIGINT)
                    proc.wait(timeout=5)
                except Exception:
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except Exception:
                        pass
        if self.kvm_exit_proc and self.kvm_exit_proc.poll() is None:
            subprocess.run(["sudo", "-n", "kill", "-INT", "--", f"-{self.kvm_exit_proc.pid}"], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                self.kvm_exit_proc.wait(timeout=5)
            except Exception:
                subprocess.run(["sudo", "-n", "kill", "-KILL", "--", f"-{self.kvm_exit_proc.pid}"], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if self.mpstat_fh:
            self.mpstat_fh.close()
        if self.is_kvm:
            res = run_cmd(["virsh", "domstats", BENCH_VM, CONT_VM, "--cpu-total", "--vcpu"], check=False)
            (self.out_dir / f"{self.prefix}_domstats_after.txt").write_text(res.stdout, encoding="utf-8")


def pull_vm_file(ip: str, remote_path: str, local_path: Path) -> None:
    local_path.parent.mkdir(parents=True, exist_ok=True)
    run_cmd([
        "scp",
        "-i", str(SSH_KEY),
        "-o", "StrictHostKeyChecking=no",
        "-o", "UserKnownHostsFile=/dev/null",
        f"{VM_USER}@{ip}:{remote_path}",
        str(local_path),
    ])


def run_trial_kvm(
    study_name: str,
    group: str,
    load: int,
    run_num: int,
    b_ip: str,
    c_ip: str,
    b_cpus_csv: str,
    c_cpus_csv: str,
    monitor_cpus: list[int],
    topo: dict,
    args: argparse.Namespace,
) -> None:
    cond = "baseline" if load == 0 else f"contention_{load}"
    raw_local = RESULTS_DIR / "raw" / study_name / f"{cond}_run_{run_num}.txt"
    cont_local = RESULTS_DIR / "contention" / study_name / f"contention_{load}_run_{run_num}.txt"
    tel_dir = RESULTS_DIR / "telemetry" / study_name

    if raw_local.exists():
        if args.resume:
            print(f"  [SKIP] {study_name} {cond} run {run_num} already exists.")
            return
        raise RuntimeError(f"Refusing to overwrite {raw_local} (pass --resume to skip existing).")

    # Verify contention-vm is idle before starting
    idle_chk = run_cmd(ssh_base(c_ip) + ["pgrep -a stress-ng || true"])
    if idle_chk.stdout.strip():
        raise RuntimeError(f"Found lingering stress-ng on {CONT_VM}: {idle_chk.stdout.strip()}")

    cont_proc = None
    monitor = None
    if load > 0:
        cont_env = (
            f"CONTENTION_DURATION_SECONDS={args.contention_duration} "
            f"CPU_WORKERS=2 "
            f"COLLECTION_PROTOCOL={args.protocol} "
            f"EXPERIMENT_GROUP={group} "
            f"ISOLATION_MODE={group} "
            f"PINNED_CPUS='{c_cpus_csv}' "
            f"OUTPUT_ROOT=/home/{VM_USER}/vpl"
        )
        cont_cmd = ssh_base(c_ip) + [f"{cont_env} ~/vpl/scripts/run_contention_v2.sh {load} {run_num} {study_name}"]
        cont_proc = subprocess.Popen(cont_cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        monitor = StreamMonitor(cont_proc, trigger_prefix="started_at:")
        if not monitor.wait_trigger(timeout=30.0):
            raise RuntimeError(f"Contention did not emit started_at: {''.join(monitor.lines[-10:])}")
        time.sleep(args.settle)
        if cont_proc.poll() is not None:
            monitor.join()
            raise RuntimeError(f"Contention exited early (rc={cont_proc.returncode}): {''.join(monitor.lines[-15:])}")

    tel = HostTelemetry(tel_dir, f"{cond}_run_{run_num}", topo["mgmt_cpus"], monitor_cpus, is_kvm=True)
    tel.start()
    try:
        bench_env = (
            f"DURATION_SECONDS={args.benchmark_duration} "
            f"SYSBENCH_THREADS=1 "
            f"WARMUP_SECONDS={args.warmup} "
            f"COLLECTION_PROTOCOL={args.protocol} "
            f"EXPERIMENT_GROUP={group} "
            f"ISOLATION_MODE={group} "
            f"PINNED_CPUS='{b_cpus_csv}' "
            f"OUTPUT_ROOT=/home/{VM_USER}/vpl"
        )
        bench_cmd = ssh_base(b_ip) + [f"{bench_env} ~/vpl/scripts/run_benchmark_v2.sh {load} {run_num} {study_name}"]
        res = run_cmd(bench_cmd)
        if "exit_status: 0" not in res.stdout:
            raise RuntimeError(f"Benchmark missing exit_status: 0\n{res.stdout}")
    finally:
        tel.stop()

    if cont_proc is not None and monitor is not None:
        rc = cont_proc.wait(timeout=args.contention_duration + 60)
        monitor.join()
        if rc != 0:
            raise RuntimeError(f"Contention exited with rc={rc}\n{''.join(monitor.lines[-15:])}")
        pull_vm_file(c_ip, f"~/vpl/results/contention/{study_name}/contention_{load}_run_{run_num}.txt", cont_local)

    pull_vm_file(b_ip, f"~/vpl/results/raw/{study_name}/{cond}_run_{run_num}.txt", raw_local)


def run_trial_docker(
    study_name: str,
    group: str,
    load: int,
    run_num: int,
    topo: dict,
    args: argparse.Namespace,
) -> None:
    cond = "baseline" if load == 0 else f"contention_{load}"
    raw_local = RESULTS_DIR / "raw" / study_name / f"{cond}_run_{run_num}.txt"
    tel_dir = RESULTS_DIR / "telemetry" / study_name
    shared_csv = csv_cpus(topo["shared_cpus"])
    uid_gid = f"{os.getuid()}:{os.getgid()}"
    clk_sync = host_clock_sync()

    if raw_local.exists():
        if args.resume:
            print(f"  [SKIP] {study_name} {cond} run {run_num} already exists.")
            return
        raise RuntimeError(f"Refusing to overwrite {raw_local} (pass --resume to skip existing).")

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    # Remove any stale containers
    run_cmd(["docker", "rm", "-f", "formal-v2-contention", "formal-v2-benchmark"], check=False)

    cont_proc = None
    monitor = None
    if load > 0:
        cont_cmd = [
            "docker", "run", "--rm",
            "--name", "formal-v2-contention",
            "--user", uid_gid,
            f"--cpuset-cpus={shared_csv}",
            "--cpus=2",
            "--memory=2g",
            "-e", f"CONTENTION_DURATION_SECONDS={args.contention_duration}",
            "-e", "CPU_WORKERS=2",
            "-e", f"COLLECTION_PROTOCOL={args.protocol}",
            "-e", f"EXPERIMENT_GROUP={group}",
            "-e", "ISOLATION_MODE=docker_cgroups_shared",
            "-e", f"PINNED_CPUS={shared_csv}",
            "-e", f"HOST_CLOCK_SYNCHRONIZED={clk_sync}",
            "-e", "OUTPUT_ROOT=/vpl",
            "-v", f"{SCRIPTS_DIR}:/vpl/scripts:ro",
            "-v", f"{RESULTS_DIR}:/vpl/results",
            DOCKER_IMAGE,
            "bash", "/vpl/scripts/run_contention_v2.sh", str(load), str(run_num), study_name,
        ]
        cont_proc = subprocess.Popen(cont_cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        monitor = StreamMonitor(cont_proc, trigger_prefix="started_at:")
        if not monitor.wait_trigger(timeout=30.0):
            raise RuntimeError(f"Docker contention did not emit started_at: {''.join(monitor.lines[-10:])}")
        time.sleep(args.settle)
        if cont_proc.poll() is not None:
            monitor.join()
            raise RuntimeError(f"Contention exited early (rc={cont_proc.returncode}): {''.join(monitor.lines[-15:])}")

    tel = HostTelemetry(tel_dir, f"{cond}_run_{run_num}", topo["mgmt_cpus"], topo["shared_cpus"], is_kvm=False)
    tel.start()
    try:
        bench_cmd = [
            "docker", "run", "--rm",
            "--name", "formal-v2-benchmark",
            "--user", uid_gid,
            f"--cpuset-cpus={shared_csv}",
            "--cpus=1",
            "--memory=2g",
            "-e", f"DURATION_SECONDS={args.benchmark_duration}",
            "-e", "SYSBENCH_THREADS=1",
            "-e", f"WARMUP_SECONDS={args.warmup}",
            "-e", f"COLLECTION_PROTOCOL={args.protocol}",
            "-e", f"EXPERIMENT_GROUP={group}",
            "-e", "ISOLATION_MODE=docker_cgroups_shared",
            "-e", f"PINNED_CPUS={shared_csv}",
            "-e", f"HOST_CLOCK_SYNCHRONIZED={clk_sync}",
            "-e", "OUTPUT_ROOT=/vpl",
            "-v", f"{SCRIPTS_DIR}:/vpl/scripts:ro",
            "-v", f"{RESULTS_DIR}:/vpl/results",
            DOCKER_IMAGE,
            "bash", "/vpl/scripts/run_benchmark_v2.sh", str(load), str(run_num), study_name,
        ]
        res = run_cmd(bench_cmd)
        if "exit_status: 0" not in res.stdout:
            raise RuntimeError(f"Docker benchmark missing exit_status: 0\n{res.stdout}")
    finally:
        tel.stop()

    if cont_proc is not None and monitor is not None:
        rc = cont_proc.wait(timeout=args.contention_duration + 60)
        monitor.join()
        if rc != 0:
            raise RuntimeError(f"Docker contention exited with rc={rc}\n{''.join(monitor.lines[-15:])}")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run formal-v2 virtualization contention experiments.")
    parser.add_argument("--profile", choices=("auto", "local-5450", "server-homogeneous"), default="auto")
    parser.add_argument("--prefix", default="formal_v2", help="Study prefix (e.g. smoke_v2 or formal_v2).")
    parser.add_argument("--groups", nargs="+", default=ALL_GROUPS, choices=ALL_GROUPS)
    parser.add_argument("--repetitions", type=int, default=10)
    parser.add_argument("--base-seed", type=int, default=20261209)
    parser.add_argument("--benchmark-duration", type=int, default=30)
    parser.add_argument("--warmup", type=int, default=5)
    parser.add_argument("--contention-duration", type=int, default=65)
    parser.add_argument("--settle", type=int, default=10)
    parser.add_argument("--cooldown", type=int, default=10)
    parser.add_argument("--protocol", default="cpu_fixed_v2")
    parser.add_argument("--resume", action="store_true", help="Skip trials whose raw output file already exists.")
    parser.add_argument("--smoke", action="store_true", help="Quick end-to-end validation (1 rep, 10s bench / 28s cont).")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if args.smoke:
        if args.prefix == "formal_v2":
            args.prefix = "smoke_v2_local"
        args.repetitions = 1
        args.benchmark_duration = 10
        args.warmup = 2
        args.contention_duration = 28
        args.settle = 5
        args.cooldown = 3
        args.protocol = "cpu_fixed_v2_smoke"

    check_governor()
    topo = detect_topology(args.profile)
    print("=== Detected Topology & Pinning Plan ===")
    print(json.dumps(topo, indent=2))

    # Generate schedules
    run_cmd([
        sys.executable, str(SCRIPTS_DIR / "generate_v2_schedule.py"),
        "--repetitions", str(args.repetitions),
        "--base-seed", str(args.base_seed),
        "--prefix", args.prefix,
        "--groups", *args.groups,
    ], capture=False)

    # Save topology snapshot for reproducibility
    meta_path = RESULTS_DIR / f"{args.prefix}_run_metadata.json"
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    meta_path.write_text(json.dumps({
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "args": vars(args),
        "topology": topo,
        "host_clock_sync": host_clock_sync(),
    }, indent=2), encoding="utf-8")

    for group in args.groups:
        if group == "kvm_pin_cross_numa" and topo["pin_cross_cont"] is None:
            print(f"\n[SKIP GROUP] {group}: host has {topo['num_nodes']} NUMA node(s); runs automatically on dual-NUMA server.")
            continue

        study_name = f"{args.prefix}_{group}"
        sched_path = EXPERIMENTS_DIR / f"{args.prefix}_{group}_schedule.csv"
        with sched_path.open("r", encoding="utf-8") as fh:
            trials = list(csv.DictReader(fh))

        print(f"\n================ GROUP: {group} ({len(trials)} trials) ================")
        if group.startswith("kvm_"):
            b_ip, c_ip, monitor_cpus, b_csv, c_csv = configure_kvm_group(group, topo)
            for t in trials:
                load = int(t["load_percent"])
                run_num = int(t["run_number"])
                seq = int(t["sequence"])
                print(f"[{group}] Trial {seq}/{len(trials)}: load={load}%, run={run_num}")
                run_trial_kvm(study_name, group, load, run_num, b_ip, c_ip, b_csv, c_csv, monitor_cpus, topo, args)
                time.sleep(args.cooldown)
        else:
            ensure_vms_shutoff()
            for t in trials:
                load = int(t["load_percent"])
                run_num = int(t["run_number"])
                seq = int(t["sequence"])
                print(f"[{group}] Trial {seq}/{len(trials)}: load={load}%, run={run_num}")
                run_trial_docker(study_name, group, load, run_num, topo, args)
                time.sleep(args.cooldown)

    print("\n=== ALL REQUESTED GROUPS COMPLETED SUCCESSFULLY ===")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
