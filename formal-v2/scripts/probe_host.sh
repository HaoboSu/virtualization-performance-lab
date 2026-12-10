#!/usr/bin/env bash
set -euo pipefail

echo "=== 1. OS & Kernel ==="
uname -sr
lsb_release -ds 2>/dev/null || grep PRETTY_NAME /etc/os-release

echo -e "\n=== 2. KVM & Virtualization ==="
ls -l /dev/kvm
kvm-ok || true
virsh list --all
virsh net-list --all

echo -e "\n=== 3. Docker ==="
docker version --format 'Docker Server: {{.Server.Version}}'

echo -e "\n=== 4. CPU & NUMA Topology ==="
lscpu | grep -E "Model name|Socket|Core|Thread|NUMA|Virtualization|L3"
numactl --hardware | head -n 6

echo -e "\n=== 5. CPU Frequency Governor ==="
if [ -f /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor ]; then
  cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor
  cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_available_governors
else
  echo "cpufreq interface not exposed"
fi

echo -e "\n=== 6. PMU Devices (Hybrid vs Homogeneous) ==="
ls /sys/bus/event_source/devices/ | grep -E "^cpu"

echo -e "\n=== 7. perf Hardware Counter Smoke Test (1s) ==="
perf stat -a -e cycles,instructions,LLC-loads,LLC-load-misses,context-switches,cpu-migrations -- sleep 1 2>&1
