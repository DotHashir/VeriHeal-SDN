r"""
VeriHeal-SDN Custom Mininet Topology & tc-netem Fault Injector (topology.py)
----------------------------------------------------------------------------
Builds a redundant 4-switch diamond/mesh OpenFlow v1.3 fabric with 4 hosts,
enabling multiple disjoint paths between edge switches so the Self-Healing
Engine can dynamically reroute traffic when primary links fail or suffer
gray-failure brownouts (via `tc-netem` loss/jitter injection).

Topology Diagram:

                   [s2] (Primary Core: cost 1, 100 Mbps, 2ms)
                  /    \
    [h1] ──┐    /        \    ┌── [h3]
           [s1] ────────── [s4]
    [h2] ──┘    \        /    └── [h4]
                  \    /
                   [s3] (Backup Core: cost 2, 50 Mbps, 5ms)

Switch Port Wiring (deterministic port numbering):
  - s1: port 1 -> h1 (10.0.0.1), port 2 -> h2 (10.0.0.2),
        port 3 -> s2 (port 1),   port 4 -> s3 (port 1)
  - s2: port 1 -> s1 (port 3),   port 2 -> s4 (port 3),   port 3 -> s3 (port 3)
  - s3: port 1 -> s1 (port 4),   port 2 -> s4 (port 4),   port 3 -> s2 (port 3)
  - s4: port 1 -> h3 (10.0.0.3), port 2 -> h4 (10.0.0.4),
        port 3 -> s2 (port 2),   port 4 -> s3 (port 2)
"""

import argparse
import time
from typing import Any, Dict, List, Tuple

from veriheal.self_healing import SelfHealingEngine

# Graceful import of Mininet so non-root environments or unit tests can still
# inspect the topology blueprint and run simulated link-failure/brownout scenarios.
try:
    from mininet.cli import CLI
    from mininet.link import TCLink
    from mininet.log import info, setLogLevel
    from mininet.net import Mininet
    from mininet.node import OVSKernelSwitch, RemoteController
    from mininet.topo import Topo

    MININET_AVAILABLE = True
except ImportError:  # pragma: no cover
    MININET_AVAILABLE = False

    class Topo:  # type: ignore
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass


# Deterministic topology blueprint shared between Mininet and the simulator
SWITCH_IDS: List[int] = [1, 2, 3, 4]

HOST_SPECS: List[Dict[str, Any]] = [
    {"name": "h1", "ip": "10.0.0.1", "mac": "00:00:00:00:00:01", "dpid": 1, "port": 1},
    {"name": "h2", "ip": "10.0.0.2", "mac": "00:00:00:00:00:02", "dpid": 1, "port": 2},
    {"name": "h3", "ip": "10.0.0.3", "mac": "00:00:00:00:00:03", "dpid": 4, "port": 1},
    {"name": "h4", "ip": "10.0.0.4", "mac": "00:00:00:00:00:04", "dpid": 4, "port": 2},
]

# (u_dpid, v_dpid, u_port, v_port, link_weight, bw_mbps, delay_ms)
INTER_SWITCH_LINKS: List[Tuple[int, int, int, int, int, int, str]] = [
    (1, 2, 3, 1, 1, 100, "2ms"),   # Primary upper path hop 1: s1 <-> s2 (cost 1)
    (2, 4, 2, 3, 1, 100, "2ms"),   # Primary upper path hop 2: s2 <-> s4 (cost 1)
    (1, 3, 4, 1, 2, 50, "5ms"),    # Backup lower path hop 1:  s1 <-> s3 (cost 2)
    (3, 4, 2, 4, 2, 50, "5ms"),    # Backup lower path hop 2:  s3 <-> s4 (cost 2)
    (2, 3, 3, 3, 1, 100, "2ms"),   # Cross-core tie link:      s2 <-> s3 (cost 1)
]


class VeriHealDiamondTopo(Topo):
    """
    Mininet Topology class implementing the 4-switch, 4-host redundant mesh.
    """

    def build(self) -> None:
        switches: Dict[int, str] = {}
        for dpid in SWITCH_IDS:
            sw_name = f"s{dpid}"
            switches[dpid] = self.addSwitch(
                sw_name,
                dpid=f"{dpid:016x}",
                protocols="OpenFlow13",
            )

        for host in HOST_SPECS:
            h_node = self.addHost(
                host["name"],
                ip=f"{host['ip']}/24",
                mac=host["mac"],
            )
            self.addLink(
                h_node,
                switches[host["dpid"]],
                port1=0,
                port2=host["port"],
                bw=100,
                delay="1ms",
            )

        for u, v, u_port, v_port, _, bw, delay in INTER_SWITCH_LINKS:
            self.addLink(
                switches[u],
                switches[v],
                port1=u_port,
                port2=v_port,
                bw=bw,
                delay=delay,
            )


def populate_healing_engine_from_blueprint(
    engine: SelfHealingEngine,
) -> SelfHealingEngine:
    """
    Loads the VeriHeal-SDN diamond topology blueprint directly into a
    `SelfHealingEngine` instance (used for headless testing or pre-seeding).
    """
    for dpid in SWITCH_IDS:
        engine.add_switch(dpid)
    for host in HOST_SPECS:
        engine.register_host(
            ip=host["ip"],
            dpid=host["dpid"],
            port=host["port"],
            mac=host["mac"],
        )
    for u, v, u_port, v_port, weight, bw, _ in INTER_SWITCH_LINKS:
        engine.add_link(
            u,
            v,
            src_port=u_port,
            dst_port=v_port,
            weight=float(weight),
            capacity_mbps=float(bw),
            bidirectional=True,
        )
    return engine


def inject_brownout_netem(
    net: Any,
    sw_a: str = "s1",
    sw_b: str = "s2",
    intf_a: str = "s1-eth3",
    loss_pct: float = 20.0,
    delay_ms: float = 2.0,
    jitter_ms: float = 15.0,
) -> str:
    """
    Injects a live `tc-netem` brownout fault (packet loss + RTT jitter) onto a
    switch interface in Mininet / Open vSwitch (Proposal Section 5, E2).
    """
    cmd = (
        f"tc qdisc replace dev {intf_a} root netem "
        f"delay {delay_ms}ms {jitter_ms}ms distribution normal "
        f"loss {loss_pct}%"
    )
    if net is not None and sw_a in net:
        net[sw_a].cmd(cmd)
    return cmd


def clear_brownout_netem(net: Any, sw_a: str = "s1", intf_a: str = "s1-eth3") -> str:
    """Removes the `tc-netem` brownout qdisc from `intf_a`."""
    cmd = f"tc qdisc del dev {intf_a} root netem"
    if net is not None and sw_a in net:
        net[sw_a].cmd(cmd)
    return cmd


def run_mininet_network(
    controller_ip: str = "127.0.0.1",
    controller_port: int = 6653,
    simulate_flap: bool = False,
    brownout_loss: float = 0.0,
    brownout_jitter: float = 0.0,
) -> None:
    """
    Starts the Mininet network, connects to the remote Ryu controller, runs an
    initial `pingAll()`, and optionally triggers a live link-down or `tc-netem`
    brownout event on s1-s2.
    """
    if not MININET_AVAILABLE:
        raise RuntimeError(
            "Mininet is not installed or root privileges are unavailable. "
            "Use `python3 demo_simulation.py` or `python3 experiments.py` to run the full closed-loop simulation."
        )

    setLogLevel("info")
    topo = VeriHealDiamondTopo()
    net = Mininet(
        topo=topo,
        controller=lambda name: RemoteController(
            name, ip=controller_ip, port=controller_port
        ),
        switch=OVSKernelSwitch,
        link=TCLink,
        autoSetMacs=True,
    )

    info("*** Starting VeriHeal-SDN Mininet Fabric\n")
    net.start()
    time.sleep(2)

    info("*** Testing initial baseline connectivity (pingAll)\n")
    net.pingAll()

    if brownout_loss > 0.0 or brownout_jitter > 0.0:
        info(
            f"\n*** [BROWNOUT] Injecting tc-netem fault on s1-eth3 (s1<->s2): "
            f"loss={brownout_loss}%, jitter={brownout_jitter}ms\n"
        )
        inject_brownout_netem(
            net,
            sw_a="s1",
            sw_b="s2",
            intf_a="s1-eth3",
            loss_pct=brownout_loss,
            jitter_ms=brownout_jitter,
        )
        time.sleep(2)

    if simulate_flap:
        info("\n*** [CHAOS] Simulating primary link failure: s1 <-> s2 DOWN\n")
        net.configLinkStatus("s1", "s2", "down")
        time.sleep(2)
        info("*** Verifying self-healed connectivity after s1-s2 failure\n")
        net.pingAll()

    info("*** Entering Mininet CLI (type 'exit' to tear down)\n")
    CLI(net)
    net.stop()


# Allow `sudo mn --custom topology.py --topo veriheal ...`
topos = {"veriheal": (lambda: VeriHealDiamondTopo())}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="VeriHeal-SDN Mininet Topology Runner")
    parser.add_argument("--controller-ip", default="127.0.0.1", help="Ryu Controller IP")
    parser.add_argument("--controller-port", type=int, default=6653, help="OpenFlow port")
    parser.add_argument(
        "--simulate-failure",
        action="store_true",
        help="Automatically bring down link s1-s2 and re-test pingAll",
    )
    parser.add_argument(
        "--brownout-loss",
        type=float,
        default=0.0,
        help="Inject tc-netem packet loss percentage on primary link s1-s2 (e.g., 20)",
    )
    parser.add_argument(
        "--brownout-jitter",
        type=float,
        default=0.0,
        help="Inject tc-netem RTT jitter in ms on primary link s1-s2 (e.g., 15)",
    )
    args = parser.parse_args()
    run_mininet_network(
        controller_ip=args.controller_ip,
        controller_port=args.controller_port,
        simulate_flap=args.simulate_failure,
        brownout_loss=args.brownout_loss,
        brownout_jitter=args.brownout_jitter,
    )
