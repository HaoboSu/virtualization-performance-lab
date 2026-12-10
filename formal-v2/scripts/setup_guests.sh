#!/usr/bin/env bash
set -euo pipefail

IMG_DIR="/var/lib/libvirt/images/formal-v2"
BASE_IMG="$IMG_DIR/ubuntu-24.04-cloudimg-amd64.img"
KEY_PATH="$HOME/.ssh/formal_v2_ed25519"
CLOUD_IMG_URLS=(
  "https://mirrors.tuna.tsinghua.edu.cn/ubuntu-cloud-images/noble/current/noble-server-cloudimg-amd64.img"
  "https://mirrors.ustc.edu.cn/ubuntu-cloud-images/noble/current/noble-server-cloudimg-amd64.img"
)

sudo mkdir -p "$IMG_DIR"
mkdir -p "$HOME/.ssh" "$HOME/formal-v2/cloud-init"
chmod 700 "$HOME/.ssh"

if [[ ! -f "$KEY_PATH" ]]; then
  ssh-keygen -t ed25519 -N "" -f "$KEY_PATH" -C "formal-v2-orchestrator"
fi
PUB_KEY="$(cat "${KEY_PATH}.pub")"

if [[ ! -f "$BASE_IMG" ]]; then
  echo ">>> Downloading Ubuntu 24.04 Cloud Image..."
  downloaded=0
  for url in "${CLOUD_IMG_URLS[@]}"; do
    if sudo curl -fL --retry 3 -o "${BASE_IMG}.tmp" "$url"; then
      sudo mv "${BASE_IMG}.tmp" "$BASE_IMG"
      downloaded=1
      break
    fi
  done
  if [[ "$downloaded" -ne 1 ]]; then
    echo "ERROR: Failed to download Ubuntu cloud image from all mirrors." >&2
    exit 1
  fi
fi

create_vm() {
  local name="$1"
  local vcpus="$2"
  local mem_mb="$3"
  local pkg="$4"

  if virsh dominfo "$name" >/dev/null 2>&1; then
    echo ">>> VM $name already exists, skipping creation."
    return
  fi

  local disk="$IMG_DIR/${name}.qcow2"
  local seed="$IMG_DIR/${name}-seed.iso"
  local ci_dir="$HOME/formal-v2/cloud-init/${name}"
  mkdir -p "$ci_dir"

  sudo qemu-img create -f qcow2 -F qcow2 -b "$BASE_IMG" "$disk" 12G

  cat > "$ci_dir/meta-data" <<META
instance-id: ${name}-v2
local-hostname: ${name}
META

  cat > "$ci_dir/user-data" <<USERDATA
#cloud-config
hostname: ${name}
manage_etc_hosts: true
users:
  - name: lab
    sudo: ALL=(ALL) NOPASSWD:ALL
    groups: users, admin
    shell: /bin/bash
    ssh_authorized_keys:
      - ${PUB_KEY}
apt:
  primary:
    - arches: [default]
      uri: https://mirrors.tuna.tsinghua.edu.cn/ubuntu/
package_update: true
packages:
  - ${pkg}
  - git
  - systemd-timesyncd
runcmd:
  - systemctl enable --now systemd-timesyncd
  - timedatectl set-ntp true
  - mkdir -p /home/lab/vpl/scripts /home/lab/vpl/results
  - chown -R lab:lab /home/lab/vpl
USERDATA

  sudo cloud-localds "$seed" "$ci_dir/user-data" "$ci_dir/meta-data"
  sudo chown libvirt-qemu:kvm "$disk" "$seed" "$BASE_IMG" 2>/dev/null || true

  virt-install \
    --name "$name" \
    --memory "$mem_mb" \
    --vcpus "$vcpus" \
    --cpu host-passthrough \
    --disk "path=${disk},format=qcow2,bus=virtio" \
    --disk "path=${seed},device=cdrom" \
    --os-variant generic \
    --virt-type kvm \
    --graphics none \
    --network network=default,model=virtio \
    --import \
    --noautoconsole
}

create_vm "benchmark-vm" 1 2048 "sysbench"
create_vm "contention-vm" 2 2048 "stress-ng"

echo ">>> Waiting for VMs to obtain DHCP leases..."
for i in $(seq 1 30); do
  b_ip="$(virsh domifaddr benchmark-vm 2>/dev/null | awk '/ipv4/ {print $4}' | cut -d/ -f1 || true)"
  c_ip="$(virsh domifaddr contention-vm 2>/dev/null | awk '/ipv4/ {print $4}' | cut -d/ -f1 || true)"
  if [[ -n "$b_ip" && -n "$c_ip" ]]; then
    echo "benchmark-vm  IP: $b_ip"
    echo "contention-vm IP: $c_ip"
    exit 0
  fi
  sleep 3
done

echo "WARN: VMs booted, but DHCP IP not visible yet. Run: virsh domifaddr benchmark-vm"
