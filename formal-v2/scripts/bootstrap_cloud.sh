#!/usr/bin/env bash
set -euo pipefail

SUDO=""
if [[ "${EUID:-$(id -u)}" -ne 0 ]]; then
    SUDO="sudo"
fi

echo "=== [1/5] Installing virtualization, Docker, PMU & analysis toolchain ==="
$SUDO apt-get update
$SUDO apt-get install -y \
    qemu-kvm libvirt-daemon-system libvirt-clients bridge-utils virtinst \
    cloud-image-utils cpu-checker docker.io \
    linux-tools-common linux-tools-generic "linux-tools-$(uname -r)" \
    sysstat numactl jq git curl python3-matplotlib python3-scipy tmux

if [[ -n "$SUDO" ]]; then
    $SUDO usermod -aG kvm,libvirt,docker "$USER"
fi
$SUDO systemctl enable --now libvirtd docker

echo "=== [2/5] Configuring perf, schedstats & CPU performance governor ==="
cat <<'SYSCTL' > /tmp/99-formal-v2-perf.conf
kernel.perf_event_paranoid = -1
kernel.kptr_restrict = 0
kernel.sched_schedstats = 1
SYSCTL
$SUDO mv /tmp/99-formal-v2-perf.conf /etc/sysctl.d/99-formal-v2-perf.conf
$SUDO chown root:root /etc/sysctl.d/99-formal-v2-perf.conf
$SUDO sysctl --system

$SUDO sh -c 'for f in /sys/devices/system/cpu/cpu*/cpufreq/scaling_governor; do [ -f "$f" ] && echo performance > "$f"; done'

echo "=== [3/5] Running host hardware & PMU probe ==="
chmod +x "$HOME/formal-v2/scripts/"*.sh "$HOME/formal-v2/scripts/"*.py
"$HOME/formal-v2/scripts/probe_host.sh"

echo "=== [4/5] Building Ubuntu 24.04 Docker workload image (Tsinghua mirror) ==="
TAR_URL="$(python3 - <<'PY'
import re
import urllib.request

base = "https://mirrors.tuna.tsinghua.edu.cn/ubuntu-cdimage/ubuntu-base/releases/24.04/release/"
html = urllib.request.urlopen(base, timeout=30).read().decode("utf-8", errors="ignore")
matches = sorted(set(re.findall(r"ubuntu-base-24\.04(?:\.[0-9]+)?-base-amd64\.tar\.gz", html)))
if not matches:
    raise SystemExit("ERROR: Could not locate ubuntu-base tarball on Tsinghua mirror.")
print(base + matches[-1])
PY
)"
echo "Downloading: $TAR_URL"
curl -fL -o /tmp/ubuntu-base-24.04.tar.gz "$TAR_URL"
$SUDO docker import --change 'CMD ["/bin/bash"]' /tmp/ubuntu-base-24.04.tar.gz ubuntu:24.04
rm -f /tmp/ubuntu-base-24.04.tar.gz
$SUDO docker build --pull=false -t formal-v2-workload:24.04 "$HOME/formal-v2/docker"
$SUDO docker run --rm formal-v2-workload:24.04 bash -c "sysbench --version && stress-ng --version"

echo "=== [5/5] Creating KVM guests (benchmark-vm & contention-vm) ==="
if [[ -n "$SUDO" ]]; then
    sg libvirt -c "$HOME/formal-v2/scripts/setup_guests.sh"
else
    "$HOME/formal-v2/scripts/setup_guests.sh"
fi

echo -e "\n=== Cloud Bootstrap Finished ==="
echo "Host NTP synchronized: $(timedatectl show --property=NTPSynchronized --value 2>/dev/null || echo unknown)"
if [[ -n "$SUDO" ]]; then
    echo "NOTE: Re-login (or run: exec su -l $USER) so kvm/libvirt/docker groups take effect before running run_formal_v2.py."
fi
