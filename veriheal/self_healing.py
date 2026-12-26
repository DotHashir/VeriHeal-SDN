"""
VeriHeal-SDN Multi-Metric Self-Healing Engine (self_healing.py)
---------------------------------------------------------------
Implements Section 4(ii) of Proposal.md:
  1. Maintains a real-time NetworkX directed graph of the SDN data plane.
  2. Runs a T = 250 ms multi-metric telemetry loop measuring per-link:
       - Loss ratio:  L = max(0, (tx_a - rx_b) / tx_a)
       - RTT jitter:  J (ms)
       - Drop delta:  D (packet drops per 250 ms window)
  3. Computes the composite health penalty & health-aware link cost (Eq. 1):
       H(l) = w_L * L + w_J * J + w_D * D
       c(l) = base_cost + gamma * H(l)   (with base_cost = 1 -> c(l) = 1 + gamma * H(l))
  4. Applies Hysteresis state transitions:
       - Link marked DEGRADED after H(l) > theta_high for 3 consecutive samples (750 ms)
       - Link marked RESTORED after H(l) < theta_low for 10 consecutive samples (2500 ms)
  5. Runs Dijkstra on health-aware costs c(l), verifies candidate reroute rules
     through `RuleVerifier`, programs switches, and emits a structured
     Root-Cause Analysis (RCA) report.
  6. Supports baseline modes B1 (Static Dijkstra) and B2 (tx_bytes utilization
     load balancer) for direct experimental comparison (Section 5, E2).
"""

from dataclasses import dataclass, field
import heapq
import logging
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

try:
    import networkx as nx
except ImportError:  # pragma: no cover - lightweight NetworkX-compatible fallback
    class _FallbackNamespace:
        class NetworkXNoPath(Exception):
            pass

        class NodeNotFound(Exception):
            pass

        class DiGraph:
            def __init__(self) -> None:
                self._nodes: Dict[int, Dict[str, Any]] = {}
                self._adj: Dict[int, Dict[int, Dict[str, Any]]] = {}

            def add_node(self, node: int, **attrs: Any) -> None:
                self._nodes.setdefault(node, {}).update(attrs)
                self._adj.setdefault(node, {})

            def remove_node(self, node: int) -> None:
                self._nodes.pop(node, None)
                self._adj.pop(node, None)
                for u in list(self._adj):
                    self._adj[u].pop(node, None)

            def __contains__(self, node: int) -> bool:
                return node in self._nodes

            def add_edge(self, u: int, v: int, **attrs: Any) -> None:
                self.add_node(u)
                self.add_node(v)
                self._adj[u][v] = dict(attrs)

            def has_edge(self, u: int, v: int) -> bool:
                return u in self._adj and v in self._adj[u]

            def remove_edge(self, u: int, v: int) -> None:
                if u in self._adj:
                    self._adj[u].pop(v, None)

            def get_edge_data(self, u: int, v: int) -> Optional[Dict[str, Any]]:
                return self._adj.get(u, {}).get(v)

            def nodes(self) -> List[int]:
                return list(self._nodes.keys())

            def edges(self, data: bool = False) -> List[Any]:
                result = []
                for u, nbrs in self._adj.items():
                    for v, d in nbrs.items():
                        result.append((u, v, dict(d)) if data else (u, v))
                return result

            def out_edges(self, u: int, data: bool = False) -> List[Any]:
                nbrs = self._adj.get(u, {})
                return [
                    (u, v, dict(d)) if data else (u, v) for v, d in nbrs.items()
                ]

        @staticmethod
        def shortest_path(
            graph: "DiGraph", source: int, target: int, weight: str = "weight"
        ) -> List[int]:
            if source not in graph or target not in graph:
                raise _FallbackNamespace.NodeNotFound()
            pq: List[Tuple[float, int, List[int]]] = [(0.0, source, [source])]
            visited: Dict[int, float] = {}
            while pq:
                cost, node, path = heapq.heappop(pq)
                if node == target:
                    return path
                if node in visited and visited[node] <= cost:
                    continue
                visited[node] = cost
                for _, nbr, edata in graph.out_edges(node, data=True):
                    w = float(edata.get(weight, 1.0))
                    ncost = cost + w
                    if nbr not in visited or ncost < visited[nbr]:
                        heapq.heappush(pq, (ncost, nbr, path + [nbr]))
            raise _FallbackNamespace.NetworkXNoPath()

    nx = _FallbackNamespace()  # type: ignore

logger = logging.getLogger("VeriHeal.SelfHealing")


@dataclass
class LinkHealthState:
    """
    Tracks multi-metric telemetry and hysteresis state for directed link (u, v)
    sampled every T = 250 ms.
    """

    u: int
    v: int
    base_weight: float = 1.0
    loss_rate: float = 0.0        # L = (tx_a - rx_b) / tx_a in [0, 1]
    jitter_ms: float = 0.0        # J in milliseconds
    drop_delta: int = 0           # D = delta dropped packets in 250 ms window
    tx_bytes_mbps: float = 0.0    # Measured throughput (used to contrast against B2)
    capacity_mbps: float = 100.0
    health_score: float = 0.0     # H(l) = w_L*L + w_J*J + w_D*D
    dynamic_cost: float = 1.0     # c(l) = base_weight + gamma * H(l)
    state: str = "HEALTHY"        # "HEALTHY", "DEGRADED", "DOWN"
    high_streak: int = 0          # Consecutive samples with H(l) > theta_high
    low_streak: int = 0           # Consecutive samples with H(l) < theta_low
    last_updated_ts: float = field(default_factory=time.time)


@dataclass
class RootCauseReport:
    """
    Structured Root-Cause Analysis (RCA) report emitted when VeriHeal-SDN
    detects a link brownout/failure, verifies a backup route, and heals flows.
    """

    report_id: str
    timestamp: float
    trigger_type: str  # "BROWNOUT_DEGRADATION", "HARD_LINK_FAILURE", "LINK_RESTORED"
    link: Tuple[int, int]
    loss_rate: float
    jitter_ms: float
    drop_delta: int
    tx_bytes_mbps: float
    health_score: float
    dynamic_cost: float
    consecutive_samples: int
    detection_time_ms: float
    verification_latency_ms: float
    total_convergence_ms: float
    affected_flows: List[Dict[str, Any]]
    root_cause_summary: str


@dataclass
class ActiveFlowPath:
    """Tracks an installed end-to-end flow across the switch fabric."""

    flow_id: str
    src_ip: str
    dst_ip: str
    src_dpid: int
    dst_dpid: int
    current_path: List[int]
    waypoint_dpid: Optional[int] = None
    avoid_dpid: Optional[int] = None
    priority: int = 100
    last_healed_ts: Optional[float] = None
    heal_count: int = 0
    metadata: Dict[str, Any] = field(default_factory=dict)


class SelfHealingEngine:
    """
    NetworkX-backed topology graph and Closed-Loop Multi-Metric Self-Healing engine.

    Supports three routing/healing algorithms for experimental comparison:
      - mode="P"  (VeriHeal-SDN): Health-weighted Dijkstra on c(l) = c_0 + gamma*H(l)
                  with 3-sample / 10-sample hysteresis and deterministic verification.
      - mode="B1" (Static Dijkstra): Reacts only to hard link down; ignores brownout.
      - mode="B2" (tx_bytes Load Balancer): Routes on byte-counter utilization,
                  falling into the gray-failure trap when TCP backs off on lossy links.
    """

    POLL_INTERVAL_S: float = 0.250  # T = 250 ms telemetry polling interval

    def __init__(
        self,
        reprogram_callback: Optional[
            Callable[[ActiveFlowPath, List[int], List[int]], None]
        ] = None,
        verifier: Optional[Any] = None,
        mode: str = "P",
        w_loss: float = 0.65,
        w_jitter: float = 0.008,
        w_drop: float = 0.004,
        gamma: float = 20.0,
        theta_high: float = 0.05,
        theta_low: float = 0.02,
        degrade_samples: int = 3,
        restore_samples: int = 10,
    ) -> None:
        self.graph: nx.DiGraph = nx.DiGraph()
        self.hosts: Dict[str, Tuple[int, int, str]] = {}
        self.active_flows: Dict[str, ActiveFlowPath] = {}
        self.reprogram_callback = reprogram_callback
        self.verifier = verifier
        self.mode = mode  # "P", "B1", or "B2"

        # Equation (1) & Hysteresis parameters from Section 4(ii) of Proposal.md
        self.w_loss = w_loss
        self.w_jitter = w_jitter
        self.w_drop = w_drop
        self.gamma = gamma
        self.theta_high = theta_high
        self.theta_low = theta_low
        self.degrade_samples = degrade_samples
        self.restore_samples = restore_samples

        self.link_health: Dict[Tuple[int, int], LinkHealthState] = {}
        self.healing_history: List[Dict[str, Any]] = []
        self.rca_reports: List[RootCauseReport] = []
        self._rca_counter = 0

    # ------------------------------------------------------------------
    # Topology Management
    # ------------------------------------------------------------------
    def add_switch(self, dpid: int) -> None:
        """Registers a switch DPID in the topology graph."""
        self.graph.add_node(dpid, node_type="switch")

    def remove_switch(self, dpid: int) -> List[Dict[str, Any]]:
        """Removes a failed switch and heals any flows traversing it."""
        if dpid in self.graph:
            self.graph.remove_node(dpid)
        return self.reconcile_affected_flows(failed_node=dpid)

    def add_link(
        self,
        u: int,
        v: int,
        src_port: int,
        dst_port: int,
        weight: float = 1.0,
        capacity_mbps: float = 100.0,
        bidirectional: bool = True,
    ) -> None:
        """Adds or updates an inter-switch link and initializes its LinkHealthState."""
        self.graph.add_node(u, node_type="switch")
        self.graph.add_node(v, node_type="switch")
        self.graph.add_edge(
            u,
            v,
            src_port=src_port,
            dst_port=dst_port,
            base_weight=float(weight),
            weight=float(weight),
            status="UP",
        )
        self.link_health[(u, v)] = LinkHealthState(
            u=u,
            v=v,
            base_weight=float(weight),
            dynamic_cost=float(weight),
            capacity_mbps=capacity_mbps,
        )
        if bidirectional:
            self.graph.add_edge(
                v,
                u,
                src_port=dst_port,
                dst_port=src_port,
                base_weight=float(weight),
                weight=float(weight),
                status="UP",
            )
            self.link_health[(v, u)] = LinkHealthState(
                u=v,
                v=u,
                base_weight=float(weight),
                dynamic_cost=float(weight),
                capacity_mbps=capacity_mbps,
            )

    def register_host(self, ip: str, dpid: int, port: int, mac: str = "") -> None:
        """Associates a host IP/MAC with its edge attachment switch and port."""
        self.hosts[ip] = (dpid, port, mac)

    # ------------------------------------------------------------------
    # Multi-Metric Telemetry & Hysteresis (Proposal Section 4.ii)
    # ------------------------------------------------------------------
    def compute_health_score(
        self, loss_rate: float, jitter_ms: float, drop_delta: int
    ) -> float:
        """
        Computes H(l) = w_L * L + w_J * J + w_D * D from Equation (1).
        """
        clamped_loss = max(0.0, min(1.0, float(loss_rate)))
        clamped_jitter = max(0.0, float(jitter_ms))
        clamped_drops = max(0, int(drop_delta))
        return (
            self.w_loss * clamped_loss
            + self.w_jitter * clamped_jitter
            + self.w_drop * clamped_drops
        )

    def ingest_link_telemetry(
        self,
        u: int,
        v: int,
        tx_packets: Optional[int] = None,
        rx_packets: Optional[int] = None,
        loss_rate: Optional[float] = None,
        jitter_ms: float = 0.0,
        drop_delta: int = 0,
        tx_bytes_mbps: float = 0.0,
        bidirectional: bool = True,
    ) -> List[Dict[str, Any]]:
        """
        Ingests one T = 250 ms telemetry sample for link (u, v).
        Computes L, J, D -> H(l) -> c(l) = base_weight + gamma * H(l),
        updates the 3-sample / 10-sample hysteresis state machine, and triggers
        proactive health-weighted rerouting when a link transitions to DEGRADED.
        """
        if loss_rate is None:
            if tx_packets is not None and rx_packets is not None and tx_packets > 0:
                loss_rate = max(0.0, (tx_packets - rx_packets) / float(tx_packets))
            else:
                loss_rate = 0.0

        pairs = [(u, v)]
        if bidirectional and (v, u) in self.link_health:
            pairs.append((v, u))

        triggered_events: List[Dict[str, Any]] = []
        for a, b in pairs:
            if not self.graph.has_edge(a, b):
                continue
            lh = self.link_health.setdefault(
                (a, b), LinkHealthState(u=a, v=b, base_weight=1.0)
            )
            lh.loss_rate = float(loss_rate)
            lh.jitter_ms = float(jitter_ms)
            lh.drop_delta = int(drop_delta)
            lh.tx_bytes_mbps = float(tx_bytes_mbps)
            lh.last_updated_ts = time.time()

            # Compute H(l) per Equation (1)
            lh.health_score = round(
                self.compute_health_score(lh.loss_rate, lh.jitter_ms, lh.drop_delta),
                6,
            )

            # Update Hysteresis counters
            prev_state = lh.state
            if lh.health_score > self.theta_high:
                lh.high_streak += 1
                lh.low_streak = 0
            elif lh.health_score < self.theta_low:
                lh.low_streak += 1
                lh.high_streak = 0
            else:
                # Inside hysteresis deadband [theta_low, theta_high]: retain current state
                lh.high_streak = 0
                lh.low_streak = 0

            # Transition HEALTHY -> DEGRADED after 3 consecutive high samples
            if (
                lh.state == "HEALTHY"
                and lh.high_streak >= self.degrade_samples
            ):
                lh.state = "DEGRADED"

            # Transition DEGRADED -> HEALTHY after 10 consecutive low samples
            elif (
                lh.state == "DEGRADED"
                and lh.low_streak >= self.restore_samples
            ):
                lh.state = "HEALTHY"

            # Compute effective routing weight on the graph edge based on active mode
            edata = self.graph._adj[a][b] if hasattr(self.graph, "_adj") else self.graph.get_edge_data(a, b)
            if self.mode == "B1":
                # Baseline B1: static Dijkstra weight, blind to brownouts
                lh.dynamic_cost = lh.base_weight
            elif self.mode == "B2":
                # Baseline B2: tx_bytes load balancer!
                # When a link suffers packet loss, TCP congestion control backs off,
                # so tx_bytes_mbps FALLS, making B2 see the lossy link as lightly loaded!
                utilization = min(1.0, max(0.0, lh.tx_bytes_mbps / max(1.0, lh.capacity_mbps)))
                lh.dynamic_cost = round(1.0 + 4.0 * utilization, 4)
            else:
                # Proposed VeriHeal-SDN (mode="P"):
                # Only apply the full health penalty to routing once hysteresis confirms DEGRADED
                # (or proportionally when degraded) so transient 1-sample spikes don't flap routes!
                if lh.state == "DEGRADED":
                    lh.dynamic_cost = round(
                        lh.base_weight + self.gamma * lh.health_score, 4
                    )
                else:
                    lh.dynamic_cost = lh.base_weight

            # Update graph edge weight
            self.graph.add_edge(
                a,
                b,
                src_port=edata["src_port"],
                dst_port=edata["dst_port"],
                base_weight=lh.base_weight,
                weight=lh.dynamic_cost,
                status="UP",
                health_state=lh.state,
                health_score=lh.health_score,
            )

            # If link just transitioned state in mode="P" (and we are on the primary forward direction a==u, b==v),
            # reconcile flows and emit a Root-Cause Report!
            if a == u and b == v and lh.state != prev_state and self.mode == "P":
                if lh.state == "DEGRADED":
                    events = self.reconcile_affected_flows(
                        failed_link=(u, v), reason="BROWNOUT_DEGRADATION"
                    )
                    triggered_events.extend(events)
                elif lh.state == "HEALTHY" and prev_state == "DEGRADED":
                    events = self.reconcile_affected_flows(
                        failed_link=(u, v), reason="LINK_RESTORED"
                    )
                    triggered_events.extend(events)

        return triggered_events

    # ------------------------------------------------------------------
    # Path Computation
    # ------------------------------------------------------------------
    def _graph_excluding(self, excluded_dpid: int) -> Any:
        """Returns a DiGraph view/copy without `excluded_dpid` (works with NetworkX and fallback)."""
        g = nx.DiGraph()
        for n in self.graph.nodes():
            if n != excluded_dpid:
                g.add_node(n)
        for u, v, edata in self.graph.edges(data=True):
            if u != excluded_dpid and v != excluded_dpid:
                g.add_edge(u, v, **edata)
        return g

    def compute_path(
        self,
        src_dpid: int,
        dst_dpid: int,
        waypoint_dpid: Optional[int] = None,
        avoid_dpid: Optional[int] = None,
    ) -> Optional[List[int]]:
        """
        Computes a loop-free shortest path from `src_dpid` to `dst_dpid` using
        Dijkstra's algorithm on the current edge `weight` (`c(l)`).
        Supports optional `waypoint_dpid` (`src -> waypoint -> dst`) and
        topology-agnostic `avoid_dpid` exclusion.
        Returns None if no loop-free path exists.
        """
        if src_dpid not in self.graph or dst_dpid not in self.graph:
            return None

        if avoid_dpid is not None:
            if avoid_dpid in (src_dpid, dst_dpid) or (
                waypoint_dpid is not None and avoid_dpid == waypoint_dpid
            ):
                return None
            target_graph = self._graph_excluding(avoid_dpid)
        else:
            target_graph = self.graph

        try:
            if waypoint_dpid is not None:
                if waypoint_dpid not in target_graph:
                    return None
                leg1 = nx.shortest_path(
                    target_graph, source=src_dpid, target=waypoint_dpid, weight="weight"
                )
                leg2 = nx.shortest_path(
                    target_graph, source=waypoint_dpid, target=dst_dpid, weight="weight"
                )
                combined = leg1[:-1] + leg2
                # Ensure combined waypoint path is loop-free; if leg1 and leg2 share an intermediate
                # switch (e.g. bouncing via s2), compute simple path via waypoint excluding duplicates
                if len(combined) != len(set(combined)):
                    if (
                        target_graph.has_edge(src_dpid, waypoint_dpid)
                        and target_graph.has_edge(waypoint_dpid, dst_dpid)
                    ):
                        return [src_dpid, waypoint_dpid, dst_dpid]
                    return None
                return combined
            return nx.shortest_path(
                target_graph, source=src_dpid, target=dst_dpid, weight="weight"
            )
        except (nx.NetworkXNoPath, nx.NodeNotFound):
            return None

    def get_path_ports(self, path: List[int], dst_ip: str) -> Dict[int, int]:
        """
        Given an ordered switch path `[s1, s2, s4]` and destination IP,
        returns `{dpid: out_port}` for each switch along the path.
        """
        hop_ports: Dict[int, int] = {}
        for idx in range(len(path) - 1):
            curr_sw = path[idx]
            next_sw = path[idx + 1]
            edge_data = self.graph.get_edge_data(curr_sw, next_sw)
            if not edge_data:
                raise KeyError(f"Missing link metadata between s{curr_sw} and s{next_sw}")
            hop_ports[curr_sw] = edge_data["src_port"]

        if dst_ip in self.hosts:
            edge_dpid, host_port, _ = self.hosts[dst_ip]
            if path and path[-1] == edge_dpid:
                hop_ports[edge_dpid] = host_port
        return hop_ports

    # Backwards-compatible alias for legacy callers
    get_Path_ports = get_path_ports

    # ------------------------------------------------------------------
    # Flow Registration & Self-Healing Control Loop
    # ------------------------------------------------------------------
    def register_flow(
        self,
        flow_id: str,
        src_ip: str,
        dst_ip: str,
        waypoint_dpid: Optional[int] = None,
        priority: int = 100,
        avoid_dpid: Optional[int] = None,
    ) -> Optional[ActiveFlowPath]:
        """
        Computes the initial optimal path for a flow between `src_ip` and `dst_ip`
        and registers it for continuous self-healing monitoring.
        """
        if src_ip not in self.hosts or dst_ip not in self.hosts:
            logger.warning("Cannot register flow %s: unknown host endpoints", flow_id)
            return None

        src_dpid = self.hosts[src_ip][0]
        dst_dpid = self.hosts[dst_ip][0]
        path = self.compute_path(
            src_dpid,
            dst_dpid,
            waypoint_dpid=waypoint_dpid,
            avoid_dpid=avoid_dpid,
        )
        if not path:
            logger.error("No initial path available for flow %s", flow_id)
            return None

        flow = ActiveFlowPath(
            flow_id=flow_id,
            src_ip=src_ip,
            dst_ip=dst_ip,
            src_dpid=src_dpid,
            dst_dpid=dst_dpid,
            current_path=path,
            waypoint_dpid=waypoint_dpid,
            avoid_dpid=avoid_dpid,
            priority=priority,
        )
        self.active_flows[flow_id] = flow
        return flow

    def handle_link_failure(
        self, u: int, v: int, bidirectional: bool = True
    ) -> List[Dict[str, Any]]:
        """
        Triggered upon OpenFlow Port-Status / LLDP link-down event or simulated failure.
        Removes the failed link(s) from the NetworkX graph and immediately heals
        all affected flows.
        """
        logger.warning("[ALERT] Hard link failure detected: s%s <-> s%s", u, v)
        if self.graph.has_edge(u, v):
            self.graph.remove_edge(u, v)
        if (u, v) in self.link_health:
            self.link_health[(u, v)].state = "DOWN"
        if bidirectional:
            if self.graph.has_edge(v, u):
                self.graph.remove_edge(v, u)
            if (v, u) in self.link_health:
                self.link_health[(v, u)].state = "DOWN"

        return self.reconcile_affected_flows(
            failed_link=(u, v), reason="HARD_LINK_FAILURE"
        )

    def reconcile_affected_flows(
        self,
        failed_link: Optional[Tuple[int, int]] = None,
        failed_node: Optional[int] = None,
        reason: str = "HARD_LINK_FAILURE",
    ) -> List[Dict[str, Any]]:
        """
        Inspects all registered flows, identifies those whose current path is
        broken by a topology change or suboptimal due to brownout link cost changes,
        verifies candidate backup rules through `RuleVerifier`, invokes the
        datapath reprogramming callback, and emits a Root-Cause Report.
        """
        t0 = time.perf_counter()
        events: List[Dict[str, Any]] = []
        total_verify_ms = 0.0

        for flow_id, flow in self.active_flows.items():
            path_valid = self._is_path_valid(flow.current_path)
            optimal_path = self.compute_path(
                flow.src_dpid,
                flow.dst_dpid,
                waypoint_dpid=flow.waypoint_dpid,
                avoid_dpid=flow.avoid_dpid,
            )
            relaxed_waypoint = False
            if optimal_path is None and (
                flow.waypoint_dpid is not None or flow.avoid_dpid is not None
            ):
                optimal_path = self.compute_path(
                    flow.src_dpid, flow.dst_dpid, waypoint_dpid=None, avoid_dpid=None
                )
                relaxed_waypoint = optimal_path is not None

            # Reroute if current path is broken OR if health-weighted Dijkstra found a lower-cost path
            needs_reroute = (not path_valid) or (
                optimal_path is not None
                and optimal_path != flow.current_path
                and self._path_cost(optimal_path) + 1e-6 < self._path_cost(flow.current_path)
            )
            if not needs_reroute:
                continue

            old_path = list(flow.current_path)
            new_path = optimal_path
            verified_ok = True
            verify_latency_ms = 0.0

            # Pass candidate reroute rules through the Deterministic Verifier if attached
            if new_path and self.verifier is not None:
                from veriheal.verifier import CandidateFlowRule

                hop_ports = self.get_path_ports(new_path, flow.dst_ip)
                base_match = dict(
                    flow.metadata.get(
                        "match",
                        {
                            "eth_type": 0x0800,
                            "ipv4_src": flow.src_ip,
                            "ipv4_dst": flow.dst_ip,
                        },
                    )
                )
                prefix_actions = list(flow.metadata.get("prefix_actions", []))
                cand_rules = [
                    CandidateFlowRule(
                        dpid=sw,
                        priority=flow.priority,
                        match=dict(base_match),
                        actions=prefix_actions + [{"type": "OUTPUT", "port": out_p}],
                        rule_id=f"{flow_id}-s{sw}",
                        intent_id=flow_id,
                    )
                    for sw, out_p in hop_ports.items()
                ]
                # Snapshot old flow rules so we can roll back if reroute verification fails
                prior_rules = [
                    r
                    for rules in self.verifier.installed_rules.values()
                    for r in rules
                    if r.intent_id == flow_id
                ]
                self.verifier.remove_rules_by_intent(flow_id)
                ver_res = self.verifier.verify_rule_set(
                    candidate_rules=cand_rules,
                    topology_graph=self.graph,
                    hosts=self.hosts,
                    intent_action="ALLOW",
                )
                verify_latency_ms = ver_res.verification_latency_ms
                total_verify_ms += verify_latency_ms
                verified_ok = ver_res.passed
                if verified_ok:
                    self.verifier.commit_rules(cand_rules)
                elif prior_rules:
                    self.verifier.commit_rules(prior_rules)

            event_record: Dict[str, Any] = {
                "timestamp": time.time(),
                "reason": reason,
                "flow_id": flow_id,
                "src_ip": flow.src_ip,
                "dst_ip": flow.dst_ip,
                "failed_link": failed_link,
                "failed_node": failed_node,
                "old_path": old_path,
                "new_path": new_path if verified_ok else None,
                "relaxed_waypoint": relaxed_waypoint,
                "verified": verified_ok,
                "verification_latency_ms": round(verify_latency_ms, 4),
                "status": "HEALED" if (new_path and verified_ok) else "UNREACHABLE",
            }

            if new_path and verified_ok:
                flow.current_path = new_path
                flow.last_healed_ts = event_record["timestamp"]
                flow.heal_count += 1
                logger.info(
                    "[HEALED:%s] Flow %s (%s -> %s) rerouted: %s => %s (verify=%.3f ms)",
                    reason,
                    flow_id,
                    flow.src_ip,
                    flow.dst_ip,
                    old_path,
                    new_path,
                    verify_latency_ms,
                )
                if self.reprogram_callback:
                    self.reprogram_callback(flow, old_path, new_path)
            else:
                logger.error(
                    "[UNREACHABLE] Flow %s (%s -> %s) has no surviving verified backup path!",
                    flow_id,
                    flow.src_ip,
                    flow.dst_ip,
                )

            self.healing_history.append(event_record)
            events.append(event_record)

        # Emit Root-Cause Analysis (RCA) report when flows are healed or link state changed
        if events and failed_link is not None:
            exec_ms = (time.perf_counter() - t0) * 1000.0
            self._emit_rca_report(
                failed_link=failed_link,
                reason=reason,
                events=events,
                verify_ms=total_verify_ms,
                exec_ms=exec_ms,
            )

        return events

    def _emit_rca_report(
        self,
        failed_link: Tuple[int, int],
        reason: str,
        events: List[Dict[str, Any]],
        verify_ms: float,
        exec_ms: float,
    ) -> RootCauseReport:
        self._rca_counter += 1
        lh = self.link_health.get(
            failed_link, LinkHealthState(u=failed_link[0], v=failed_link[1])
        )
        if reason == "BROWNOUT_DEGRADATION":
            detection_ms = self.degrade_samples * (self.POLL_INTERVAL_S * 1000.0)
            summary = (
                f"Gray-failure brownout detected on link s{failed_link[0]}->s{failed_link[1]}: "
                f"loss={lh.loss_rate * 100:.1f}%, jitter={lh.jitter_ms:.1f} ms, drop_delta={lh.drop_delta} pkts/250ms "
                f"yielded composite health penalty H(l)={lh.health_score:.4f} > theta_high={self.theta_high} "
                f"for {lh.high_streak} consecutive 250ms samples ({detection_ms:.0f} ms). "
                f"Note: measured throughput fell to {lh.tx_bytes_mbps:.1f} Mbps due to TCP backoff, which would "
                f"mislead a tx_bytes balancer (B2), whereas VeriHeal-SDN raised link cost to c(l)={lh.dynamic_cost:.2f} "
                f"and verified loop-free reroutes for {len(events)} flow(s)."
            )
            samples = lh.high_streak
        elif reason == "LINK_RESTORED":
            detection_ms = self.restore_samples * (self.POLL_INTERVAL_S * 1000.0)
            summary = (
                f"Link s{failed_link[0]}->s{failed_link[1]} restored after {lh.low_streak} consecutive samples "
                f"with H(l)={lh.health_score:.4f} < theta_low={self.theta_low}."
            )
            samples = lh.low_streak
        else:
            detection_ms = 5.0  # Immediate OFPPortStatus / link-down notification
            summary = (
                f"Hard link down on s{failed_link[0]}<->s{failed_link[1]}. "
                f"Proactively verified and rerouted {len(events)} affected flow(s)."
            )
            samples = 1

        report = RootCauseReport(
            report_id=f"RCA-{self._rca_counter:04d}",
            timestamp=time.time(),
            trigger_type=reason,
            link=failed_link,
            loss_rate=lh.loss_rate,
            jitter_ms=lh.jitter_ms,
            drop_delta=lh.drop_delta,
            tx_bytes_mbps=lh.tx_bytes_mbps,
            health_score=lh.health_score,
            dynamic_cost=lh.dynamic_cost,
            consecutive_samples=samples,
            detection_time_ms=round(detection_ms, 2),
            verification_latency_ms=round(verify_ms, 4),
            total_convergence_ms=round(detection_ms + exec_ms, 3),
            affected_flows=events,
            root_cause_summary=summary,
        )
        self.rca_reports.append(report)
        return report

    def _path_cost(self, path: List[int]) -> float:
        """Computes total weight `sum(c(l))` along `path`."""
        if not self._is_path_valid(path):
            return float("inf")
        total = 0.0
        for idx in range(len(path) - 1):
            edata = self.graph.get_edge_data(path[idx], path[idx + 1]) or {}
            total += float(edata.get("weight", 1.0))
        return total

    def _is_path_valid(self, path: List[int]) -> bool:
        """Checks whether all nodes and directed hops in `path` still exist."""
        if not path:
            return False
        for node in path:
            if node not in self.graph:
                return False
        for idx in range(len(path) - 1):
            if not self.graph.has_edge(path[idx], path[idx + 1]):
                return False
        return True
