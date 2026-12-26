#!/usr/bin/env bash
# ==============================================================================
# 02_setup_pi5.sh — Run on Raspberry Pi 5 Data Plane in the Lab
# ------------------------------------------------------------------------------
# Verifies Open vSwitch, Mininet, iperf3, tcpdump, and kernel `sch_netem` module,
# cleans stale OpenFlow state, and launches the 4-switch diamond topology
# connected to the Jetson Ryu controller.
#
# Usage:
#   sudo bash lab_kit/02_setup_pi5.sh --controller-ip 192.168.10.20
# ==============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
CONTROLLER_IP="127.0.0.1"
CONTROLLER_PORT="6653"

while [[ $# -gt 0 ]]; do
    case "$1" in
        --controller-ip) CONTROLLER_IP="$2"; shift 2 ;;
        --controller-port) CONTROLLER_PORT="$2"; shift 2 ;;
        *) shift ;;
    esac
done

echo "=== [1/4] Checking Open vSwitch, Mininet, iperf3 & sch_netem on Raspberry Pi 5 ==="
for cmd in ovs-vsctl mn iperf3 tc tcpdump; do
    if ! command -v "${cmd}" >/dev/null 2>&1; then
        echo "Missing '${cmd}'. Installing required packages..."
        sudo apt-get update
        sudo apt-get install -y openvswitch-switch mininet iproute2 iperf3 tcpdump python3-networkx python3-requests
        break
    fi
done

sudo modprobe sch_netem || echo "[WARN] Could not modprobe sch_netem; check kernel modules."
sudo systemctl enable --now openvswitch-switch

echo "=== [2/4] Cleaning Previous Mininet / OVS State ==="
sudo mn -c >/dev/null 2>&1 || true

echo "=== [3/4] Testing Reachability to Jetson Controller (${CONTROLLER_IP}:${CONTROLLER_PORT}) ==="
ping -c 2 -W 2 "${CONTROLLER_IP}" || echo "[WARN] Ping to ${CONTROLLER_IP} failed — verify static IP & Ethernet switch!"

echo "=== [4/4] Launching VeriHeal-SDN 4-Switch Diamond Topology ==="
cd "${REPO_ROOT}"
exec sudo python3 topology.py \
    --controller-ip "${CONTROLLER_IP}" \
    --controller-port "${CONTROLLER_PORT}"
