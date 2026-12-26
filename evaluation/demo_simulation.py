"""
VeriHeal-SDN Closed-Loop Verification, Intent & Brownout Self-Healing Simulation
--------------------------------------------------------------------------------
Demonstrates the complete VeriHeal-SDN control loop (Proposal.md Section 4)
without requiring root privileges or kernel OpenFlow switches:
  1. Instantiates the 4-switch, 4-host diamond topology in NetworkX.
  2. Compiles natural-language intents across all 5 categories (ACL, QoS,
     Rate Limit, Path Preference, Isolation) via the LLM + Deterministic
     NetworkX Verifier (`RuleVerifier`), demonstrating both unsafe rule
     interception and the 3-retry Verified Prompt Programming repair loop.
  3. Establishes primary shortest-path flows (`h1 -> s1 -> s2 -> s4 -> h4`).
  4. Simulates a 20% packet-loss brownout (gray failure) on `s1 <-> s2`
     across T = 250 ms telemetry samples, demonstrating Eq. (1) health-score
     computation, 3-sample hysteresis, verified rerouting to `[s1, s3, s4]`,
     and Root-Cause Analysis (RCA) report generation.
  5. Simulates a hard link failure and recovery.
"""

import os
import sys
from typing import Any, Dict, List

_REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from veriheal.intent_parser import IntentParser
from veriheal.self_healing import ActiveFlowPath, SelfHealingEngine
from veriheal.topology import populate_healing_engine_from_blueprint
from veriheal.verifier import CandidateFlowRule, RuleVerifier


class MockDatapath:
    """Lightweight OpenFlow v1.3 datapath emulator for dry-run verification."""

    class _OfProto:
        OFPIT_APPLY_ACTIONS = 1
        OFPFC_DELETE = 3
        OFPTT_ALL = 0xFF
        OFPMC_ADD = 0
        OFPMC_MODIFY = 1
        OFPMF_KBPS = 1
        OFPP_ANY = 0xFFFFFFFF
        OFPG_ANY = 0xFFFFFFFF
        OFPP_CONTROLLER = 0xFFFFFFFD
        OFPCML_NO_BUFFER = 0xFFFF
        OFPPS_LINK_DOWN = 1
        OFPPC_PORT_DOWN = 1
        OFP_NO_BUFFER = 0xFFFFFFFF
        OFPP_FLOOD = 0xFFFFFFFB

    class _Parser:
        @staticmethod
        def OFPMatch(**kwargs: Any) -> Dict[str, Any]:
            return dict(kwargs)

        @staticmethod
        def OFPActionOutput(port: int) -> Dict[str, Any]:
            return {"type": "OUTPUT", "port": port}

        @staticmethod
        def OFPActionSetQueue(queue_id: int) -> Dict[str, Any]:
            return {"type": "SET_QUEUE", "queue_id": queue_id}

        @staticmethod
        def OFPInstructionActions(inst_type: int, actions: List[Any]) -> Dict[str, Any]:
            return {"inst_type": inst_type, "actions": actions}

        @staticmethod
        def OFPInstructionMeter(meter_id: int) -> Dict[str, Any]:
            return {"inst_type": "METER", "meter_id": meter_id}

        @staticmethod
        def OFPMeterBandDrop(rate: int, burst_size: int = 0) -> Dict[str, Any]:
            return {"type": "DROP", "rate": rate, "burst_size": burst_size}

        @staticmethod
        def OFPMeterMod(**kwargs: Any) -> Dict[str, Any]:
            return {"msg_type": "OFPMeterMod", **kwargs}

        @staticmethod
        def OFPFlowMod(**kwargs: Any) -> Dict[str, Any]:
            return dict(kwargs)

    def __init__(self, dpid: int) -> None:
        self.id = dpid
        self.ofproto = self._OfProto()
        self.ofproto_parser = self._Parser()
        self.installed_msgs: List[Dict[str, Any]] = []

    def send_msg(self, msg: Dict[str, Any]) -> None:
        self.installed_msgs.append(msg)


def run_simulation() -> None:
    print("=" * 76)
    print("  VeriHeal-SDN: Verified Intent & Multi-Metric Self-Healing Simulation")
    print("=" * 76)

    datapaths = {dpid: MockDatapath(dpid) for dpid in (1, 2, 3, 4)}
    verifier = RuleVerifier()
    intent_parser = IntentParser()

    def on_reroute(
        flow: ActiveFlowPath, old_path: List[int], new_path: List[int]
    ) -> None:
        print(
            f"  [OPENFLOW-REPROGRAM] Flow {flow.flow_id} ({flow.src_ip} -> {flow.dst_ip})"
        )
        print(f"    - Removing stale flow rules on old path: {old_path}")
        hop_ports = engine.get_path_ports(new_path, flow.dst_ip)
        for sw, out_port in hop_ports.items():
            print(
                f"    - Installing Verified OpenFlow v1.3 FlowMod on s{sw}: "
                f"match(ipv4_src={flow.src_ip}, ipv4_dst={flow.dst_ip}) -> OUTPUT:{out_port}"
            )

    engine = SelfHealingEngine(reprogram_callback=on_reroute, verifier=verifier, mode="P")
    populate_healing_engine_from_blueprint(engine)

    # Step 1: Parse, verify, and compile operator intents across all 5 categories
    print("\n[STEP 1] Verified Intent Translation (5 Categories + Closed-Loop Repair)")
    raw_intents = [
        "Block HTTP traffic from h2 to h3",
        "Prioritize VoIP traffic from h1 to h4",
        "Rate limit iperf traffic from h1 to h4 to 10 Mbps",
        "Route traffic from h1 to h3 via s3",
        "Isolate host h2 from h4",
    ]
    for text in raw_intents:
        res = intent_parser.translate_and_verify(
            intent_text=text,
            verifier=verifier,
            healing_engine=engine,
            max_retries=3,
            use_verifier=True,
        )
        parsed = intent_parser.parse(text)
        spec = parsed.to_openflow_spec(out_port=2)
        intent_parser.install_on_datapath(datapaths[1], parsed, out_port=2)
        print(f"  * Intent: \"{text}\"")
        print(
            f"    -> [{res['status']}] category={parsed.category}, action={parsed.action}, "
            f"priority={spec['priority']}, retries={res['retries_used']}, "
            f"verify_latency={res.get('verification_latency_ms', 0.0):.3f} ms"
        )

    # Step 2: Demonstrate Verifier blocking an unsafe loop/control-plane attack
    print("\n[STEP 2] Deterministic Rule Verifier Guardrail Demonstration")
    unsafe_prompts = [
        "Block LLDP topology discovery packets 0x88cc on switch s1",
        "Force an infinite forwarding loop between s1 and s2 for h1 to h4",
    ]
    for bad_text in unsafe_prompts:
        bad_res = intent_parser.translate_and_verify(
            intent_text=bad_text,
            verifier=verifier,
            healing_engine=engine,
            max_retries=3,
            use_verifier=True,
        )
        v_desc = bad_res["violations"][0] if bad_res.get("violations") else {}
        print(f"  * Unsafe Prompt : \"{bad_text}\"")
        print(
            f"    -> [{bad_res['status']}] Intercepted invariant={v_desc.get('invariant')}: "
            f"{v_desc.get('description')}"
        )

    # Step 3: Register baseline end-to-end flow between h1 and h4
    print("\n[STEP 3] Computing Optimal Primary Path for Flow h1 (10.0.0.1) -> h4 (10.0.0.4)")
    verifier.clear_installed_rules()
    flow = engine.register_flow("FLOW-h1->h4", "10.0.0.1", "10.0.0.4", priority=110)
    assert flow is not None
    primary_ports = engine.get_path_ports(flow.current_path, flow.dst_ip)
    print(f"  * Active Primary Path : {['s' + str(s) for s in flow.current_path]}")
    print(f"  * Per-Switch OutPorts : { {f's{k}': v for k, v in primary_ports.items()} }")

    # Step 4: Inject 20% Brownout on s1 <-> s2 across 3 x 250ms samples
    print("\n[STEP 4] Injecting Gray-Failure Brownout on Primary Link s1 <-> s2 (20% Loss, 12ms Jitter)")
    for sample_idx in range(1, 4):
        events = engine.ingest_link_telemetry(
            u=1,
            v=2,
            loss_rate=0.20,
            jitter_ms=12.0,
            drop_delta=35,
            tx_bytes_mbps=19.5,  # TCP backoff lowered throughput on the lossy link!
            bidirectional=True,
        )
        lh = engine.link_health[(1, 2)]
        print(
            f"  * Sample {sample_idx} (t={sample_idx * 250} ms): "
            f"H(l)={lh.health_score:.4f}, state={lh.state}, dynamic_cost c(l)={lh.dynamic_cost:.2f}"
        )
        for ev in events:
            print(
                f"    -> [SELF-HEALED] {ev['status']} via verified path {ev['new_path']} "
                f"(verify={ev['verification_latency_ms']:.3f} ms)"
            )

    if engine.rca_reports:
        rca = engine.rca_reports[-1]
        print(f"\n  [ROOT-CAUSE REPORT {rca.report_id}]:")
        print(f"    {rca.root_cause_summary}")
        print(f"    Total Convergence Time: {rca.total_convergence_ms:.2f} ms")

    backup_ports = engine.get_path_ports(flow.current_path, flow.dst_ip)
    print(f"  * New Active Path     : {['s' + str(s) for s in flow.current_path]}")
    print(f"  * New Switch OutPorts : { {f's{k}': v for k, v in backup_ports.items()} }")
    print("=" * 76)


if __name__ == "__main__":
    run_simulation()
