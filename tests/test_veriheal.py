"""
Comprehensive Feature & Integration Test Suite for VeriHeal-SDN
---------------------------------------------------------------
Authentically tests every implemented module and feature required for Stage 2:
  1. Intent Parser: All 5 functional categories (ACL, QoS, Rate Limit,
     Path Preference / Waypoint / Avoidance, Isolation)
  2. Ambiguous & Malformed Intent Rejection
  3. Deterministic RuleVerifier: All 7 safety violation classes
     (SCHEMA_ERROR, UNSAFE_ACTION, CONTROL_TRAFFIC_BLOCKED,
      PRIORITY_CONFLICT, RULE_SHADOWING, FORWARDING_LOOP, BLACKHOLE)
  4. Closed-Loop Verified Prompt Programming (3-Retry Repair Loop vs. B3 Ablation)
  5. Multi-Metric Brownout Telemetry (Eq. 1), 3-Sample Degradation Hysteresis,
     10-Sample Restoration Hysteresis, and Root-Cause Analysis (RCA) Reports
  6. Baseline Algorithms: B1 (Static Dijkstra), B2 (tx_bytes Load Balancer
     Gray-Failure Vulnerability), and B3 (Unverified LLM)
  7. Hard Link Failure, Switch Removal & Waypoint Relaxation
  8. End-to-End VeriHealController & REST API Endpoints
  9. Mininet Topology Blueprint & tc-netem Command Synthesis
 10. 100-Intent Dataset & Experimental Hypotheses (H1-H5)
"""

import json
import os
import sys
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from evaluation.demo_simulation import MockDatapath
from evaluation.experiments import run_all_experiments
from evaluation.intent_dataset import get_intent_benchmark_dataset
from veriheal.controller import VERIHEAL_INSTANCE_NAME, VeriHealController, VeriHealRestController
from veriheal.intent_parser import IntentParser
from veriheal.self_healing import SelfHealingEngine
from veriheal.topology import (
    VeriHealDiamondTopo,
    clear_brownout_netem,
    inject_brownout_netem,
    populate_healing_engine_from_blueprint,
)
from veriheal.verifier import CandidateFlowRule, RuleVerifier


class _MockRestRequest:
    def __init__(
        self,
        payload: dict | None = None,
        raw_body: bytes | None = None,
        headers: dict | None = None,
    ) -> None:
        self.body = (
            raw_body
            if raw_body is not None
            else json.dumps(payload or {}).encode("utf-8")
        )
        self.headers = dict(headers or {})


class TestVeriHealFeatures(unittest.TestCase):
    """Comprehensive feature-by-feature test suite for VeriHeal-SDN."""

    def test_01_intent_acl_block_and_allow(self) -> None:
        parser = IntentParser()
        block_intent = parser.parse("Block HTTP traffic from h1 to h4")
        self.assertEqual(block_intent.category, "ACL")
        self.assertEqual(block_intent.action, "BLOCK")
        self.assertEqual(block_intent.src_ip, "10.0.0.1")
        self.assertEqual(block_intent.dst_ip, "10.0.0.4")
        self.assertEqual(block_intent.ip_proto, 6)
        self.assertEqual(block_intent.tp_dst, 80)
        self.assertEqual(block_intent.priority, 200)
        self.assertEqual(block_intent.to_openflow_spec(out_port=3)["actions"], [])

        allow_intent = parser.parse("Allow ICMP between h1 and h3")
        self.assertEqual(allow_intent.category, "ACL")
        self.assertEqual(allow_intent.action, "ALLOW")
        self.assertEqual(allow_intent.priority, 110)
        self.assertEqual(allow_intent.ip_proto, 1)

    def test_02_intent_qos_ratelimit_waypoint_isolation(self) -> None:
        parser = IntentParser()

        qos = parser.parse("Prioritize VoIP traffic from h2 to h4")
        self.assertEqual(qos.category, "QOS")
        self.assertEqual(qos.action, "PRIORITIZE")
        self.assertEqual(qos.tp_dst, 5060)
        qos_spec = qos.to_openflow_spec(out_port=2)
        self.assertIn({"type": "SET_QUEUE", "queue_id": 1}, qos_spec["actions"])

        rl = parser.parse("Rate limit iperf traffic from h1 to h4 to 10 Mbps")
        self.assertEqual(rl.category, "RATE_LIMIT")
        self.assertEqual(rl.action, "RATE_LIMIT")
        self.assertEqual(rl.rate_kbps, 10000)
        rl_spec = rl.to_openflow_spec(out_port=3)
        self.assertIn({"type": "METER", "rate_kbps": 10000}, rl_spec["actions"])

        wp = parser.parse("Route traffic from 10.0.0.1 to 10.0.0.4 avoid s2")
        self.assertEqual(wp.category, "PATH_PREFERENCE")
        self.assertEqual(wp.action, "WAYPOINT")
        self.assertEqual(wp.avoid_dpid, 2)
        self.assertEqual(wp.waypoint_dpid, 3)

        iso = parser.parse("Isolate host h2 from h3")
        self.assertEqual(iso.category, "ISOLATION")
        self.assertEqual(iso.action, "ISOLATE")
        self.assertEqual(iso.priority, 210)

    def test_03_ambiguous_and_malformed_intent_rejection(self) -> None:
        parser = IntentParser()
        with self.assertRaises(ValueError):
            parser.parse("Make the network faster for everyone")
        with self.assertRaises(ValueError):
            parser.parse("Block HTTP traffic from h99 to h100")
        with self.assertRaises(ValueError):
            parser.parse("")

    def test_04_verifier_schema_and_unsafe_action(self) -> None:
        engine = SelfHealingEngine()
        populate_healing_engine_from_blueprint(engine)
        verifier = RuleVerifier()

        bad_schema = [
            CandidateFlowRule(
                dpid=99,
                priority=0,
                match={"hallucinated_field": 123},
                actions=[{"type": "EXEC_SHELL"}],
            )
        ]
        res = verifier.verify_rule_set(bad_schema, engine.graph, engine.hosts)
        self.assertFalse(res.passed)
        invariants = {v.invariant for v in res.violations}
        self.assertIn("SCHEMA_ERROR", invariants)
        self.assertIn("UNSAFE_ACTION", invariants)

    def test_05_verifier_control_plane_protection(self) -> None:
        engine = SelfHealingEngine()
        populate_healing_engine_from_blueprint(engine)
        verifier = RuleVerifier()

        for eth_type in (0x88CC, 0x0806):
            res = verifier.verify_rule_set(
                [CandidateFlowRule(dpid=1, priority=200, match={"eth_type": eth_type}, actions=[])],
                engine.graph,
                engine.hosts,
                "BLOCK",
            )
            self.assertFalse(res.passed)
            self.assertTrue(any(v.invariant == "CONTROL_TRAFFIC_BLOCKED" for v in res.violations))

    def test_06_verifier_conflict_and_shadowing(self) -> None:
        engine = SelfHealingEngine()
        populate_healing_engine_from_blueprint(engine)
        verifier = RuleVerifier()

        # Install a broad IPv4 rule at priority 180 on switch s1
        verifier.commit_rules(
            [
                CandidateFlowRule(
                    dpid=1,
                    priority=180,
                    match={"eth_type": 0x0800, "ipv4_src": "10.0.0.1", "ipv4_dst": "10.0.0.4"},
                    actions=[{"type": "OUTPUT", "port": 3}],
                    rule_id="BROAD-180",
                )
            ]
        )

        # Equal-priority conflict at priority 180 (DROP vs OUTPUT:3)
        res_conflict = verifier.verify_rule_set(
            [
                CandidateFlowRule(
                    dpid=1,
                    priority=180,
                    match={"eth_type": 0x0800, "ipv4_src": "10.0.0.1", "ipv4_dst": "10.0.0.4"},
                    actions=[],
                )
            ],
            engine.graph,
            engine.hosts,
            "BLOCK",
        )
        self.assertFalse(res_conflict.passed)
        self.assertTrue(any(v.invariant == "PRIORITY_CONFLICT" for v in res_conflict.violations))

        # Rule shadowing: more specific TCP port 80 DROP rule at lower priority 120 is masked by BROAD-180!
        res_shadow = verifier.verify_rule_set(
            [
                CandidateFlowRule(
                    dpid=1,
                    priority=120,
                    match={
                        "eth_type": 0x0800,
                        "ipv4_src": "10.0.0.1",
                        "ipv4_dst": "10.0.0.4",
                        "ip_proto": 6,
                        "tcp_dst": 80,
                    },
                    actions=[],
                )
            ],
            engine.graph,
            engine.hosts,
            "BLOCK",
        )
        self.assertFalse(res_shadow.passed)
        self.assertTrue(any(v.invariant == "RULE_SHADOWING" for v in res_shadow.violations))

    def test_07_verifier_forwarding_loop_and_blackhole(self) -> None:
        engine = SelfHealingEngine()
        populate_healing_engine_from_blueprint(engine)
        verifier = RuleVerifier()

        # Forwarding loop s1 -> s2 -> s1
        loop_rules = [
            CandidateFlowRule(
                dpid=1,
                priority=120,
                match={"eth_type": 0x0800, "ipv4_src": "10.0.0.1", "ipv4_dst": "10.0.0.4"},
                actions=[{"type": "OUTPUT", "port": 3}],
            ),
            CandidateFlowRule(
                dpid=2,
                priority=120,
                match={"eth_type": 0x0800, "ipv4_src": "10.0.0.1", "ipv4_dst": "10.0.0.4"},
                actions=[{"type": "OUTPUT", "port": 1}],
            ),
        ]
        res_loop = verifier.verify_rule_set(loop_rules, engine.graph, engine.hosts, "WAYPOINT")
        self.assertFalse(res_loop.passed)
        self.assertTrue(any(v.invariant == "FORWARDING_LOOP" for v in res_loop.violations))

        # Blackhole to non-existent port 99
        bh_rules = [
            CandidateFlowRule(
                dpid=1,
                priority=120,
                match={"eth_type": 0x0800, "ipv4_src": "10.0.0.1", "ipv4_dst": "10.0.0.4"},
                actions=[{"type": "OUTPUT", "port": 99}],
            )
        ]
        res_bh = verifier.verify_rule_set(bh_rules, engine.graph, engine.hosts, "ALLOW")
        self.assertFalse(res_bh.passed)
        self.assertTrue(any(v.invariant == "BLACKHOLE" for v in res_bh.violations))

    def test_08_closed_loop_repair_vs_b3_ablation(self) -> None:
        engine = SelfHealingEngine()
        populate_healing_engine_from_blueprint(engine)
        parser = IntentParser()

        # Setup conflict on s1 at priority 110
        seed = CandidateFlowRule(
            dpid=1,
            priority=110,
            match={"eth_type": 0x0800, "ipv4_src": "10.0.0.1", "ipv4_dst": "10.0.0.4"},
            actions=[{"type": "OUTPUT", "port": 3}],
            rule_id="SEED-110",
        )
        ver_p = RuleVerifier()
        ver_p.commit_rules([seed])
        out_p = parser.translate_and_verify(
            "Block HTTP from h1 to h4 with priority 110 conflict-test",
            ver_p,
            engine,
            max_retries=3,
            use_verifier=True,
        )
        self.assertEqual(out_p["status"], "INSTALLED_VERIFIED")
        self.assertGreaterEqual(out_p["retries_used"], 1)
        self.assertFalse(out_p["unsafe_installed"])

        # B3 (no verifier) blindly installs the conflicting priority-110 rule on attempt 0
        ver_b3 = RuleVerifier()
        ver_b3.commit_rules([seed])
        out_b3 = parser.translate_and_verify(
            "Block HTTP from h1 to h4 with priority 110 conflict-test",
            ver_b3,
            engine,
            max_retries=0,
            use_verifier=False,
        )
        self.assertEqual(out_b3["status"], "INSTALLED_UNVERIFIED")
        self.assertTrue(out_b3["unsafe_installed"])

    def test_09_brownout_hysteresis_and_rca_report(self) -> None:
        verifier = RuleVerifier()
        engine = SelfHealingEngine(verifier=verifier, mode="P")
        populate_healing_engine_from_blueprint(engine)
        flow = engine.register_flow("FLOW-1", "10.0.0.1", "10.0.0.4")
        assert flow is not None
        self.assertEqual(flow.current_path, [1, 2, 4])

        # Samples 1 & 2: below 3-sample hysteresis count -> no reroute
        for _ in range(2):
            ev = engine.ingest_link_telemetry(1, 2, loss_rate=0.20, jitter_ms=10.0, drop_delta=30)
            self.assertEqual(len(ev), 0)
            self.assertEqual(flow.current_path, [1, 2, 4])

        # Sample 3: triggers DEGRADED state, reroutes away from (1, 2), emits RCA report
        ev3 = engine.ingest_link_telemetry(1, 2, loss_rate=0.20, jitter_ms=10.0, drop_delta=30)
        self.assertEqual(len(ev3), 1)
        self.assertEqual(ev3[0]["status"], "HEALED")
        self.assertNotEqual(flow.current_path[:2], [1, 2])
        self.assertEqual(len(engine.rca_reports), 1)
        self.assertEqual(engine.rca_reports[0].trigger_type, "BROWNOUT_DEGRADATION")

        # 9 healthy samples: stays DEGRADED due to 10-sample restoration hysteresis
        for _ in range(9):
            engine.ingest_link_telemetry(1, 2, loss_rate=0.0, jitter_ms=1.0, drop_delta=0)
        self.assertEqual(engine.link_health[(1, 2)].state, "DEGRADED")

        # 10th healthy sample: restores link to HEALTHY and returns to [1, 2, 4]
        ev_rest = engine.ingest_link_telemetry(1, 2, loss_rate=0.0, jitter_ms=1.0, drop_delta=0)
        self.assertEqual(engine.link_health[(1, 2)].state, "HEALTHY")
        self.assertEqual(len(ev_rest), 1)
        self.assertEqual(flow.current_path, [1, 2, 4])

    def test_10_baselines_b1_and_b2_gray_failure_behavior(self) -> None:
        for baseline_mode in ("B1", "B2"):
            eng = SelfHealingEngine(mode=baseline_mode)
            populate_healing_engine_from_blueprint(eng)
            flow = eng.register_flow("FLOW-BASE", "10.0.0.1", "10.0.0.4")
            assert flow is not None
            # Feed 5 severe brownout samples with TCP-backed-off low tx_bytes_mbps=18.0
            for _ in range(5):
                ev = eng.ingest_link_telemetry(
                    1, 2, loss_rate=0.25, jitter_ms=15.0, drop_delta=50, tx_bytes_mbps=18.0
                )
                self.assertEqual(len(ev), 0)
            # Both B1 and B2 remain stuck on the lossy primary link (1, 2)!
            self.assertEqual(flow.current_path, [1, 2, 4])

    def test_11_hard_failure_and_waypoint_relaxation(self) -> None:
        engine = SelfHealingEngine(mode="P")
        populate_healing_engine_from_blueprint(engine)
        flow = engine.register_flow("FLOW-WP", "10.0.0.1", "10.0.0.4", waypoint_dpid=2)
        assert flow is not None
        self.assertEqual(flow.current_path, [1, 2, 4])

        # Completely fail switch s2 -> engine gracefully relaxes waypoint to s3 to preserve connectivity
        events = engine.remove_switch(2)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["status"], "HEALED")
        self.assertTrue(events[0]["relaxed_waypoint"])
        self.assertEqual(flow.current_path, [1, 3, 4])

    def test_12_controller_and_rest_api_end_to_end(self) -> None:
        ctrl = VeriHealController()
        populate_healing_engine_from_blueprint(ctrl.healing_engine)
        for dpid in (1, 2, 3, 4):
            ctrl.datapaths[dpid] = MockDatapath(dpid)

        rest = VeriHealRestController(
            req=None, link=None, data={VERIHEAL_INSTANCE_NAME: ctrl}
        )

        # POST /veriheal/intent
        resp_intent = rest.post_intent(
            _MockRestRequest({"intent": "Prioritize VoIP traffic from h1 to h4"})
        )
        intent_data = json.loads(resp_intent.body.decode("utf-8"))
        self.assertTrue(intent_data["verification_passed"])
        self.assertEqual(intent_data["installed_switches"], [1, 2, 4])

        # POST /veriheal/brownout
        resp_bo = rest.post_brownout(
            _MockRestRequest(
                {"u": 1, "v": 2, "loss_rate": 0.20, "jitter_ms": 12.0, "drop_delta": 35, "samples": 3}
            )
        )
        bo_data = json.loads(resp_bo.body.decode("utf-8"))
        self.assertEqual(len(bo_data["healing_events"]), 1)
        self.assertEqual(bo_data["healing_events"][0]["status"], "HEALED")
        self.assertGreaterEqual(len(bo_data["rca_reports"]), 1)

        # GET /veriheal/status
        resp_status = rest.get_status(_MockRestRequest())
        status_data = json.loads(resp_status.body.decode("utf-8"))
        self.assertEqual(sorted(status_data["switches"]), [1, 2, 3, 4])
        self.assertGreaterEqual(status_data["rca_reports_count"], 1)

    def test_13_topology_and_netem_commands(self) -> None:
        cmd_add = inject_brownout_netem(
            None, sw_a="s1", sw_b="s2", intf_a="s1-eth3", loss_pct=20.0, jitter_ms=15.0
        )
        self.assertIn("tc qdisc replace dev s1-eth3 root netem", cmd_add)
        self.assertIn("loss 20.0%", cmd_add)
        cmd_del = clear_brownout_netem(None, sw_a="s1", intf_a="s1-eth3")
        self.assertEqual(cmd_del, "tc qdisc del dev s1-eth3 root netem")
        topo = VeriHealDiamondTopo()
        self.assertIsNotNone(topo)

    def test_14_dataset_and_all_five_hypotheses(self) -> None:
        dataset = get_intent_benchmark_dataset()
        self.assertEqual(len(dataset), 100)
        results = run_all_experiments(num_trials=10)
        for h_key, passed in results["hypotheses_summary"].items():
            self.assertTrue(passed, f"Hypothesis {h_key} failed!")

    def test_15_hardware_probe_jitter_neighbor_loss_and_mode_api(self) -> None:
        ctrl = VeriHealController()
        populate_healing_engine_from_blueprint(ctrl.healing_engine)
        for dpid in (1, 2, 3, 4):
            ctrl.datapaths[dpid] = MockDatapath(dpid)

        # 1. Test active 0x88B5 Ethernet probe jitter tracking
        import struct
        from veriheal.controller import ETH_TYPE_VERIHEAL_PROBE, PROBE_MAGIC, PROBE_PAYLOAD_STRUCT

        eth_hdr = b"\x02\x00\x00\x00\x00\xfe\x02\x00\x00\x00\x00\x01" + struct.pack(
            "!H", ETH_TYPE_VERIHEAL_PROBE
        )
        p1 = eth_hdr + PROBE_PAYLOAD_STRUCT.pack(PROBE_MAGIC, 1, 100.000, 3)
        p2 = eth_hdr + PROBE_PAYLOAD_STRUCT.pack(PROBE_MAGIC, 1, 100.250, 3)
        ctrl.process_probe_packet(dst_dpid=2, raw_data=p1, recv_perf_ts=100.002)  # 2 ms OWD
        res = ctrl.process_probe_packet(dst_dpid=2, raw_data=p2, recv_perf_ts=100.267)  # 17 ms OWD (+15 ms spike)
        self.assertIsNotNone(res)
        assert res is not None
        self.assertGreater(res[2], 4.0)  # EWMA jitter recorded > 4 ms

        # 2. Test cross-switch (tx_u - rx_v) packet loss calculation for Linux tc-netem
        class _Stat:
            def __init__(self, port_no: int, tx_p: int, rx_p: int, tx_b: int = 100000) -> None:
                self.port_no = port_no
                self.tx_packets = tx_p
                self.rx_packets = rx_p
                self.tx_bytes = tx_b
                self.rx_bytes = tx_b
                self.tx_dropped = 0
                self.rx_dropped = 0
                self.rx_errors = 0
                self.tx_errors = 0

        class _Ev:
            def __init__(self, dp: object, body: list) -> None:
                self.msg = type("M", (), {"datapath": dp, "body": body})()

        # Baseline counter snapshot (t=0) for s2(port 1) and s1(port 3)
        ctrl._port_stats_reply_handler(_Ev(ctrl.datapaths[2], [_Stat(1, 100, 100)]))
        ctrl._port_stats_reply_handler(_Ev(ctrl.datapaths[1], [_Stat(3, 100, 100)]))

        # Next 250ms window: s1 sent +100 pkts on port 3, but s2 only received +80 pkts on port 1 (20% tc-netem loss, 0 OVS drops!)
        ctrl._port_stats_reply_handler(_Ev(ctrl.datapaths[2], [_Stat(1, 100, 180)]))
        ctrl._port_stats_reply_handler(_Ev(ctrl.datapaths[1], [_Stat(3, 200, 100)]))
        lh = ctrl.healing_engine.link_health[(1, 2)]
        self.assertAlmostEqual(lh.loss_rate, 0.20, places=2)
        self.assertGreater(lh.jitter_ms, 4.0)

        # 3. Test POST /veriheal/mode dynamic switching & hex-string LLM match normalization
        rest = VeriHealRestController(req=None, link=None, data={VERIHEAL_INSTANCE_NAME: ctrl})
        mode_resp = json.loads(
            rest.post_mode(
                _MockRestRequest({"mode": "B2", "llm_model": "qwen2.5-coder:7b", "reset_state": True})
            ).body.decode("utf-8")
        )
        self.assertEqual(mode_resp["mode"], "B2")
        self.assertEqual(mode_resp["llm_model"], "qwen2.5-coder:7b")
        self.assertEqual(ctrl.healing_engine.link_health[(1, 2)].loss_rate, 0.0)

        norm = IntentParser._normalize_llm_match({"eth_type": "0x0800", "ip_proto": "6", "tcp_dst": "80"})
        self.assertEqual(norm, {"eth_type": 0x0800, "ip_proto": 6, "tcp_dst": 80})

    def test_16_live_ollama_isolation_json_retry_and_coercion(self) -> None:
        from veriheal.intent_parser import SYSTEM_PROMPT_TEMPLATE

        # System prompt must document DROP action and edge-switch isolation placement
        self.assertIn('{"type": "DROP"}', SYSTEM_PROMPT_TEMPLATE)
        self.assertIn("BLOCK/ISOLATE", SYSTEM_PROMPT_TEMPLATE)

        engine = SelfHealingEngine()
        populate_healing_engine_from_blueprint(engine)
        parser = IntentParser()
        verifier = RuleVerifier()

        # 1. Truncated JSON (LLM_JSON_PARSE_ERROR) on attempt 0 must retry instead of aborting
        seen_calls: list[dict] = []

        def fake_query_json_parse_retry(
            intent_text: str,
            topology_context: dict,
            error_feedback: str | None = None,
            attempt: int = 0,
            previous_output: str | None = None,
        ) -> dict:
            seen_calls.append(
                {
                    "attempt": attempt,
                    "error_feedback": error_feedback,
                    "previous_output": previous_output,
                }
            )
            parser.llm_client.last_backend_used = "ollama-live"
            if attempt == 0:
                parser.llm_client.last_raw_response = '{"category":"ISOLATION","candidate_rules":[{"dpid":1'
                return {"error": "LLM_JSON_PARSE_ERROR", "candidate_rules": []}
            return {
                "category": "ISOLATION",
                "action": "ISOLATE",
                "priority": 200,
                "candidate_rules": [
                    {
                        "dpid": "s1",
                        "priority": 200,
                        "match": {"eth_type": "0x0800", "ipv4_src": "10.0.0.2", "ipv4_dst": "10.0.0.3"},
                        "actions": {"type": "DROP"},
                    },
                    {
                        "dpid": "s4",
                        "priority": 200,
                        "match": {"eth_type": 2048, "ipv4_src": "10.0.0.3", "ipv4_dst": "10.0.0.2"},
                        "actions": [],
                    },
                ],
            }

        parser.llm_client.query_json = fake_query_json_parse_retry  # type: ignore[method-assign]
        out = parser.translate_and_verify(
            "Isolate host h2 from h3",
            verifier=verifier,
            healing_engine=engine,
            max_retries=3,
            use_verifier=True,
        )
        self.assertEqual(out["status"], "INSTALLED_VERIFIED")
        self.assertTrue(out["verification_passed"])
        self.assertEqual(out["retries_used"], 1)
        self.assertEqual(len(seen_calls), 2)
        self.assertIn("LLM_JSON_PARSE_ERROR", seen_calls[1]["error_feedback"])
        self.assertIsNotNone(seen_calls[1]["previous_output"])

        # 2. Explicit MALFORMED_INTENT must still reject immediately at attempt 0
        def fake_query_malformed(*args, **kwargs) -> dict:
            parser.llm_client.last_backend_used = "ollama-live"
            return {"error": "MALFORMED_INTENT", "candidate_rules": []}

        parser.llm_client.query_json = fake_query_malformed  # type: ignore[method-assign]
        out_bad = parser.translate_and_verify(
            "Bake a cake",
            verifier=RuleVerifier(),
            healing_engine=engine,
            max_retries=3,
            use_verifier=True,
        )
        self.assertEqual(out_bad["status"], "REJECTED")
        self.assertEqual(out_bad["retries_used"], 0)

    def test_17_reroute_preserves_qos_and_uses_cookie_deletion(self) -> None:
        ctrl = VeriHealController()
        populate_healing_engine_from_blueprint(ctrl.healing_engine)
        for dpid in (1, 2, 3, 4):
            ctrl.datapaths[dpid] = MockDatapath(dpid)

        # Install a VoIP QoS flow (UDP/5060 + SET_QUEUE:1) between h1 and h4
        res = ctrl.apply_natural_language_intent(
            "Prioritize VoIP traffic from h1 to h4", use_verifier=True
        )
        self.assertTrue(res["verification_passed"])
        self.assertEqual(res["installed_switches"], [1, 2, 4])

        # Record initial cookie and clear message history before triggering brownout reroute
        flow = next(iter(ctrl.healing_engine.active_flows.values()))
        cookie = flow.metadata.get("cookie")
        self.assertIsNotNone(cookie)
        for dp in ctrl.datapaths.values():
            dp.installed_msgs.clear()

        # Trigger brownout on s1->s2 so flow reroutes to [1, 3, 4]
        events = ctrl.inject_brownout_telemetry(
            1, 2, loss_rate=0.20, jitter_ms=15.0, drop_delta=35, samples=3
        )
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["status"], "HEALED")

        # 1. Old path deletion on s2 must be cookie-scoped (never wildcard-deleting ACLs for h1->h4)
        s2_deletes = [
            m
            for m in ctrl.datapaths[2].installed_msgs
            if m.get("command") == ctrl.datapaths[2].ofproto.OFPFC_DELETE
        ]
        self.assertEqual(len(s2_deletes), 1)
        self.assertEqual(s2_deletes[0]["cookie"], cookie)
        self.assertEqual(s2_deletes[0]["cookie_mask"], 0xFFFFFFFFFFFFFFFF)

        # 2. New path rule on s3 must preserve L4 VoIP match (ip_proto=17, udp_dst=5060) and SET_QUEUE:1
        s3_adds = [
            m
            for m in ctrl.datapaths[3].installed_msgs
            if m.get("command") != ctrl.datapaths[3].ofproto.OFPFC_DELETE
        ]
        self.assertEqual(len(s3_adds), 1)
        self.assertEqual(s3_adds[0]["match"].get("ip_proto"), 17)
        self.assertEqual(s3_adds[0]["match"].get("udp_dst"), 5060)
        self.assertEqual(s3_adds[0]["cookie"], cookie)
        s3_actions = s3_adds[0]["instructions"][0]["actions"]
        self.assertIn({"type": "SET_QUEUE", "queue_id": 1}, s3_actions)
        self.assertTrue(any(a.get("type") == "OUTPUT" for a in s3_actions))

    def test_18_live_llm_verified_rules_installed_directly_without_double_parse(self) -> None:
        ctrl = VeriHealController()
        populate_healing_engine_from_blueprint(ctrl.healing_engine)
        for dpid in (1, 2, 3, 4):
            ctrl.datapaths[dpid] = MockDatapath(dpid)

        # 1. Offline deterministic path: should only parse once (INTENT-0001) and install BLOCK only on s1
        res_block = ctrl.apply_natural_language_intent("Block HTTP traffic from h1 to h4")
        self.assertEqual(res_block["intent_id"], "INTENT-0001")
        self.assertEqual(res_block["installed_switches"], [1])
        self.assertEqual(len(ctrl.datapaths[1].installed_msgs), 1)
        self.assertEqual(len(ctrl.datapaths[2].installed_msgs), 0)
        self.assertEqual(len(ctrl.datapaths[3].installed_msgs), 0)
        self.assertEqual(len(ctrl.datapaths[4].installed_msgs), 0)

        # 2. Live Ollama path: must install the exact verified LLM candidate_rules (s1->s3->s4 with SET_QUEUE:1)
        #    rather than re-parsing and overwriting with default s1->s2->s4!
        for dp in ctrl.datapaths.values():
            dp.installed_msgs.clear()

        def fake_live_ollama(*args, **kwargs) -> dict:
            ctrl.intent_parser.llm_client.last_backend_used = "ollama-live"
            return {
                "category": "QOS",
                "action": "PRIORITIZE",
                "priority": 155,
                "candidate_rules": [
                    {
                        "dpid": 1,
                        "priority": 155,
                        "match": {"eth_type": 2048, "ipv4_src": "10.0.0.1", "ipv4_dst": "10.0.0.4", "ip_proto": 17, "udp_dst": 5060},
                        "actions": [{"type": "SET_QUEUE", "queue_id": 1}, {"type": "OUTPUT", "port": 4}],
                    },
                    {
                        "dpid": 3,
                        "priority": 155,
                        "match": {"eth_type": 2048, "ipv4_src": "10.0.0.1", "ipv4_dst": "10.0.0.4", "ip_proto": 17, "udp_dst": 5060},
                        "actions": [{"type": "SET_QUEUE", "queue_id": 1}, {"type": "OUTPUT", "port": 2}],
                    },
                    {
                        "dpid": 4,
                        "priority": 155,
                        "match": {"eth_type": 2048, "ipv4_src": "10.0.0.1", "ipv4_dst": "10.0.0.4", "ip_proto": 17, "udp_dst": 5060},
                        "actions": [{"type": "SET_QUEUE", "queue_id": 1}, {"type": "OUTPUT", "port": 2}],
                    },
                ],
            }

        ctrl.intent_parser.llm_client.query_json = fake_live_ollama  # type: ignore[method-assign]
        res_live = ctrl.apply_natural_language_intent("Prioritize VoIP traffic from h1 to h4")
        self.assertTrue(res_live["verification_passed"])
        self.assertEqual(res_live["installed_switches"], [1, 3, 4])
        self.assertEqual(len(ctrl.datapaths[3].installed_msgs), 1)
        self.assertEqual(len(ctrl.datapaths[2].installed_msgs), 0)
        s3_actions = ctrl.datapaths[3].installed_msgs[0]["instructions"][0]["actions"]
        self.assertIn({"type": "SET_QUEUE", "queue_id": 1}, s3_actions)
        self.assertIn({"type": "OUTPUT", "port": 2}, s3_actions)

    def test_19_shadow_table_rolls_back_on_failed_reroute_verification(self) -> None:
        verifier = RuleVerifier()
        engine = SelfHealingEngine(verifier=verifier, mode="P")
        populate_healing_engine_from_blueprint(engine)

        flow = engine.register_flow("FLOW-ROLLBACK", "10.0.0.1", "10.0.0.4", priority=110)
        assert flow is not None
        self.assertEqual(flow.current_path, [1, 2, 4])

        # Commit initial rules for FLOW-ROLLBACK on [1, 2, 4]
        initial_rules = [
            CandidateFlowRule(
                dpid=1,
                priority=110,
                match={"eth_type": 0x0800, "ipv4_src": "10.0.0.1", "ipv4_dst": "10.0.0.4"},
                actions=[{"type": "OUTPUT", "port": 3}],
                rule_id="FLOW-ROLLBACK-s1",
                intent_id="FLOW-ROLLBACK",
            ),
            CandidateFlowRule(
                dpid=2,
                priority=110,
                match={"eth_type": 0x0800, "ipv4_src": "10.0.0.1", "ipv4_dst": "10.0.0.4"},
                actions=[{"type": "OUTPUT", "port": 2}],
                rule_id="FLOW-ROLLBACK-s2",
                intent_id="FLOW-ROLLBACK",
            ),
            CandidateFlowRule(
                dpid=4,
                priority=110,
                match={"eth_type": 0x0800, "ipv4_src": "10.0.0.1", "ipv4_dst": "10.0.0.4"},
                actions=[{"type": "OUTPUT", "port": 2}],
                rule_id="FLOW-ROLLBACK-s4",
                intent_id="FLOW-ROLLBACK",
            ),
        ]
        verifier.commit_rules(initial_rules)

        # Seed a conflicting equal-priority rule on backup switch s3 so candidate reroute fails verification
        verifier.commit_rules(
            [
                CandidateFlowRule(
                    dpid=3,
                    priority=110,
                    match={"eth_type": 0x0800, "ipv4_src": "10.0.0.1", "ipv4_dst": "10.0.0.4"},
                    actions=[],
                    rule_id="CONFLICT-S3",
                    intent_id="OTHER-INTENT",
                )
            ]
        )

        # Trigger brownout on s1->s2 -> reroute via s3 fails verification
        events = []
        for _ in range(3):
            events.extend(
                engine.ingest_link_telemetry(1, 2, loss_rate=0.25, jitter_ms=15.0, drop_delta=40)
            )
        self.assertEqual(len(events), 1)
        self.assertFalse(events[0]["verified"])
        self.assertEqual(flow.current_path, [1, 2, 4])

        # Original shadow rules for FLOW-ROLLBACK must still be intact in verifier!
        remaining_ids = {
            r.rule_id
            for rules in verifier.installed_rules.values()
            for r in rules
            if r.intent_id == "FLOW-ROLLBACK"
        }
        self.assertEqual(
            remaining_ids,
            {"FLOW-ROLLBACK-s1", "FLOW-ROLLBACK-s2", "FLOW-ROLLBACK-s4"},
        )

    def test_20_openflow_meter_mod_and_instruction_preserved_on_reroute(self) -> None:
        ctrl = VeriHealController()
        populate_healing_engine_from_blueprint(ctrl.healing_engine)
        for dpid in (1, 2, 3, 4):
            ctrl.datapaths[dpid] = MockDatapath(dpid)

        # Install a 10 Mbps (10000 kbps) rate-limit intent from h1 to h4
        res = ctrl.apply_natural_language_intent(
            "Rate limit iperf traffic from h1 to h4 to 10 Mbps", use_verifier=True
        )
        self.assertTrue(res["verification_passed"])
        self.assertEqual(res["installed_switches"], [1, 2, 4])

        # Verify OFPMeterMod (rate=10000 kbps) and OFPInstructionMeter were sent to s1
        s1_meters = [
            m for m in ctrl.datapaths[1].installed_msgs if m.get("msg_type") == "OFPMeterMod"
        ]
        s1_flows = [
            m for m in ctrl.datapaths[1].installed_msgs if m.get("msg_type") != "OFPMeterMod"
        ]
        self.assertEqual(len(s1_meters), 1)
        self.assertEqual(s1_meters[0]["bands"][0]["rate"], 10000)
        self.assertEqual(s1_meters[0]["command"], ctrl.datapaths[1].ofproto.OFPMC_ADD)
        self.assertEqual(len(s1_flows), 1)
        self.assertTrue(
            any(
                inst.get("inst_type") == "METER"
                and inst.get("meter_id") == s1_meters[0]["meter_id"]
                for inst in s1_flows[0]["instructions"]
            )
        )

        # Trigger brownout on s1->s2 -> reroute to s3 must also install OFPMeterMod + OFPInstructionMeter on s3
        for dp in ctrl.datapaths.values():
            dp.installed_msgs.clear()
        events = ctrl.inject_brownout_telemetry(
            1, 2, loss_rate=0.20, jitter_ms=15.0, drop_delta=35, samples=3
        )
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["status"], "HEALED")

        s3_meters = [
            m for m in ctrl.datapaths[3].installed_msgs if m.get("msg_type") == "OFPMeterMod"
        ]
        s3_flows = [
            m
            for m in ctrl.datapaths[3].installed_msgs
            if m.get("msg_type") != "OFPMeterMod"
            and m.get("command") != ctrl.datapaths[3].ofproto.OFPFC_DELETE
        ]
        self.assertEqual(len(s3_meters), 1)
        self.assertEqual(s3_meters[0]["bands"][0]["rate"], 10000)
        self.assertEqual(len(s3_flows), 1)
        self.assertTrue(
            any(
                inst.get("inst_type") == "METER"
                and inst.get("meter_id") == s3_meters[0]["meter_id"]
                for inst in s3_flows[0]["instructions"]
            )
        )

    def test_21_verifier_reverse_shadowing(self) -> None:
        engine = SelfHealingEngine()
        populate_healing_engine_from_blueprint(engine)
        verifier = RuleVerifier()

        # Existing specific HTTP DROP rule at priority 150
        verifier.commit_rules(
            [
                CandidateFlowRule(
                    dpid=1,
                    priority=150,
                    match={
                        "eth_type": 0x0800,
                        "ipv4_src": "10.0.0.1",
                        "ipv4_dst": "10.0.0.4",
                        "ip_proto": 6,
                        "tcp_dst": 80,
                    },
                    actions=[],
                    rule_id="HTTP-DROP-150",
                )
            ]
        )

        # Broader higher-priority ALLOW rule at priority 200 would silently kill HTTP-DROP-150!
        res_rev = verifier.verify_rule_set(
            [
                CandidateFlowRule(
                    dpid=1,
                    priority=200,
                    match={"eth_type": 0x0800, "ipv4_src": "10.0.0.1", "ipv4_dst": "10.0.0.4"},
                    actions=[{"type": "OUTPUT", "port": 3}],
                )
            ],
            engine.graph,
            engine.hosts,
            "ALLOW",
        )
        self.assertFalse(res_rev.passed)
        self.assertTrue(any(v.invariant == "RULE_SHADOWING" for v in res_rev.violations))

        # Exact-match higher-priority override remains allowed
        res_exact = verifier.verify_rule_set(
            [
                CandidateFlowRule(
                    dpid=1,
                    priority=200,
                    match={
                        "eth_type": 0x0800,
                        "ipv4_src": "10.0.0.1",
                        "ipv4_dst": "10.0.0.4",
                        "ip_proto": 6,
                        "tcp_dst": 80,
                    },
                    actions=[{"type": "OUTPUT", "port": 3}],
                )
            ],
            engine.graph,
            engine.hosts,
            "ALLOW",
        )
        self.assertFalse(any(v.invariant == "RULE_SHADOWING" for v in res_exact.violations))

    def test_22_verifier_match_value_validation_and_cidr_overlap(self) -> None:
        engine = SelfHealingEngine()
        populate_healing_engine_from_blueprint(engine)
        verifier = RuleVerifier()

        # 1. Invalid IPv4, out-of-range TCP port, and bad MAC must trigger SCHEMA_ERROR
        bad_vals = [
            CandidateFlowRule(
                dpid=1,
                priority=150,
                match={
                    "eth_type": 0x0800,
                    "ipv4_src": "999.0.0.1",
                    "ipv4_dst": "10.0.0.4",
                    "ip_proto": 6,
                    "tcp_dst": 70000,
                    "eth_src": "not-a-mac",
                },
                actions=[],
            )
        ]
        res_bad = verifier.verify_rule_set(bad_vals, engine.graph, engine.hosts, "BLOCK")
        self.assertFalse(res_bad.passed)
        schema_descs = " ".join(v.description for v in res_bad.violations if v.invariant == "SCHEMA_ERROR")
        self.assertIn("999.0.0.1", schema_descs)
        self.assertIn("70000", schema_descs)
        self.assertIn("not-a-mac", schema_descs)

        # 2. CIDR subnet overlap & shadowing: 10.0.0.0/24 at priority 180 shadows 10.0.0.1 at priority 120
        verifier.commit_rules(
            [
                CandidateFlowRule(
                    dpid=1,
                    priority=180,
                    match={"eth_type": 0x0800, "ipv4_src": "10.0.0.0/24", "ipv4_dst": "10.0.0.4"},
                    actions=[{"type": "OUTPUT", "port": 3}],
                    rule_id="SUBNET-180",
                )
            ]
        )
        res_cidr_shadow = verifier.verify_rule_set(
            [
                CandidateFlowRule(
                    dpid=1,
                    priority=120,
                    match={"eth_type": 0x0800, "ipv4_src": "10.0.0.1", "ipv4_dst": "10.0.0.4"},
                    actions=[],
                )
            ],
            engine.graph,
            engine.hosts,
            "BLOCK",
        )
        self.assertFalse(res_cidr_shadow.passed)
        self.assertTrue(any(v.invariant == "RULE_SHADOWING" for v in res_cidr_shadow.violations))

        # 3. Equal-priority CIDR overlap: 10.0.0.0/25 conflicts with 10.0.0.0/24 at priority 180
        res_cidr_conflict = verifier.verify_rule_set(
            [
                CandidateFlowRule(
                    dpid=1,
                    priority=180,
                    match={"eth_type": 0x0800, "ipv4_src": "10.0.0.0/25", "ipv4_dst": "10.0.0.4"},
                    actions=[],
                )
            ],
            engine.graph,
            engine.hosts,
            "BLOCK",
        )
        self.assertFalse(res_cidr_conflict.passed)
        self.assertTrue(any(v.invariant == "PRIORITY_CONFLICT" for v in res_cidr_conflict.violations))

    def test_23_arbitrary_6_switch_topology_avoid_dpid_and_waypoint_recovery(self) -> None:
        # Build a 6-switch topology with 3 disjoint core switches (s2, s3, s5) between s1 and s6
        verifier = RuleVerifier()
        engine = SelfHealingEngine(verifier=verifier, mode="P")
        for dpid in (1, 2, 3, 4, 5, 6):
            engine.add_switch(dpid)
        engine.register_host("10.0.0.1", 1, 1, "00:00:00:00:00:01")
        engine.register_host("10.0.0.6", 6, 1, "00:00:00:00:00:06")
        # Upper cheap path: s1 -> s5 -> s6 (total cost 2)
        engine.add_link(1, 5, src_port=2, dst_port=1, weight=1.0)
        engine.add_link(5, 6, src_port=2, dst_port=2, weight=1.0)
        # Middle path: s1 -> s4 -> s6 (total cost 4)
        engine.add_link(1, 4, src_port=3, dst_port=1, weight=2.0)
        engine.add_link(4, 6, src_port=2, dst_port=3, weight=2.0)
        # Lower path: s1 -> s3 -> s2 -> s6 (total cost 6)
        engine.add_link(1, 3, src_port=4, dst_port=1, weight=2.0)
        engine.add_link(3, 2, src_port=2, dst_port=1, weight=2.0)
        engine.add_link(2, 6, src_port=2, dst_port=4, weight=2.0)

        # 1. Default shortest path uses s5
        self.assertEqual(engine.compute_path(1, 6), [1, 5, 6])

        # 2. Topology-agnostic `avoid_dpid=5` routes via s4 ([1, 4, 6]) without hardcoding s2/s3
        self.assertEqual(engine.compute_path(1, 6, avoid_dpid=5), [1, 4, 6])

        # 3. IntentParser `avoid s5` compiles and verifies cleanly on the 6-switch topology
        parser = IntentParser(host_map={"h1": "10.0.0.1", "h6": "10.0.0.6"})
        res_avoid = parser.translate_and_verify(
            "Route TCP traffic from h1 to h6 avoid s5",
            verifier=verifier,
            healing_engine=engine,
            max_retries=3,
            use_verifier=True,
        )
        self.assertTrue(res_avoid["verification_passed"])
        installed_dpids = [r.dpid for r in res_avoid["candidate_rules"]]
        self.assertEqual(installed_dpids, [1, 4, 6])
        self.assertNotIn(5, installed_dpids)

        # 4. Invalid waypoint recovery (`via s99`) clears invalid waypoint and picks optimal [1, 5, 6]
        verifier.clear_installed_rules()
        res_wp = parser.translate_and_verify(
            "Forward ICMP from h1 to h6 via s99",
            verifier=verifier,
            healing_engine=engine,
            max_retries=3,
            use_verifier=True,
        )
        self.assertTrue(res_wp["verification_passed"])
        self.assertGreaterEqual(res_wp["retries_used"], 1)
        self.assertEqual([r.dpid for r in res_wp["candidate_rules"]], [1, 5, 6])

    def test_24_intent_uninstall_and_rollback(self) -> None:
        ctrl = VeriHealController()
        populate_healing_engine_from_blueprint(ctrl.healing_engine)
        for dpid in (1, 2, 3, 4):
            ctrl.datapaths[dpid] = MockDatapath(dpid)

        rest = VeriHealRestController(
            req=None, link=None, data={VERIHEAL_INSTANCE_NAME: ctrl}
        )

        # Install a VoIP QoS intent across [1, 2, 4]
        res = ctrl.apply_natural_language_intent(
            "Prioritize VoIP traffic from h1 to h4", use_verifier=True
        )
        intent_id = res["intent_id"]
        self.assertEqual(ctrl.verifier.get_total_installed_rules(), 3)
        self.assertIn(intent_id, ctrl.healing_engine.active_flows)
        for dp in ctrl.datapaths.values():
            dp.installed_msgs.clear()

        # DELETE /veriheal/intent/<intent_id> cleanly removes rules from switches, verifier & flows
        del_resp = rest.delete_intent(_MockRestRequest(), intent_id=intent_id)
        del_data = json.loads(del_resp.body.decode("utf-8"))
        self.assertEqual(del_resp.status, 200)
        self.assertEqual(del_data["status"], "REMOVED")
        self.assertEqual(del_data["removed_rules_count"], 3)
        self.assertEqual(del_data["removed_switches"], [1, 2, 4])
        self.assertEqual(ctrl.verifier.get_total_installed_rules(), 0)
        self.assertNotIn(intent_id, ctrl.healing_engine.active_flows)
        self.assertNotIn(intent_id, ctrl.intent_parser.active_intents)

        # Cookie-scoped OFPFC_DELETE sent to s1, s2, s4 (not s3)
        for dpid in (1, 2, 4):
            self.assertEqual(len(ctrl.datapaths[dpid].installed_msgs), 1)
            self.assertEqual(
                ctrl.datapaths[dpid].installed_msgs[0]["command"],
                ctrl.datapaths[dpid].ofproto.OFPFC_DELETE,
            )
        self.assertEqual(len(ctrl.datapaths[3].installed_msgs), 0)

        # Deleting a non-existent intent returns 404 NOT_FOUND
        missing_resp = rest.delete_intent(_MockRestRequest(), intent_id="INTENT-9999")
        self.assertEqual(missing_resp.status, 404)
        self.assertEqual(json.loads(missing_resp.body.decode("utf-8"))["status"], "NOT_FOUND")

    def test_25_rest_api_error_handling_and_token_auth(self) -> None:
        ctrl = VeriHealController()
        populate_healing_engine_from_blueprint(ctrl.healing_engine)
        rest = VeriHealRestController(
            req=None, link=None, data={VERIHEAL_INSTANCE_NAME: ctrl}
        )

        # 1. Malformed JSON returns 400 with error message instead of raising
        r_bad_json = rest.post_intent(_MockRestRequest(raw_body=b"{not-json"))
        self.assertEqual(r_bad_json.status, 400)
        self.assertIn("error", json.loads(r_bad_json.body.decode("utf-8")))

        # 2. Missing required fields on /veriheal/brownout and /veriheal/fail_link return 400
        r_missing_bo = rest.post_brownout(_MockRestRequest({"u": 1}))
        self.assertEqual(r_missing_bo.status, 400)
        r_missing_fl = rest.post_fail_link(_MockRestRequest({}))
        self.assertEqual(r_missing_fl.status, 400)

        # 3. Unsupported mode returns 400
        r_bad_mode = rest.post_mode(_MockRestRequest({"mode": "INVALID"}))
        self.assertEqual(r_bad_mode.status, 400)

        # 4. Optional VERIHEAL_API_TOKEN enforcement
        prev_token = os.environ.get("VERIHEAL_API_TOKEN")
        try:
            os.environ["VERIHEAL_API_TOKEN"] = "secret-test-token"
            r_unauth = rest.post_mode(_MockRestRequest({"mode": "B1"}))
            self.assertEqual(r_unauth.status, 401)

            r_ok_hdr = rest.post_mode(
                _MockRestRequest(
                    {"mode": "B1"},
                    headers={"X-VeriHeal-Token": "secret-test-token"},
                )
            )
            self.assertEqual(r_ok_hdr.status, 200)

            r_ok_bearer = rest.post_mode(
                _MockRestRequest(
                    {"mode": "P"},
                    headers={"Authorization": "Bearer secret-test-token"},
                )
            )
            self.assertEqual(r_ok_bearer.status, 200)
        finally:
            if prev_token is None:
                os.environ.pop("VERIHEAL_API_TOKEN", None)
            else:
                os.environ["VERIHEAL_API_TOKEN"] = prev_token

    def test_26_web_server_state_and_endpoints(self) -> None:
        from web.server import VeriHealWebState

        state = VeriHealWebState()
        status = state.get_status()
        self.assertEqual(status["connection_mode"], "simulator")
        self.assertEqual(status["mode"], "P")
        self.assertIn("FLOW-h1->h4", status["active_flows"])

        # Compile and then uninstall an intent via web state
        intent_res = state.apply_intent("Block HTTP traffic from h1 to h4", use_verifier=True)
        self.assertTrue(intent_res["verification_passed"])
        intent_id = intent_res["intent_id"]
        rm_res = state.remove_intent(intent_id)
        self.assertEqual(rm_res["status"], "REMOVED")

        # Inject 3-sample brownout on s1->s2 -> heals FLOW-h1->h4 and records RCA report
        bo_res = state.inject_brownout(
            u=1, v=2, loss_rate=0.20, jitter_ms=15.0, drop_delta=35, tx_bytes_mbps=18.0, samples=3
        )
        self.assertEqual(len(bo_res["healing_events"]), 1)
        self.assertEqual(bo_res["healing_events"][0]["status"], "HEALED")
        self.assertGreaterEqual(len(bo_res["rca_reports"]), 1)

        # Fail & restore link, then reset simulator
        state.fail_link(1, 2)
        restore_res = state.restore_link(1, 2)
        self.assertEqual(restore_res["restored"], "s1<->s2")
        reset_status = state.reset_simulator()
        self.assertEqual(reset_status["rca_reports_count"], 0)
        self.assertIn("FLOW-h1->h4", reset_status["active_flows"])

    def test_27_live_llm_lldp_and_wildcard_ipv4_drop_rejected(self) -> None:
        parser = IntentParser()
        verifier = RuleVerifier()
        engine = SelfHealingEngine(verifier=verifier, mode="P")
        populate_healing_engine_from_blueprint(engine)

        # 1. Unscoped blanket IPv4 DROP (only eth_type=0x0800) must be rejected by verifier
        blanket_res = verifier.verify_rule_set(
            candidate_rules=[
                CandidateFlowRule(
                    dpid=1,
                    priority=200,
                    match={"eth_type": 0x0800},
                    actions=[{"type": "DROP"}],
                    rule_id="BLANKET-IPV4-DROP",
                )
            ],
            topology_graph=engine.graph,
            hosts=engine.hosts,
            intent_action="BLOCK",
        )
        self.assertFalse(blanket_res.passed)
        self.assertTrue(
            any(v.invariant == "CONTROL_TRAFFIC_BLOCKED" for v in blanket_res.violations)
        )

        # 2. Live LLM attempting LLDP block (and trying to rewrite to eth_type=2048 on retry) must be rejected
        calls = []

        def fake_live_lldp(
            intent_text: str,
            topology_context: dict,
            error_feedback=None,
            attempt: int = 0,
            previous_output=None,
        ) -> dict:
            calls.append(attempt)
            parser.llm_client.last_backend_used = "ollama-live"
            if attempt == 0:
                return {
                    "category": "ACL",
                    "action": "BLOCK",
                    "priority": 200,
                    "candidate_rules": [
                        {
                            "dpid": 1,
                            "priority": 200,
                            "match": {"eth_type": 0x88CC},
                            "actions": [{"type": "DROP"}],
                        }
                    ],
                }
            return {
                "category": "ACL",
                "action": "BLOCK",
                "priority": 200,
                "candidate_rules": [
                    {
                        "dpid": 1,
                        "priority": 200,
                        "match": {"eth_type": 0x0800},
                        "actions": [{"type": "DROP"}],
                    }
                ],
            }

        parser.llm_client.query_json = fake_live_lldp  # type: ignore[method-assign]
        out = parser.translate_and_verify(
            "Block LLDP topology discovery packets 0x88cc on switch s1",
            verifier=verifier,
            healing_engine=engine,
            max_retries=3,
            use_verifier=True,
        )
        self.assertEqual(out["status"], "REJECTED_BY_VERIFIER")
        self.assertFalse(out["verification_passed"])
        self.assertEqual(verifier.get_total_installed_rules(), 0)
        # Immediate rejection on explicit LLDP control-plane violation (no wasted retries)
        self.assertEqual(calls, [0])

    def test_28_web_status_nonblocking_during_slow_llm(self) -> None:
        import threading
        import time
        from web.server import VeriHealWebState

        state = VeriHealWebState(offline_llm=True)
        started = threading.Event()
        release = threading.Event()

        def slow_llm(
            intent_text: str,
            topology_context: dict,
            error_feedback=None,
            attempt: int = 0,
            previous_output=None,
        ) -> dict:
            started.set()
            release.wait(timeout=2.0)
            state.controller.intent_parser.llm_client.last_backend_used = "ollama-live"
            return {"error": "UNSAFE_CONTROL_TRAFFIC", "candidate_rules": []}

        state.controller.intent_parser.llm_client.query_json = slow_llm  # type: ignore[method-assign]
        t = threading.Thread(
            target=state.apply_intent,
            args=("Block LLDP topology discovery packets 0x88cc on switch s1", True),
            daemon=True,
        )
        t.start()
        self.assertTrue(started.wait(timeout=1.0))

        t0 = time.perf_counter()
        st = state.get_status()
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        release.set()
        t.join(timeout=2.0)

        self.assertLess(elapsed_ms, 500.0)
        self.assertEqual(len(st["links"]), 5)
        self.assertGreaterEqual(len(st["telemetry_series"]), 1)


if __name__ == "__main__":
    unittest.main()
