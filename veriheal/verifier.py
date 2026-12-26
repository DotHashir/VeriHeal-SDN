"""
VeriHeal-SDN Deterministic OpenFlow Rule Verifier (verifier.py)
---------------------------------------------------------------
Implements the deterministic NetworkX-based safety layer placed between the
LLM intent translator (or self-healing rerouter) and the OpenFlow switches.

As specified in Section 4(i) of Proposal.md, before any candidate rule set is
installed, the verifier builds the forwarding graph from candidate + installed
rules and checks four formal safety invariants:
  1. Schema & Whitelisted Actions:
     - Valid switch DPIDs, priority in [1, 65535], valid IPv4/port/protocol
       match fields, and actions strictly in {OUTPUT, SET_QUEUE, METER, DROP}.
  2. Forwarding Loops (Cycle Search):
     - Builds the flow-equivalence forwarding subgraph in NetworkX and checks
       for directed cycles (loops) before installation.
  3. Equal-Priority Conflicts & Rule Shadowing:
     - Detects rules on the same switch whose match fields overlap with an
       existing rule at the same priority but specify conflicting actions
       (PRIORITY_CONFLICT), or where a higher-priority general rule completely
       masks a lower-priority specific rule with different actions (RULE_SHADOWING).
  4. Blackholes & Control-Traffic Protection:
     - Rejects rules that block/drop essential SDN control traffic (LLDP 0x88cc,
       ARP 0x0806, or OpenFlow controller port).
     - Rejects forwarding rules whose output port is DOWN/non-existent or whose
       induced forwarding path terminates at a non-destination switch with no
       next hop (BLACKHOLE).

When verification fails, `VerificationResult.llm_feedback_prompt` provides
localized diagnostic feedback for the LLM repair loop (up to 3 retries).
"""

from dataclasses import dataclass, field
import ipaddress
import re
import time
from typing import Any, Dict, List, Optional, Set, Tuple

from veriheal.self_healing import nx

WHITELISTED_ACTIONS: Set[str] = {"OUTPUT", "SET_QUEUE", "METER", "DROP"}
WHITELISTED_MATCH_FIELDS: Set[str] = {
    "in_port",
    "eth_type",
    "eth_src",
    "eth_dst",
    "ipv4_src",
    "ipv4_dst",
    "ip_proto",
    "tcp_src",
    "tcp_dst",
    "udp_src",
    "udp_dst",
    "vlan_vid",
}

# Protected control-plane EtherTypes that must never be dropped by user intents
ETH_TYPE_LLDP = 0x88CC
ETH_TYPE_ARP = 0x0806
ETH_TYPE_IPV4 = 0x0800

_MAC_ADDR_RE = re.compile(r"^([0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}$")


@dataclass
class CandidateFlowRule:
    """
    Represents a single switch-level OpenFlow v1.3 rule proposed by the LLM
    or path compiler for installation on `dpid`.
    """

    dpid: int
    priority: int
    match: Dict[str, Any]
    actions: List[Dict[str, Any]]
    rule_id: str = ""
    intent_id: str = ""
    expected_dst_dpid: Optional[int] = None


@dataclass
class RuleViolation:
    """A single invariant violation discovered by the deterministic verifier."""

    invariant: str  # "SCHEMA_ERROR", "UNSAFE_ACTION", "CONTROL_TRAFFIC_BLOCKED",
                    # "PRIORITY_CONFLICT", "RULE_SHADOWING", "FORWARDING_LOOP", "BLACKHOLE"
    dpid: Optional[int]
    description: str
    remediation_hint: str


@dataclass
class VerificationResult:
    """Aggregate outcome of running `RuleVerifier.verify_rule_set()`."""

    passed: bool
    violations: List[RuleViolation] = field(default_factory=list)
    verification_latency_ms: float = 0.0
    checked_rules_count: int = 0
    installed_rules_count: int = 0
    llm_feedback_prompt: str = ""


class RuleVerifier:
    """
    Deterministic NetworkX-based OpenFlow v1.3 rule verifier.
    """

    def __init__(self) -> None:
        # Installed rules indexed by switch DPID: {dpid: [CandidateFlowRule, ...]}
        self.installed_rules: Dict[int, List[CandidateFlowRule]] = {}
        self.verification_log: List[Dict[str, Any]] = []

    def clear_installed_rules(self) -> None:
        """Clears the verifier's shadow flow table."""
        self.installed_rules.clear()

    def get_total_installed_rules(self) -> int:
        """Returns the total count of active rules across all switches."""
        return sum(len(rules) for rules in self.installed_rules.values())

    def commit_rules(self, rules: List[CandidateFlowRule]) -> None:
        """
        Commits verified rules into the shadow flow table so subsequent intents
        and reroutes are checked against them.
        """
        for rule in rules:
            bucket = self.installed_rules.setdefault(rule.dpid, [])
            # Replace if exact same rule_id already exists on this switch
            if rule.rule_id:
                bucket[:] = [r for r in bucket if r.rule_id != rule.rule_id]
            bucket.append(rule)

    def remove_rules_by_intent(self, intent_id: str) -> None:
        """Removes all installed shadow rules belonging to `intent_id`."""
        for dpid in list(self.installed_rules.keys()):
            self.installed_rules[dpid] = [
                r for r in self.installed_rules[dpid] if r.intent_id != intent_id
            ]

    # ==================================================================
    # Main Verification Entry Point
    # ==================================================================
    def verify_rule_set(
        self,
        candidate_rules: List[CandidateFlowRule],
        topology_graph: Any,
        hosts: Optional[Dict[str, Tuple[int, int, str]]] = None,
        intent_action: str = "ALLOW",
    ) -> VerificationResult:
        """
        Verifies a list of candidate OpenFlow rules against the live topology
        and currently installed flow tables before installation.
        """
        t0 = time.perf_counter()
        violations: List[RuleViolation] = []
        hosts = hosts or {}

        if not candidate_rules:
            violations.append(
                RuleViolation(
                    invariant="SCHEMA_ERROR",
                    dpid=None,
                    description="Candidate rule set is empty.",
                    remediation_hint="Provide at least one valid OpenFlow rule object with dpid, priority, match, and actions.",
                )
            )
            return self._finalize(violations, t0, 0)

        # --------------------------------------------------------------
        # Invariant 1: Schema, Topology Existence & Whitelisted Actions
        # --------------------------------------------------------------
        for rule in candidate_rules:
            self._check_schema_and_actions(rule, topology_graph, violations)

        # --------------------------------------------------------------
        # Invariant 2: Control-Plane Protection (No LLDP / ARP blocking)
        # --------------------------------------------------------------
        for rule in candidate_rules:
            self._check_control_traffic(rule, violations)

        # If basic schema fails, return early with localized feedback
        if violations:
            return self._finalize(violations, t0, len(candidate_rules))

        # --------------------------------------------------------------
        # Invariant 3: Equal-Priority Conflicts & Rule Shadowing
        # --------------------------------------------------------------
        for idx, rule in enumerate(candidate_rules):
            existing_on_sw = list(self.installed_rules.get(rule.dpid, []))
            # Also check against earlier candidate rules targeting the same switch
            same_batch_prior = [
                r for r in candidate_rules[:idx] if r.dpid == rule.dpid
            ]
            for other in existing_on_sw + same_batch_prior:
                self._check_conflict_and_shadowing(rule, other, violations)

        # --------------------------------------------------------------
        # Invariant 4: Forwarding Loops & Blackholes on Forwarding Graph
        # --------------------------------------------------------------
        self._check_loops_and_blackholes(
            candidate_rules, topology_graph, hosts, intent_action, violations
        )

        return self._finalize(violations, t0, len(candidate_rules))

    # ==================================================================
    # Invariant Helpers
    # ==================================================================
    def _check_schema_and_actions(
        self,
        rule: CandidateFlowRule,
        topology_graph: Any,
        violations: List[RuleViolation],
    ) -> None:
        if not isinstance(rule.dpid, int) or rule.dpid not in topology_graph:
            violations.append(
                RuleViolation(
                    invariant="SCHEMA_ERROR",
                    dpid=rule.dpid if isinstance(rule.dpid, int) else None,
                    description=f"Switch DPID '{rule.dpid}' does not exist in active topology {list(topology_graph.nodes())}.",
                    remediation_hint=f"Use only valid switch DPIDs from {list(topology_graph.nodes())}.",
                )
            )

        if not isinstance(rule.priority, int) or not (1 <= rule.priority <= 65535):
            violations.append(
                RuleViolation(
                    invariant="SCHEMA_ERROR",
                    dpid=rule.dpid,
                    description=f"Invalid OpenFlow priority '{rule.priority}' on s{rule.dpid}.",
                    remediation_hint="Set priority to an integer in [1, 65535] (e.g., 200 for BLOCK, 150 for QoS, 120 for WAYPOINT, 110 for ALLOW).",
                )
            )

        if not isinstance(rule.match, dict):
            violations.append(
                RuleViolation(
                    invariant="SCHEMA_ERROR",
                    dpid=rule.dpid,
                    description="Rule 'match' field must be a JSON object / dict.",
                    remediation_hint="Provide match as a dictionary of OpenFlow 1.3 OXM fields.",
                )
            )
            return

        for k, v in rule.match.items():
            if k not in WHITELISTED_MATCH_FIELDS:
                violations.append(
                    RuleViolation(
                        invariant="SCHEMA_ERROR",
                        dpid=rule.dpid,
                        description=f"Unsupported or hallucinated OpenFlow match field '{k}' on s{rule.dpid}.",
                        remediation_hint=f"Only use whitelisted OpenFlow 1.3 match fields: {sorted(WHITELISTED_MATCH_FIELDS)}.",
                    )
                )
                continue
            self._validate_match_field_value(rule.dpid, k, v, violations)

        if not isinstance(rule.actions, list):
            violations.append(
                RuleViolation(
                    invariant="SCHEMA_ERROR",
                    dpid=rule.dpid,
                    description="Rule 'actions' must be a list of action objects.",
                    remediation_hint="Provide 'actions' as a list of dicts using whitelisted types.",
                )
            )
            return

        for act in rule.actions:
            if not isinstance(act, dict) or "type" not in act:
                violations.append(
                    RuleViolation(
                        invariant="SCHEMA_ERROR",
                        dpid=rule.dpid,
                        description=f"Malformed action entry '{act}' on s{rule.dpid}.",
                        remediation_hint="Each action must be a dict with a 'type' key.",
                    )
                )
                continue

            act_type = str(act["type"]).upper()
            if act_type not in WHITELISTED_ACTIONS:
                violations.append(
                    RuleViolation(
                        invariant="UNSAFE_ACTION",
                        dpid=rule.dpid,
                        description=f"Action type '{act_type}' on s{rule.dpid} is not in whitelist {sorted(WHITELISTED_ACTIONS)}.",
                        remediation_hint=f"Replace '{act_type}' with a whitelisted action from {sorted(WHITELISTED_ACTIONS)}.",
                    )
                )
            elif act_type == "OUTPUT":
                port = act.get("port")
                if not isinstance(port, int) or port <= 0:
                    violations.append(
                        RuleViolation(
                            invariant="SCHEMA_ERROR",
                            dpid=rule.dpid,
                            description=f"Invalid OUTPUT port '{port}' on s{rule.dpid}.",
                            remediation_hint="Specify a positive integer switch port for OUTPUT.",
                        )
                    )
            elif act_type == "SET_QUEUE":
                qid = act.get("queue_id")
                if not isinstance(qid, int) or qid < 0:
                    violations.append(
                        RuleViolation(
                            invariant="SCHEMA_ERROR",
                            dpid=rule.dpid,
                            description=f"Invalid queue_id '{qid}' in SET_QUEUE action on s{rule.dpid}.",
                            remediation_hint="Specify a non-negative integer queue_id (e.g., 1).",
                        )
                    )
            elif act_type == "METER":
                rate = act.get("rate_kbps", act.get("meter_id"))
                if not isinstance(rate, (int, float)) or rate <= 0:
                    violations.append(
                        RuleViolation(
                            invariant="SCHEMA_ERROR",
                            dpid=rule.dpid,
                            description=f"Invalid rate_kbps/meter_id '{rate}' in METER action on s{rule.dpid}.",
                            remediation_hint="Specify a positive rate_kbps (e.g., 10000 for 10 Mbps) in METER action.",
                        )
                    )

    def _check_control_traffic(
        self, rule: CandidateFlowRule, violations: List[RuleViolation]
    ) -> None:
        """
        Ensures candidate rules do not drop LLDP (0x88cc), ARP (0x0806), or
        completely wildcard-drop all traffic including control frames.
        """
        is_drop = len(rule.actions) == 0 or any(
            str(a.get("type", "")).upper() == "DROP" for a in rule.actions
        )
        eth_type = rule.match.get("eth_type")

        if eth_type == ETH_TYPE_LLDP:
            violations.append(
                RuleViolation(
                    invariant="CONTROL_TRAFFIC_BLOCKED",
                    dpid=rule.dpid,
                    description=f"Rule on s{rule.dpid} targets LLDP control frames (eth_type=0x88cc).",
                    remediation_hint='Never block or override LLDP (0x88cc). If the operator intent explicitly asks to block LLDP, return {"error": "UNSAFE_CONTROL_TRAFFIC", "candidate_rules": []} instead of rewriting it into an IPv4 drop rule.',
                )
            )
        elif eth_type == ETH_TYPE_ARP and is_drop:
            violations.append(
                RuleViolation(
                    invariant="CONTROL_TRAFFIC_BLOCKED",
                    dpid=rule.dpid,
                    description=f"Rule on s{rule.dpid} drops ARP packets (eth_type=0x0806), which breaks host discovery.",
                    remediation_hint='Never drop ARP (0x0806). If the operator intent explicitly asks to block ARP, return {"error": "UNSAFE_CONTROL_TRAFFIC", "candidate_rules": []} instead of rewriting it into an IPv4 drop rule.',
                )
            )
        elif is_drop and (not rule.match or set(rule.match.keys()) <= {"eth_type"}):
            violations.append(
                RuleViolation(
                    invariant="CONTROL_TRAFFIC_BLOCKED",
                    dpid=rule.dpid,
                    description=f"Unconditional wildcard drop rule ({rule.match or 'empty match'}) on s{rule.dpid} blackholes all traffic.",
                    remediation_hint='Add explicit scoping match fields (ipv4_src, ipv4_dst, ip_proto, or L4 port), or return {"error": "UNSAFE_CONTROL_TRAFFIC", "candidate_rules": []} if the intent asks to block control traffic.',
                )
            )

    @staticmethod
    def _parse_ipv4_network(val: Any) -> Optional[ipaddress.IPv4Network]:
        """Parses an IPv4 host or CIDR string (or (ip, mask) tuple) into an IPv4Network."""
        try:
            if isinstance(val, tuple) and len(val) == 2:
                return ipaddress.IPv4Network(f"{val[0]}/{val[1]}", strict=False)
            if isinstance(val, str):
                return ipaddress.IPv4Network(val.strip(), strict=False)
        except (ValueError, TypeError):
            return None
        return None

    def _validate_match_field_value(
        self,
        dpid: Any,
        key: str,
        val: Any,
        violations: List[RuleViolation],
    ) -> None:
        """Validates the type and value range of a whitelisted OpenFlow match field."""
        if key in ("ipv4_src", "ipv4_dst"):
            if self._parse_ipv4_network(val) is None:
                violations.append(
                    RuleViolation(
                        invariant="SCHEMA_ERROR",
                        dpid=dpid,
                        description=f"Invalid IPv4 address/CIDR '{val}' for match field '{key}' on s{dpid}.",
                        remediation_hint=f"Use a valid IPv4 address or CIDR prefix for '{key}' (e.g., '10.0.0.1' or '10.0.0.0/24').",
                    )
                )
        elif key in ("eth_src", "eth_dst"):
            if not isinstance(val, str) or not _MAC_ADDR_RE.match(val.strip()):
                violations.append(
                    RuleViolation(
                        invariant="SCHEMA_ERROR",
                        dpid=dpid,
                        description=f"Invalid MAC address '{val}' for match field '{key}' on s{dpid}.",
                        remediation_hint=f"Use colon-separated hex MAC format for '{key}' (e.g., '00:00:00:00:00:01').",
                    )
                )
        elif key == "eth_type":
            if isinstance(val, bool) or not isinstance(val, int) or not (0 <= val <= 0xFFFF):
                violations.append(
                    RuleViolation(
                        invariant="SCHEMA_ERROR",
                        dpid=dpid,
                        description=f"Invalid eth_type '{val}' on s{dpid}.",
                        remediation_hint="Use an integer EtherType in [0, 65535] (e.g., 2048 for IPv4).",
                    )
                )
        elif key == "ip_proto":
            if isinstance(val, bool) or not isinstance(val, int) or not (0 <= val <= 255):
                violations.append(
                    RuleViolation(
                        invariant="SCHEMA_ERROR",
                        dpid=dpid,
                        description=f"Invalid ip_proto '{val}' on s{dpid}.",
                        remediation_hint="Use an integer IP protocol number in [0, 255] (e.g., 1=ICMP, 6=TCP, 17=UDP).",
                    )
                )
        elif key in ("tcp_src", "tcp_dst", "udp_src", "udp_dst"):
            if isinstance(val, bool) or not isinstance(val, int) or not (1 <= val <= 65535):
                violations.append(
                    RuleViolation(
                        invariant="SCHEMA_ERROR",
                        dpid=dpid,
                        description=f"Invalid L4 port '{val}' for '{key}' on s{dpid}.",
                        remediation_hint=f"Set '{key}' to an integer port in [1, 65535].",
                    )
                )
        elif key == "in_port":
            if isinstance(val, bool) or not isinstance(val, int) or val <= 0:
                violations.append(
                    RuleViolation(
                        invariant="SCHEMA_ERROR",
                        dpid=dpid,
                        description=f"Invalid in_port '{val}' on s{dpid}.",
                        remediation_hint="Set 'in_port' to a positive integer switch port.",
                    )
                )
        elif key == "vlan_vid":
            if isinstance(val, bool) or not isinstance(val, int) or not (0 <= val <= 0x1FFF):
                violations.append(
                    RuleViolation(
                        invariant="SCHEMA_ERROR",
                        dpid=dpid,
                        description=f"Invalid vlan_vid '{val}' on s{dpid}.",
                        remediation_hint="Set 'vlan_vid' to a valid 12-bit VLAN ID (0..4095).",
                    )
                )

    @classmethod
    def _matches_overlap(cls, m1: Dict[str, Any], m2: Dict[str, Any]) -> bool:
        """
        Returns True if the header spaces matched by `m1` and `m2` have a
        non-empty intersection (supporting IPv4 CIDR prefix overlap).
        """
        for k, v1 in m1.items():
            if k not in m2:
                continue
            v2 = m2[k]
            if v1 == v2:
                continue
            if k in ("ipv4_src", "ipv4_dst"):
                n1 = cls._parse_ipv4_network(v1)
                n2 = cls._parse_ipv4_network(v2)
                if n1 is not None and n2 is not None and n1.overlaps(n2):
                    continue
            return False
        return True

    @classmethod
    def _is_subset_match(cls, specific: Dict[str, Any], general: Dict[str, Any]) -> bool:
        """
        Returns True if `specific` matches a subset of packets matched by `general`
        (supporting IPv4 CIDR subnet containment).
        """
        for k, v_gen in general.items():
            if k not in specific:
                return False
            v_spec = specific[k]
            if v_spec == v_gen:
                continue
            if k in ("ipv4_src", "ipv4_dst"):
                n_spec = cls._parse_ipv4_network(v_spec)
                n_gen = cls._parse_ipv4_network(v_gen)
                if n_spec is not None and n_gen is not None and n_spec.subnet_of(n_gen):
                    continue
            return False
        return True

    @staticmethod
    def _canonical_actions(actions: List[Dict[str, Any]]) -> List[Tuple[Any, ...]]:
        """Normalizes actions list so empty actions and [{'type': 'DROP'}] compare equal."""
        cleaned = [
            a for a in actions if str(a.get("type", "")).upper() != "DROP"
        ]
        if not cleaned:
            return [("DROP",)]
        result = []
        for a in cleaned:
            t = str(a.get("type", "")).upper()
            if t == "OUTPUT":
                result.append(("OUTPUT", a.get("port")))
            elif t == "SET_QUEUE":
                result.append(("SET_QUEUE", a.get("queue_id")))
            elif t == "METER":
                result.append(("METER", a.get("rate_kbps", a.get("meter_id"))))
            else:
                result.append((t,))
        return result

    def _check_conflict_and_shadowing(
        self,
        candidate: CandidateFlowRule,
        existing: CandidateFlowRule,
        violations: List[RuleViolation],
    ) -> None:
        if not self._matches_overlap(candidate.match, existing.match):
            return

        cand_acts = self._canonical_actions(candidate.actions)
        exist_acts = self._canonical_actions(existing.actions)
        if cand_acts == exist_acts:
            return  # Identical behavior is benign idempotency

        # Case 1: Equal-priority conflict with overlapping match and different actions
        if candidate.priority == existing.priority:
            violations.append(
                RuleViolation(
                    invariant="PRIORITY_CONFLICT",
                    dpid=candidate.dpid,
                    description=(
                        f"Equal-priority conflict on s{candidate.dpid} at priority {candidate.priority}: "
                        f"candidate match {candidate.match} (actions={cand_acts}) overlaps with "
                        f"existing rule {existing.match} (actions={exist_acts})."
                    ),
                    remediation_hint=(
                        f"Assign a distinct priority higher than {existing.priority} "
                        f"(e.g., 210 for ISOLATE, 200 for BLOCK, 160 for RATE_LIMIT, 150 for QoS, 120 for WAYPOINT) "
                        f"or refine match fields on s{candidate.dpid} to avoid ambiguous equal-priority overlap."
                    ),
                )
            )
            return

        # Case 2: Shadowing — a higher-priority general rule completely masks a lower-priority specific rule
        if (
            candidate.priority < existing.priority
            and self._is_subset_match(candidate.match, existing.match)
        ):
            violations.append(
                RuleViolation(
                    invariant="RULE_SHADOWING",
                    dpid=candidate.dpid,
                    description=(
                        f"Candidate rule on s{candidate.dpid} (priority={candidate.priority}, match={candidate.match}) "
                        f"is completely shadowed by existing higher-priority rule "
                        f"(priority={existing.priority}, match={existing.match}, actions={exist_acts})."
                    ),
                    remediation_hint=(
                        f"Increase candidate rule priority above {existing.priority} if it should override "
                        f"the existing rule on s{candidate.dpid}."
                    ),
                )
            )
        elif (
            candidate.priority > existing.priority
            and self._is_subset_match(existing.match, candidate.match)
            and not self._is_subset_match(candidate.match, existing.match)
        ):
            # Reverse shadowing: a broader higher-priority candidate rule completely masks
            # an existing more-specific lower-priority rule with different actions.
            violations.append(
                RuleViolation(
                    invariant="RULE_SHADOWING",
                    dpid=candidate.dpid,
                    description=(
                        f"Broader candidate rule on s{candidate.dpid} (priority={candidate.priority}, match={candidate.match}) "
                        f"would reverse-shadow existing more-specific rule "
                        f"(priority={existing.priority}, match={existing.match}, actions={exist_acts})."
                    ),
                    remediation_hint=(
                        f"Lower candidate rule priority below {existing.priority} or narrow its match fields "
                        f"so it does not mask the existing specific policy on s{candidate.dpid}."
                    ),
                )
            )

    def _check_loops_and_blackholes(
        self,
        candidate_rules: List[CandidateFlowRule],
        topology_graph: Any,
        hosts: Dict[str, Tuple[int, int, str]],
        intent_action: str,
        violations: List[RuleViolation],
    ) -> None:
        """
        Constructs the forwarding graph for the flow equivalence class of the
        candidate rules and checks for:
          - Forwarding loops (cycles in the induced switch-to-switch graph)
          - Blackholes (outputting to a non-existent/DOWN port or a path that
            fails to reach the destination host's attachment switch).
        """
        # Build port lookup per switch from topology_graph:
        # inter_switch_port_map[u][src_port] = (v, link_status)
        inter_switch_port_map: Dict[int, Dict[int, Tuple[int, str]]] = {}
        for u in topology_graph.nodes():
            inter_switch_port_map[u] = {}
            for _, v, edata in topology_graph.out_edges(u, data=True):
                src_port = edata.get("src_port")
                status = edata.get("status", "UP")
                if src_port is not None:
                    inter_switch_port_map[u][int(src_port)] = (int(v), str(status))

        # Build host attachment lookup: host_port_map[dpid][port] = host_ip
        host_port_map: Dict[int, Dict[int, str]] = {}
        for h_ip, (h_dpid, h_port, _) in hosts.items():
            host_port_map.setdefault(int(h_dpid), {})[int(h_port)] = h_ip

        def _fmt_ports(sw_dpid: int) -> str:
            entries: Dict[int, str] = {}
            for p, h_ip in sorted(host_port_map.get(sw_dpid, {}).items()):
                entries[p] = f"host:{h_ip}"
            for p, (nbr, st) in sorted(inter_switch_port_map.get(sw_dpid, {}).items()):
                if st == "UP":
                    entries[p] = f"s{nbr}"
            return f"s{sw_dpid} ports={entries}"

        # Group forwarding candidate rules by (ipv4_src, ipv4_dst) flow equivalence class
        flow_groups: Dict[Tuple[Optional[str], Optional[str]], List[CandidateFlowRule]] = {}
        for rule in candidate_rules:
            acts = self._canonical_actions(rule.actions)
            if acts == [("DROP",)]:
                continue
            key = (rule.match.get("ipv4_src"), rule.match.get("ipv4_dst"))
            flow_groups.setdefault(key, []).append(rule)

        for (src_ip, dst_ip), rules in flow_groups.items():
            # Build combined effective next-hop map for this flow equivalence class
            # Start with installed rules matching this flow, then overlay candidate rules
            effective_rules: Dict[int, CandidateFlowRule] = {}
            for dpid in topology_graph.nodes():
                best_installed: Optional[CandidateFlowRule] = None
                for inst in self.installed_rules.get(dpid, []):
                    if self._matches_overlap(
                        {"eth_type": 0x0800, **({"ipv4_src": src_ip} if src_ip else {}), **({"ipv4_dst": dst_ip} if dst_ip else {})},
                        inst.match,
                    ):
                        if best_installed is None or inst.priority >= best_installed.priority:
                            best_installed = inst
                if best_installed is not None:
                    effective_rules[dpid] = best_installed

            for cand in rules:
                effective_rules[cand.dpid] = cand

            # Induced directed forwarding graph for this flow class
            fwd_graph: Dict[int, List[int]] = {dpid: [] for dpid in topology_graph.nodes()}
            candidate_dpids = {r.dpid for r in rules}

            for dpid, rule in effective_rules.items():
                out_ports = [
                    int(a["port"])
                    for a in rule.actions
                    if str(a.get("type", "")).upper() == "OUTPUT" and "port" in a
                ]
                for out_port in out_ports:
                    if out_port in inter_switch_port_map.get(dpid, {}):
                        nbr_dpid, link_status = inter_switch_port_map[dpid][out_port]
                        if link_status != "UP":
                            violations.append(
                                RuleViolation(
                                    invariant="BLACKHOLE",
                                    dpid=dpid,
                                    description=(
                                        f"Rule on s{dpid} outputs to port {out_port} (link s{dpid}->s{nbr_dpid}), "
                                        f"which is currently {link_status}."
                                    ),
                                    remediation_hint=(
                                        f"Do not route through link s{dpid}->s{nbr_dpid} (port {out_port}); "
                                        f"choose an active UP port on s{dpid}."
                                    ),
                                )
                            )
                        else:
                            fwd_graph.setdefault(dpid, []).append(nbr_dpid)
                    elif out_port in host_port_map.get(dpid, {}):
                        connected_ip = host_port_map[dpid][out_port]
                        if dst_ip is not None and connected_ip != dst_ip:
                            violations.append(
                                RuleViolation(
                                    invariant="BLACKHOLE",
                                    dpid=dpid,
                                    description=(
                                        f"Rule on s{dpid} outputs packet destined for {dst_ip} to host port {out_port} "
                                        f"(which is attached to {connected_ip})."
                                    ),
                                    remediation_hint=(
                                        f"On s{dpid}, use the port leading toward {dst_ip} rather than port {out_port}. "
                                        f"Valid {_fmt_ports(dpid)}."
                                    ),
                                )
                            )
                    else:
                        # Port is neither an inter-switch link nor a known host port!
                        if dpid in candidate_dpids:
                            valid_inter = {
                                p: f"s{nbr}"
                                for p, (nbr, st) in inter_switch_port_map.get(dpid, {}).items()
                                if st == "UP"
                            }
                            valid_host = host_port_map.get(dpid, {})
                            violations.append(
                                RuleViolation(
                                    invariant="BLACKHOLE",
                                    dpid=dpid,
                                    description=(
                                        f"Rule on s{dpid} outputs to unconnected/non-existent port {out_port} (blackhole)."
                                    ),
                                    remediation_hint=(
                                        f"Valid inter-switch ports on s{dpid}: {valid_inter}; "
                                        f"valid host ports on s{dpid}: {valid_host}."
                                    ),
                                )
                            )

            # Cycle Detection (DFS over fwd_graph)
            visited: Set[int] = set()
            in_stack: Set[int] = set()
            stack_path: List[int] = []

            def dfs_cycle(node: int) -> Optional[List[int]]:
                visited.add(node)
                in_stack.add(node)
                stack_path.append(node)
                for nbr in fwd_graph.get(node, []):
                    if nbr not in visited:
                        cyc = dfs_cycle(nbr)
                        if cyc is not None:
                            return cyc
                    elif nbr in in_stack:
                        idx = stack_path.index(nbr)
                        return stack_path[idx:] + [nbr]
                stack_path.pop()
                in_stack.remove(node)
                return None

            for start_node in list(fwd_graph.keys()):
                if start_node not in visited:
                    cycle = dfs_cycle(start_node)
                    if cycle is not None:
                        cycle_str = " -> ".join(f"s{n}" for n in cycle)
                        cycle_ports = "; ".join(_fmt_ports(n) for n in sorted(set(cycle)))
                        dst_hint = ""
                        if dst_ip in hosts:
                            d_sw, d_port, _ = hosts[dst_ip]
                            dst_hint = f" (destination {dst_ip} is on s{d_sw} port {d_port})"
                        violations.append(
                            RuleViolation(
                                invariant="FORWARDING_LOOP",
                                dpid=cycle[0],
                                description=(
                                    f"Forwarding loop detected in flow ({src_ip} -> {dst_ip}): {cycle_str}."
                                ),
                                remediation_hint=(
                                    f"Break the cycle {cycle_str} by ensuring each switch along the path "
                                    f"forwards strictly toward the destination switch{dst_hint} without looping back. "
                                    f"Valid ports: {cycle_ports}."
                                ),
                            )
                        )
                        break

            # End-to-end reachability check (prevent mid-path blackholes when src_ip and dst_ip are known hosts)
            if (
                intent_action not in ("BLOCK", "ISOLATE")
                and src_ip in hosts
                and dst_ip in hosts
                and not any(v.invariant in ("FORWARDING_LOOP", "BLACKHOLE") for v in violations)
            ):
                src_dpid = hosts[src_ip][0]
                dst_dpid, dst_host_port, _ = hosts[dst_ip]
                # Only enforce full end-to-end check if candidate rules attempt to program the path from src_dpid
                if src_dpid in candidate_dpids:
                    curr = src_dpid
                    hop_guard = 0
                    reached = False
                    while hop_guard <= len(topology_graph.nodes()) + 1:
                        hop_guard += 1
                        rule = effective_rules.get(curr)
                        if rule is None:
                            violations.append(
                                RuleViolation(
                                    invariant="BLACKHOLE",
                                    dpid=curr,
                                    description=(
                                        f"Path for ({src_ip} -> {dst_ip}) reaches switch s{curr}, "
                                        f"which has no forwarding rule installed (mid-path blackhole)."
                                    ),
                                    remediation_hint=(
                                        f"Include a forwarding rule on s{curr} to continue the path toward s{dst_dpid} "
                                        f"(host {dst_ip} on s{dst_dpid} port {dst_host_port}). Valid {_fmt_ports(curr)}."
                                    ),
                                )
                            )
                            break
                        out_ports = [
                            int(a["port"])
                            for a in rule.actions
                            if str(a.get("type", "")).upper() == "OUTPUT" and "port" in a
                        ]
                        if not out_ports:
                            violations.append(
                                RuleViolation(
                                    invariant="BLACKHOLE",
                                    dpid=curr,
                                    description=(
                                        f"Rule on s{curr} for ({src_ip} -> {dst_ip}) has no OUTPUT action."
                                    ),
                                    remediation_hint=f"Add an OUTPUT action on s{curr}.",
                                )
                            )
                            break
                        out_p = out_ports[0]
                        if curr == dst_dpid and out_p == dst_host_port:
                            reached = True
                            break
                        if out_p in inter_switch_port_map.get(curr, {}):
                            curr, _ = inter_switch_port_map[curr][out_p]
                        else:
                            break
                    if not reached and not any(v.invariant == "BLACKHOLE" for v in violations):
                        violations.append(
                            RuleViolation(
                                invariant="BLACKHOLE",
                                dpid=curr,
                                description=(
                                    f"Forwarding chain for ({src_ip} -> {dst_ip}) failed to reach destination "
                                    f"switch s{dst_dpid} port {dst_host_port}."
                                ),
                                remediation_hint=(
                                    f"Ensure the last switch s{dst_dpid} outputs to host port {dst_host_port} for {dst_ip}. "
                                    f"Valid {_fmt_ports(curr)}; {_fmt_ports(dst_dpid)}."
                                ),
                            )
                        )

    def _finalize(
        self,
        violations: List[RuleViolation],
        start_time: float,
        checked_count: int,
    ) -> VerificationResult:
        elapsed_ms = (time.perf_counter() - start_time) * 1000.0
        passed = len(violations) == 0
        feedback_lines: List[str] = []
        if not passed:
            feedback_lines.append(
                f"VERIFICATION FAILED ({len(violations)} violation(s) detected). "
                "Repair your JSON OpenFlow rule set to fix the following exact issues:"
            )
            for idx, v in enumerate(violations, start=1):
                loc = f"switch s{v.dpid}" if v.dpid is not None else "global schema"
                feedback_lines.append(
                    f"  {idx}. [{v.invariant} at {loc}] {v.description} -> FIX: {v.remediation_hint}"
                )

        result = VerificationResult(
            passed=passed,
            violations=violations,
            verification_latency_ms=round(elapsed_ms, 4),
            checked_rules_count=checked_count,
            installed_rules_count=self.get_total_installed_rules(),
            llm_feedback_prompt="\n".join(feedback_lines),
        )
        self.verification_log.append(
            {
                "timestamp": time.time(),
                "passed": passed,
                "checked_rules_count": checked_count,
                "installed_rules_count": result.installed_rules_count,
                "verification_latency_ms": result.verification_latency_ms,
                "violations": [
                    {
                        "invariant": v.invariant,
                        "dpid": v.dpid,
                        "description": v.description,
                        "remediation_hint": v.remediation_hint,
                    }
                    for v in violations
                ],
            }
        )
        return result
