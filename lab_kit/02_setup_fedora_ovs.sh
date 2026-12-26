#!/usr/bin/env bash
# ==============================================================================
# 02_setup_fedora_ovs.sh — Pure Open vSwitch + Linux NetNS 4-Switch Diamond Fabric
# ------------------------------------------------------------------------------
# Builds the exact VeriHeal-SDN 4-switch OpenFlow v1.3 diamond topology (s1..s4,
# h1..h4) on Fedora Linux (no Mininet required!) with real veth interfaces
# (`s1-eth3`, etc.) so `tc-netem` brownouts and `iperf3` work natively, connected
# over Micro-USB/Ethernet to the Jetson Nano Ryu controller (`192.168.55.1:6653`).
#
# Usage:
#   sudo bash lab_kit/02_setup_fedora_ovs.sh --controller-ip 192.168.55.1
# ==============================================================================
set -euo pipefail

CONTROLLER_IP="192.168.55.1"
CONTROLLER_PORT="6653"
while [[ $# -gt 0 ]]; do
    case "$1" in
        --controller-ip) CONTROLLER_IP="$2"; shift 2 ;;
        --controller-port) CONTROLLER_PORT="$2"; shift 2 ;;
        *) shift ;;
    esac
done

echo "=== [1/4] Checking Open vSwitch, tc-netem & iperf3 on Fedora ==="
if ! command -v ovs-vsctl >/dev/null 2>&1 || ! command -v tc >/dev/null 2>&1 || ! command -v iperf3 >/dev/null 2>&1; then
    sudo dnf install -y openvswitch iproute-tc iperf3
fi
sudo modprobe openvswitch
sudo modprobe sch_netem || true
sudo systemctl enable --now openvswitch

echo "=== [2/4] Cleaning Previous Bridges & Namespaces ==="
for sw in s1 s2 s3 s4; do
    sudo ovs-vsctl --if-exists del-br "${sw}"
done
for h in h1 h2 h3 h4; do
    sudo ip netns del "${h}" 2>/dev/null || true
done
for dev in s1-eth1 s1-eth2 s4-eth1 s4-eth2 h1-eth0 h2-eth0 h3-eth0 h4-eth0 s1-eth3 s2-eth1 s2-eth2 s4-eth3 s1-eth4 s3-eth1 s3-eth2 s4-eth4 s2-eth3 s3-eth3; do
    sudo ip link del "${dev}" 2>/dev/null || true
done

echo "=== [3/4] Creating 4 OpenFlow v1.3 Switches (s1..s4) -> tcp:${CONTROLLER_IP}:${CONTROLLER_PORT} ==="
for dpid in 1 2 3 4; do
    sw="s${dpid}"
    hex_dpid=$(printf "%016x" "${dpid}")
    sudo ovs-vsctl add-br "${sw}"
    sudo ovs-vsctl set bridge "${sw}" protocols=OpenFlow13 other-config:datapath-id="${hex_dpid}" fail-mode=secure
    sudo ovs-vsctl set-controller "${sw}" "tcp:${CONTROLLER_IP}:${CONTROLLER_PORT}"
    sudo ip link set "${sw}" up
done

add_host() {
    local h="$1" ip_addr="$2" mac="$3" sw="$4" port="$5"
    sudo ip netns add "${h}"
    sudo ip link add "${h}-eth0" type veth peer name "${sw}-eth${port}"
    sudo ip link set "${h}-eth0" netns "${h}"
    sudo ip netns exec "${h}" ip link set lo up
    sudo ip netns exec "${h}" ip link set "${h}-eth0" address "${mac}"
    sudo ip netns exec "${h}" ip addr add "${ip_addr}/24" dev "${h}-eth0"
    sudo ip netns exec "${h}" ip link set "${h}-eth0" up
    sudo ip link set "${sw}-eth${port}" up
    sudo ovs-vsctl add-port "${sw}" "${sw}-eth${port}" -- set Interface "${sw}-eth${port}" ofport_request="${port}"
}

add_link() {
    local sw_a="$1" p_a="$2" sw_b="$3" p_b="$4"
    local dev_a="${sw_a}-eth${p_a}" dev_b="${sw_b}-eth${p_b}"
    sudo ip link add "${dev_a}" type veth peer name "${dev_b}"
    sudo ip link set "${dev_a}" up
    sudo ip link set "${dev_b}" up
    sudo ovs-vsctl add-port "${sw_a}" "${dev_a}" -- set Interface "${dev_a}" ofport_request="${p_a}"
    sudo ovs-vsctl add-port "${sw_b}" "${dev_b}" -- set Interface "${dev_b}" ofport_request="${p_b}"
}

echo "=== [4/4] Wiring Hosts (h1..h4) and Diamond Mesh Links ==="
add_host h1 10.0.0.1 00:00:00:00:00:01 s1 1
add_host h2 10.0.0.2 00:00:00:00:00:02 s1 2
add_host h3 10.0.0.3 00:00:00:00:00:03 s4 1
add_host h4 10.0.0.4 00:00:00:00:00:04 s4 2

add_link s1 3 s2 1   # Primary hop 1 (s1-eth3 <-> s2-eth1)
add_link s2 2 s4 3   # Primary hop 2 (s2-eth2 <-> s4-eth3)
add_link s1 4 s3 1   # Backup hop 1  (s1-eth4 <-> s3-eth1)
add_link s3 2 s4 4   # Backup hop 2  (s3-eth2 <-> s4-eth4)
add_link s2 3 s3 3   # Cross-core    (s2-eth3 <-> s3-eth3)

sleep 4
echo ""
echo "=== OpenFlow Controller Connection Status ==="
sudo ovs-vsctl show | grep -E "Bridge|Controller|is_connected"
echo ""
echo "Testing end-to-end data plane ping (h1 -> h4 via Jetson Nano Ryu controller):"
sudo ip netns exec h1 ping -c 3 -W 2 10.0.0.4 || echo "[INFO] Make sure ryu-manager is running on ${CONTROLLER_IP}:${CONTROLLER_PORT}!"
