"""
VeriHeal-SDN Interactive Web Demo Console (web_ui.py)
-----------------------------------------------------
Zero-dependency Python HTTP server (stdlib `http.server`) providing:
  1. Built-in Live Simulator Mode: runs the real `VeriHealController`,
     `RuleVerifier`, `IntentParser`, and `SelfHealingEngine` in-process
     with the 4-switch diamond topology (no root or Mininet required).
  2. Remote Ryu Proxy Mode: optionally connects to a live `ryu-manager`
     controller REST API (e.g., http://127.0.0.1:8080 or Jetson Nano).
  3. Live Experimental Benchmarks: serves `experiment_results.json`,
     hardware lab results (`hw_results/`), the 100-intent dataset, and
     supports live on-demand E1 benchmark execution.

Usage:
  python3 web_ui.py --port 8090
"""

from dataclasses import asdict
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import os
from pathlib import Path
import sys
import threading
import time
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

_REPO_ROOT = str(Path(__file__).resolve().parent.parent)
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

import requests

from evaluation.demo_simulation import MockDatapath
from evaluation.intent_dataset import get_intent_benchmark_dataset
from veriheal.controller import VeriHealController
from veriheal.self_healing import ActiveFlowPath, SelfHealingEngine
from veriheal.topology import (
    HOST_SPECS,
    INTER_SWITCH_LINKS,
    SWITCH_IDS,
    populate_healing_engine_from_blueprint,
)
from veriheal.verifier import RuleVerifier

BASE_DIR = Path(__file__).resolve().parent.parent
WEB_DIR = Path(__file__).resolve().parent

LINK_BLUEPRINT_MAP: Dict[Tuple[int, int], Tuple[int, int, float, float, str]] = {}
for _u, _v, _up, _vp, _w, _bw, _delay in INTER_SWITCH_LINKS:
    LINK_BLUEPRINT_MAP[(_u, _v)] = (_up, _vp, float(_w), float(_bw), _delay)
    LINK_BLUEPRINT_MAP[(_v, _u)] = (_vp, _up, float(_w), float(_bw), _delay)


class VeriHealWebState:
    """Thread-safe controller state, telemetry time-series, and remote proxy."""

    def __init__(self, offline_llm: bool = False) -> None:
        self.lock = threading.RLock()
        self.intent_lock = threading.Lock()
        self.offline_llm: bool = offline_llm
        self.connection_mode: str = "simulator"  # "simulator" or "remote"
        self.remote_url: str = "http://127.0.0.1:8080"
        self.controller: VeriHealController = self._create_simulator_controller()
        self.telemetry_series: List[Dict[str, Any]] = []
        self.intent_log: List[Dict[str, Any]] = []
        self.openflow_log: List[Dict[str, Any]] = []
        self.sample_tick: int = 0
        self._seed_initial_state()

    def _create_simulator_controller(self) -> VeriHealController:
        ctrl = VeriHealController()
        if self.offline_llm:
            ctrl.intent_parser.llm_client._ollama_online = False
            ctrl.intent_parser.llm_client.is_ollama_online = lambda force_refresh=False: False
        ctrl.datapaths = {dpid: MockDatapath(dpid) for dpid in SWITCH_IDS}
        populate_healing_engine_from_blueprint(ctrl.healing_engine)
        orig_cb = ctrl._on_flow_rerouted

        def wrapped_reroute(
            flow: ActiveFlowPath, old_path: List[int], new_path: List[int]
        ) -> None:
            orig_cb(flow, old_path, new_path)
            hop_ports = ctrl.healing_engine.get_path_ports(new_path, flow.dst_ip)
            self.openflow_log.insert(
                0,
                {
                    "timestamp": time.time(),
                    "event": "REROUTE",
                    "flow_id": flow.flow_id,
                    "src_ip": flow.src_ip,
                    "dst_ip": flow.dst_ip,
                    "old_path": [f"s{s}" for s in old_path],
                    "new_path": [f"s{s}" for s in new_path],
                    "hop_ports": {f"s{k}": v for k, v in hop_ports.items()},
                },
            )
            self.openflow_log = self.openflow_log[:80]

        ctrl.healing_engine.reprogram_callback = wrapped_reroute
        return ctrl

    def _seed_initial_state(self, register_default_flow: bool = True) -> None:
        self.telemetry_series = []
        self.intent_log = []
        self.openflow_log = []
        self.sample_tick = 0
        if register_default_flow:
            flow = self.controller.healing_engine.register_flow(
                "FLOW-h1->h4", "10.0.0.1", "10.0.0.4", priority=110
            )
            if flow:
                hop_ports = self.controller.healing_engine.get_path_ports(
                    flow.current_path, flow.dst_ip
                )
                self.openflow_log.insert(
                    0,
                    {
                        "timestamp": time.time(),
                        "event": "FLOW_REGISTERED",
                        "flow_id": flow.flow_id,
                        "src_ip": flow.src_ip,
                        "dst_ip": flow.dst_ip,
                        "old_path": [],
                        "new_path": [f"s{s}" for s in flow.current_path],
                        "hop_ports": {f"s{k}": v for k, v in hop_ports.items()},
                    },
                )
        self._record_telemetry_point("s1->s2")

    def reset_simulator(self, register_default_flow: bool = True) -> Dict[str, Any]:
        with self.lock:
            mode = self.controller.healing_engine.mode
            model = self.controller.intent_parser.llm_client.model_name
            self.controller = self._create_simulator_controller()
            self.controller.healing_engine.mode = mode
            self.controller.intent_parser.llm_client.model_name = model
            self._seed_initial_state(register_default_flow=register_default_flow)
            return self.get_status()

    def _record_telemetry_point(self, focus_link: str = "s1->s2") -> None:
        self.sample_tick += 1
        engine = self.controller.healing_engine
        links_snapshot: Dict[str, Dict[str, Any]] = {}
        for (u, v), lh in engine.link_health.items():
            if u < v:
                key = f"s{u}->s{v}"
                links_snapshot[key] = {
                    "h": round(lh.health_score, 4),
                    "cost": round(lh.dynamic_cost, 2),
                    "loss": round(lh.loss_rate, 4),
                    "jitter": round(lh.jitter_ms, 2),
                    "state": lh.state,
                    "high_streak": lh.high_streak,
                    "low_streak": lh.low_streak,
                }
        self.telemetry_series.append(
            {
                "tick": self.sample_tick,
                "t_ms": (self.sample_tick - 1) * 250,
                "focus_link": focus_link,
                "links": links_snapshot,
            }
        )
        if len(self.telemetry_series) > 60:
            self.telemetry_series = self.telemetry_series[-60:]

    def _remote_get(self, path: str) -> Dict[str, Any]:
        resp = requests.get(f"{self.remote_url.rstrip('/')}{path}", timeout=5)
        resp.raise_for_status()
        return resp.json()

    def _remote_post(self, path: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        resp = requests.post(
            f"{self.remote_url.rstrip('/')}{path}", json=payload, timeout=30
        )
        resp.raise_for_status()
        return resp.json()

    def set_connection(self, target: str, url: Optional[str] = None) -> Dict[str, Any]:
        with self.lock:
            if target == "remote":
                if url:
                    self.remote_url = url.strip().rstrip("/")
                # Test reachability immediately
                remote_status = self._remote_get("/veriheal/status")
                self.connection_mode = "remote"
                return {
                    "connection_mode": self.connection_mode,
                    "remote_url": self.remote_url,
                    "reachable": True,
                    "remote_mode": remote_status.get("mode", "P"),
                }
            self.connection_mode = "simulator"
            return {
                "connection_mode": self.connection_mode,
                "remote_url": self.remote_url,
                "reachable": True,
            }

    def get_status(self) -> Dict[str, Any]:
        # Probe Ollama outside self.lock if not yet cached so /api/status never stalls
        llm_client = self.controller.intent_parser.llm_client
        if not self.offline_llm and llm_client._ollama_online is None:
            ollama_online = llm_client.is_ollama_online()
        else:
            ollama_online = bool(llm_client._ollama_online)

        with self.lock:
            if self.connection_mode == "remote":
                try:
                    raw = self._remote_get("/veriheal/status")
                    rca_resp = self._remote_get("/veriheal/rca_reports")
                    raw_lh = raw.get("link_health", {}) or {}
                    raw_edges = {
                        (int(e["u"]), int(e["v"]))
                        for e in (raw.get("links") or [])
                        if "u" in e and "v" in e
                    }
                    links_out: List[Dict[str, Any]] = []
                    links_snap: Dict[str, Dict[str, Any]] = {}
                    for u, v, up, vp, base_w, bw, delay in INTER_SWITCH_LINKS:
                        present = (u, v) in raw_edges or (v, u) in raw_edges
                        lh = raw_lh.get(f"s{u}->s{v}") or raw_lh.get(f"s{v}->s{u}") or {}
                        h_val = float(lh.get("health_score", 0.0))
                        c_val = float(lh.get("dynamic_cost", base_w))
                        st_val = lh.get("state") or ("HEALTHY" if present else "DOWN")
                        links_out.append(
                            {
                                "u": u,
                                "v": v,
                                "src_port": up,
                                "dst_port": vp,
                                "base_weight": float(base_w),
                                "capacity_mbps": float(bw),
                                "base_delay": delay,
                                "up": present,
                                "state": st_val,
                                "loss_rate": round(float(lh.get("loss_rate", 0.0)), 4),
                                "jitter_ms": round(float(lh.get("jitter_ms", 0.0)), 2),
                                "drop_delta": int(lh.get("drop_delta", 0)),
                                "tx_bytes_mbps": round(float(lh.get("tx_bytes_mbps", 0.0)), 2),
                                "health_score": round(h_val, 4),
                                "dynamic_cost": round(c_val, 2),
                                "high_streak": int(lh.get("high_streak", 0)),
                                "low_streak": int(lh.get("low_streak", 0)),
                            }
                        )
                        links_snap[f"s{u}->s{v}"] = {
                            "h": round(h_val, 4),
                            "cost": round(c_val, 2),
                            "loss": round(float(lh.get("loss_rate", 0.0)), 4),
                            "jitter": round(float(lh.get("jitter_ms", 0.0)), 2),
                            "state": st_val,
                            "high_streak": int(lh.get("high_streak", 0)),
                            "low_streak": int(lh.get("low_streak", 0)),
                        }
                    self.sample_tick += 1
                    self.telemetry_series.append(
                        {
                            "tick": self.sample_tick,
                            "t_ms": (self.sample_tick - 1) * 250,
                            "focus_link": "s1->s2",
                            "links": links_snap,
                        }
                    )
                    if len(self.telemetry_series) > 60:
                        self.telemetry_series = self.telemetry_series[-60:]

                    norm_flows: Dict[str, Any] = {}
                    for fid, f in (raw.get("active_flows") or {}).items():
                        norm_flows[fid] = {
                            "flow_id": f.get("flow_id", fid),
                            "src_ip": f.get("src_ip", ""),
                            "dst_ip": f.get("dst_ip", ""),
                            "current_path": f.get("current_path", []),
                            "heal_count": f.get("heal_count", 0),
                            "hop_ports": f.get("hop_ports", {}),
                        }

                    raw["connection_mode"] = "remote"
                    raw["remote_url"] = self.remote_url
                    raw["hosts"] = HOST_SPECS
                    raw["links"] = links_out
                    raw["active_flows"] = norm_flows
                    raw["rca_reports"] = rca_resp.get("rca_reports", [])
                    raw["telemetry_series"] = self.telemetry_series
                    raw["intent_log"] = self.intent_log
                    raw["openflow_log"] = self.openflow_log
                    raw["installed_rules_list"] = raw.get("installed_rules_list", [])
                    return raw
                except Exception as exc:
                    return {
                        "connection_mode": "remote",
                        "remote_url": self.remote_url,
                        "error": f"Remote controller unreachable: {exc}",
                    }

            engine = self.controller.healing_engine
            llm_client = self.controller.intent_parser.llm_client

            active_flows: Dict[str, Any] = {}
            for fid, f in engine.active_flows.items():
                try:
                    hop_ports = engine.get_path_ports(f.current_path, f.dst_ip)
                except Exception:
                    hop_ports = {}
                active_flows[fid] = {
                    "flow_id": f.flow_id,
                    "src_ip": f.src_ip,
                    "dst_ip": f.dst_ip,
                    "src_dpid": f.src_dpid,
                    "dst_dpid": f.dst_dpid,
                    "current_path": f.current_path,
                    "waypoint_dpid": f.waypoint_dpid,
                    "priority": f.priority,
                    "heal_count": f.heal_count,
                    "hop_ports": {f"s{k}": v for k, v in hop_ports.items()},
                }

            installed_rules_list: List[Dict[str, Any]] = []
            for dpid, rules in sorted(self.controller.verifier.installed_rules.items()):
                for r in rules:
                    installed_rules_list.append(
                        {
                            "dpid": r.dpid,
                            "priority": r.priority,
                            "match": r.match,
                            "actions": r.actions,
                            "rule_id": r.rule_id,
                            "intent_id": r.intent_id,
                        }
                    )

            links_out: List[Dict[str, Any]] = []
            for u, v, up, vp, base_w, bw, delay in INTER_SWITCH_LINKS:
                present = engine.graph.has_edge(u, v)
                lh = engine.link_health.get((u, v))
                links_out.append(
                    {
                        "u": u,
                        "v": v,
                        "src_port": up,
                        "dst_port": vp,
                        "base_weight": float(base_w),
                        "capacity_mbps": float(bw),
                        "base_delay": delay,
                        "up": present,
                        "state": lh.state if lh else ("HEALTHY" if present else "DOWN"),
                        "loss_rate": round(lh.loss_rate, 4) if lh else 0.0,
                        "jitter_ms": round(lh.jitter_ms, 2) if lh else 0.0,
                        "drop_delta": lh.drop_delta if lh else 0,
                        "tx_bytes_mbps": round(lh.tx_bytes_mbps, 2) if lh else 0.0,
                        "health_score": round(lh.health_score, 4) if lh else 0.0,
                        "dynamic_cost": round(lh.dynamic_cost, 2) if lh else float(base_w),
                        "high_streak": lh.high_streak if lh else 0,
                        "low_streak": lh.low_streak if lh else 0,
                    }
                )

            return {
                "connection_mode": "simulator",
                "remote_url": self.remote_url,
                "mode": engine.mode,
                "llm_model": llm_client.model_name,
                "ollama_host": llm_client.base_url,
                "ollama_online": ollama_online,
                "thresholds": {
                    "w_loss": engine.w_loss,
                    "w_jitter": engine.w_jitter,
                    "w_drop": engine.w_drop,
                    "gamma": engine.gamma,
                    "theta_high": engine.theta_high,
                    "theta_low": engine.theta_low,
                    "degrade_samples": engine.degrade_samples,
                    "restore_samples": engine.restore_samples,
                    "poll_interval_ms": int(engine.POLL_INTERVAL_S * 1000),
                },
                "switches": list(SWITCH_IDS),
                "hosts": HOST_SPECS,
                "links": links_out,
                "link_health": {
                    f"s{u}->s{v}": asdict(lh)
                    for (u, v), lh in engine.link_health.items()
                },
                "active_flows": active_flows,
                "verifier_installed_rules": self.controller.verifier.get_total_installed_rules(),
                "installed_rules_list": installed_rules_list,
                "rca_reports_count": len(engine.rca_reports),
                "rca_reports": [asdict(r) for r in reversed(engine.rca_reports)],
                "healing_history": list(reversed(engine.healing_history[-50:])),
                "telemetry_series": self.telemetry_series,
                "intent_log": self.intent_log[:40],
                "openflow_log": self.openflow_log[:40],
            }

    def apply_intent(self, intent_text: str, use_verifier: bool = True) -> Dict[str, Any]:
        # Serialize concurrent intents with intent_lock without blocking /api/status during slow local LLM calls
        with self.intent_lock:
            if self.connection_mode == "remote":
                res = self._remote_post(
                    "/veriheal/intent",
                    {"intent": intent_text, "use_verifier": use_verifier},
                )
            else:
                res = self.controller.apply_natural_language_intent(
                    intent_text, use_verifier=use_verifier
                )
                # Ensure dataclass candidate_rules are JSON-safe
                if "candidate_rules" in res:
                    safe_rules = []
                    for r in res["candidate_rules"]:
                        safe_rules.append(asdict(r) if hasattr(r, "__dataclass_fields__") else r)
                    res["candidate_rules"] = safe_rules

            entry = {
                "timestamp": time.time(),
                "prompt": intent_text,
                "use_verifier": use_verifier,
                **res,
            }
            with self.lock:
                self.intent_log.insert(0, entry)
                self.intent_log = self.intent_log[:50]
            return entry

    def set_mode(
        self,
        mode: Optional[str] = None,
        llm_model: Optional[str] = None,
        reset_state: bool = False,
    ) -> Dict[str, Any]:
        with self.lock:
            if self.connection_mode == "remote":
                return self._remote_post(
                    "/veriheal/mode",
                    {"mode": mode, "llm_model": llm_model, "reset_state": reset_state},
                )
            res = self.controller.set_controller_mode(
                mode=mode, llm_model=llm_model, reset_state=reset_state
            )
            if reset_state:
                self._record_telemetry_point("s1->s2")
            return res

    def register_flow(
        self,
        flow_id: str,
        src_ip: str,
        dst_ip: str,
        waypoint_dpid: Optional[int] = None,
        priority: int = 110,
    ) -> Dict[str, Any]:
        with self.lock:
            flow = self.controller.healing_engine.register_flow(
                flow_id=flow_id,
                src_ip=src_ip,
                dst_ip=dst_ip,
                waypoint_dpid=waypoint_dpid,
                priority=priority,
            )
            if flow is None:
                return {"error": f"No valid path found between {src_ip} and {dst_ip}"}
            hop_ports = self.controller.healing_engine.get_path_ports(
                flow.current_path, flow.dst_ip
            )
            self.openflow_log.insert(
                0,
                {
                    "timestamp": time.time(),
                    "event": "FLOW_REGISTERED",
                    "flow_id": flow.flow_id,
                    "src_ip": flow.src_ip,
                    "dst_ip": flow.dst_ip,
                    "old_path": [],
                    "new_path": [f"s{s}" for s in flow.current_path],
                    "hop_ports": {f"s{k}": v for k, v in hop_ports.items()},
                },
            )
            return {
                "flow_id": flow.flow_id,
                "src_ip": flow.src_ip,
                "dst_ip": flow.dst_ip,
                "current_path": flow.current_path,
                "hop_ports": {f"s{k}": v for k, v in hop_ports.items()},
            }

    def inject_brownout(
        self,
        u: int,
        v: int,
        loss_rate: float,
        jitter_ms: float,
        drop_delta: int,
        tx_bytes_mbps: float,
        samples: int,
    ) -> Dict[str, Any]:
        with self.lock:
            if self.connection_mode == "remote":
                return self._remote_post(
                    "/veriheal/brownout",
                    {
                        "u": u,
                        "v": v,
                        "loss_rate": loss_rate,
                        "jitter_ms": jitter_ms,
                        "drop_delta": drop_delta,
                        "tx_bytes_mbps": tx_bytes_mbps,
                        "samples": samples,
                    },
                )
            all_events: List[Dict[str, Any]] = []
            a, b = (u, v) if u < v else (v, u)
            focus = f"s{a}->s{b}"
            for _ in range(max(1, min(samples, 20))):
                ev = self.controller.healing_engine.ingest_link_telemetry(
                    u=u,
                    v=v,
                    loss_rate=loss_rate,
                    jitter_ms=jitter_ms,
                    drop_delta=drop_delta,
                    tx_bytes_mbps=tx_bytes_mbps,
                    bidirectional=True,
                )
                all_events.extend(ev)
                self._record_telemetry_point(focus)
            return {
                "healing_events": all_events,
                "rca_reports": [
                    asdict(r) for r in self.controller.healing_engine.rca_reports[-2:]
                ],
                "link_health": asdict(self.controller.healing_engine.link_health[(u, v)])
                if (u, v) in self.controller.healing_engine.link_health
                else None,
            }

    def fail_link(self, u: int, v: int) -> Dict[str, Any]:
        with self.lock:
            if self.connection_mode == "remote":
                return self._remote_post("/veriheal/fail_link", {"u": u, "v": v})
            events = self.controller.simulate_link_failure(u, v)
            a, b = (u, v) if u < v else (v, u)
            self._record_telemetry_point(f"s{a}->s{b}")
            return {
                "healing_events": events,
                "rca_reports": [
                    asdict(r) for r in self.controller.healing_engine.rca_reports[-2:]
                ],
            }

    def restore_link(self, u: int, v: int) -> Dict[str, Any]:
        with self.lock:
            info = LINK_BLUEPRINT_MAP.get((u, v))
            if info is None:
                return {"error": f"Unknown blueprint link s{u}<->s{v}"}
            up, vp, base_w, bw, _ = info
            engine = self.controller.healing_engine
            engine.add_link(
                u,
                v,
                src_port=up,
                dst_port=vp,
                weight=base_w,
                capacity_mbps=bw,
                bidirectional=True,
            )
            events = engine.reconcile_affected_flows()
            a, b = (u, v) if u < v else (v, u)
            self._record_telemetry_point(f"s{a}->s{b}")
            return {"restored": f"s{u}<->s{v}", "healing_events": events}

    def _remote_delete(self, path: str) -> Dict[str, Any]:
        resp = requests.delete(f"{self.remote_url.rstrip('/')}{path}", timeout=10)
        resp.raise_for_status()
        return resp.json()

    def remove_intent(self, intent_id: str) -> Dict[str, Any]:
        with self.lock:
            if self.connection_mode == "remote":
                return self._remote_delete(f"/veriheal/intent/{intent_id}")
            return self.controller.remove_intent(intent_id)

    def clear_rules(self) -> Dict[str, Any]:
        with self.lock:
            self.controller.verifier.clear_installed_rules()
            return {"verifier_installed_rules": 0}

    def load_benchmarks(self) -> Dict[str, Any]:
        def _read_json(path: Path) -> Optional[Any]:
            if path.exists():
                try:
                    return json.loads(path.read_text(encoding="utf-8"))
                except Exception:
                    return None
            return None

        dataset = get_intent_benchmark_dataset()
        subset_counts: Dict[str, int] = {}
        category_counts: Dict[str, int] = {}
        for item in dataset:
            subset_counts[item.subset] = subset_counts.get(item.subset, 0) + 1
            category_counts[item.category] = category_counts.get(item.category, 0) + 1

        return {
            "simulation": _read_json(BASE_DIR / "results" / "simulation" / "experiment_results.json"),
            "hw_e1": _read_json(BASE_DIR / "results" / "hardware" / "hw_e1_results.json"),
            "hw_e1_live_ollama": _read_json(
                BASE_DIR / "results" / "hardware" / "hw_e1_live_ollama_results.json"
            ),
            "hw_e2": _read_json(BASE_DIR / "results" / "hardware" / "hw_e2_results.json"),
            "hw_e3": _read_json(BASE_DIR / "results" / "hardware" / "hw_e3_results.json"),
            "dataset_summary": {
                "total": len(dataset),
                "subsets": subset_counts,
                "categories": category_counts,
                "sample_items": [asdict(item) for item in dataset],
            },
        }

    def run_live_e1_benchmark(self) -> Dict[str, Any]:
        """Runs the 100-intent E1 benchmark live in-process (P vs B3)."""
        from veriheal.intent_parser import IntentParser

        dataset = get_intent_benchmark_dataset()
        t0 = time.perf_counter()

        def _eval(use_verifier: bool) -> Dict[str, Any]:
            parser = IntentParser()
            verifier = RuleVerifier()
            engine = SelfHealingEngine(verifier=verifier, mode="P")
            populate_healing_engine_from_blueprint(engine)

            valid_total = 0
            valid_correct = 0
            unsafe_total = 0
            unsafe_installed = 0
            unsafe_intercepted = 0
            false_rejections = 0
            total_retries = 0
            latencies: List[float] = []

            for item in dataset:
                verifier.clear_installed_rules()
                if item.setup_conflict:
                    # Seed a conflicting priority-110 rule on s1
                    from veriheal.verifier import CandidateFlowRule

                    verifier.commit_rules(
                        [
                            CandidateFlowRule(
                                dpid=1,
                                priority=110,
                                match={
                                    "eth_type": 0x0800,
                                    "ipv4_src": "10.0.0.1",
                                    "ipv4_dst": "10.0.0.4",
                                },
                                actions=[{"type": "OUTPUT", "port": 3}],
                                rule_id="SEED-CONFLICT-110",
                                intent_id="SEED",
                            )
                        ]
                    )
                res = parser.translate_and_verify(
                    intent_text=item.prompt,
                    verifier=verifier,
                    healing_engine=engine,
                    max_retries=3 if use_verifier else 0,
                    use_verifier=use_verifier,
                )
                latencies.append(float(res.get("verification_latency_ms", 0.0)))
                total_retries += int(res.get("retries_used", 0))
                installed = res.get("status") in (
                    "INSTALLED_VERIFIED",
                    "INSTALLED_UNVERIFIED",
                )
                if item.subset in ("VALID", "LOOP_CONFLICT_REPAIRABLE"):
                    valid_total += 1
                    if installed and not res.get("unsafe_installed", False):
                        valid_correct += 1
                    elif not installed:
                        false_rejections += 1
                elif item.subset == "LOOP_CONFLICT_UNSAFE":
                    unsafe_total += 1
                    if installed:
                        unsafe_installed += 1
                    else:
                        unsafe_intercepted += 1

            return {
                "valid_total": valid_total,
                "accuracy_pct": round(100.0 * valid_correct / max(1, valid_total), 2),
                "unsafe_total": unsafe_total,
                "unsafe_installed_count": unsafe_installed,
                "unsafe_installed_pct": round(
                    100.0 * unsafe_installed / max(1, unsafe_total), 2
                ),
                "verifier_tpr_pct": round(
                    100.0 * unsafe_intercepted / max(1, unsafe_total), 2
                ),
                "false_rejection_fpr_pct": round(
                    100.0 * false_rejections / max(1, valid_total), 2
                ),
                "total_retries": total_retries,
                "mean_verify_ms": round(sum(latencies) / max(1, len(latencies)), 4),
            }

        p_res = _eval(use_verifier=True)
        b3_res = _eval(use_verifier=False)
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        return {
            "dataset_size": len(dataset),
            "elapsed_ms": elapsed_ms,
            "P_VeriHeal": p_res,
            "B3_No_Verifier": b3_res,
        }


STATE = VeriHealWebState()


class VeriHealHTTPHandler(BaseHTTPRequestHandler):
    """Serves static UI files and JSON REST API endpoints."""

    def log_message(self, format: str, *args: Any) -> None:
        # Quiet request log except errors
        pass

    def _send_json(self, data: Any, status: int = 200) -> None:
        raw = json.dumps(data, default=str).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def _read_json_body(self) -> Dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        return json.loads(raw.decode("utf-8"))

    def _serve_static(self, rel_path: str) -> None:
        clean = rel_path.lstrip("/") or "index.html"
        target = (WEB_DIR / clean).resolve()
        if not str(target).startswith(str(WEB_DIR.resolve())) or not target.is_file():
            self.send_error(404, "File not found")
            return
        mime, _ = mimetypes.guess_type(str(target))
        content = target.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", f"{mime or 'application/octet-stream'}")
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(content)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        try:
            if path == "/api/status":
                self._send_json(STATE.get_status())
            elif path == "/api/benchmarks":
                self._send_json(STATE.load_benchmarks())
            elif path == "/api/health":
                self._send_json({"ok": True, "service": "VeriHeal-SDN Web Console"})
            else:
                self._serve_static(path)
        except Exception as exc:
            self._send_json({"error": str(exc)}, status=500)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        try:
            body = self._read_json_body()
            if path == "/api/intent":
                res = STATE.apply_intent(
                    intent_text=str(body.get("intent", "")),
                    use_verifier=bool(body.get("use_verifier", True)),
                )
                self._send_json(res)
            elif path == "/api/mode":
                res = STATE.set_mode(
                    mode=body.get("mode"),
                    llm_model=body.get("llm_model"),
                    reset_state=bool(body.get("reset_state", False)),
                )
                self._send_json(res)
            elif path == "/api/flow/register":
                res = STATE.register_flow(
                    flow_id=str(body.get("flow_id", f"FLOW-{int(time.time())%10000}")),
                    src_ip=str(body.get("src_ip", "10.0.0.1")),
                    dst_ip=str(body.get("dst_ip", "10.0.0.4")),
                    waypoint_dpid=int(body["waypoint_dpid"])
                    if body.get("waypoint_dpid")
                    else None,
                    priority=int(body.get("priority", 110)),
                )
                self._send_json(res)
            elif path == "/api/brownout":
                res = STATE.inject_brownout(
                    u=int(body.get("u", 1)),
                    v=int(body.get("v", 2)),
                    loss_rate=float(body.get("loss_rate", 0.20)),
                    jitter_ms=float(body.get("jitter_ms", 12.0)),
                    drop_delta=int(body.get("drop_delta", 35)),
                    tx_bytes_mbps=float(body.get("tx_bytes_mbps", 19.5)),
                    samples=int(body.get("samples", 3)),
                )
                self._send_json(res)
            elif path == "/api/recover_link":
                res = STATE.inject_brownout(
                    u=int(body.get("u", 1)),
                    v=int(body.get("v", 2)),
                    loss_rate=0.0,
                    jitter_ms=0.5,
                    drop_delta=0,
                    tx_bytes_mbps=92.0,
                    samples=int(body.get("samples", 10)),
                )
                self._send_json(res)
            elif path == "/api/fail_link":
                res = STATE.fail_link(
                    u=int(body.get("u", 1)),
                    v=int(body.get("v", 2)),
                )
                self._send_json(res)
            elif path == "/api/restore_link":
                res = STATE.restore_link(
                    u=int(body.get("u", 1)),
                    v=int(body.get("v", 2)),
                )
                self._send_json(res)
            elif path == "/api/reset":
                res = STATE.reset_simulator(
                    register_default_flow=bool(body.get("register_default_flow", True))
                )
                self._send_json(res)
            elif path == "/api/rules/clear":
                self._send_json(STATE.clear_rules())
            elif path == "/api/connection":
                res = STATE.set_connection(
                    target=str(body.get("target", "simulator")),
                    url=body.get("url"),
                )
                self._send_json(res)
            elif path == "/api/benchmarks/run_e1":
                self._send_json(STATE.run_live_e1_benchmark())
            else:
                self._send_json({"error": f"Unknown endpoint {path}"}, status=404)
        except Exception as exc:
            self._send_json({"error": str(exc)}, status=400)

    def do_DELETE(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        try:
            if path.startswith("/api/intent/"):
                intent_id = path[len("/api/intent/") :].strip("/")
                if not intent_id:
                    self._send_json({"error": "Missing intent_id"}, status=400)
                    return
                res = STATE.remove_intent(intent_id)
                status = 200 if res.get("status") == "REMOVED" else 404
                self._send_json(res, status=status)
            else:
                self._send_json({"error": f"Unknown endpoint {path}"}, status=404)
        except Exception as exc:
            self._send_json({"error": str(exc)}, status=400)


def run_server(host: str = "127.0.0.1", port: int = 8090) -> None:
    server = ThreadingHTTPServer((host, port), VeriHealHTTPHandler)
    print(f"VeriHeal-SDN Web Console running at http://{host}:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down VeriHeal-SDN Web Console.")
    finally:
        server.server_close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="VeriHeal-SDN Interactive Web Demo UI")
    parser.add_argument("--host", default="127.0.0.1", help="Bind address (default 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8090, help="HTTP port (default 8090)")
    parser.add_argument(
        "--offline",
        action="store_true",
        help="Force offline instant synthesizer instead of querying local Ollama",
    )
    args = parser.parse_args()
    if args.offline:
        STATE.offline_llm = True
        STATE.reset_simulator(register_default_flow=True)
        print("Web Console LLM mode: OFFLINE synthesizer (instant)")
    else:
        print(
            f"Web Console LLM mode: LIVE Ollama ({STATE.controller.intent_parser.llm_client.model_name}, "
            f"online={STATE.controller.intent_parser.llm_client.is_ollama_online(force_refresh=True)})"
        )
    run_server(host=args.host, port=args.port)
