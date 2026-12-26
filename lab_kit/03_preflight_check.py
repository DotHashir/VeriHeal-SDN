#!/usr/bin/env python3
"""
03_preflight_check.py — 15-Second Automated Hardware Smoke Test
---------------------------------------------------------------
Run this right after starting `01_setup_jetson.sh` and `02_setup_pi5.sh`
(or with `--dry-run` at home) BEFORE starting batch experiments E1–E3.

Checks:
  1. Controller REST API reachable (`/veriheal/status`)
  2. All 4 switches (`s1..s4`) and inter-switch links discovered via OpenFlow LLDP
  3. Live Ollama daemon online status & active model
  4. Verified Intent Compilation (`INSTALLED_VERIFIED`)
  5. Adversarial Control-Plane Protection (`REJECTED_BY_VERIFIER` on LLDP block)
"""

import argparse
import json
import os
import sys
import urllib.request

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))


def _http_json(url: str, method: str = "GET", payload: dict | None = None) -> dict:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"},
        method=method,
    )
    with urllib.request.urlopen(req, timeout=35.0) as resp:
        return json.loads(resp.read().decode("utf-8"))


def run_preflight(controller_url: str, dry_run: bool = False) -> int:
    print("=" * 72)
    print("  VeriHeal-SDN Lab Preflight Check")
    print("=" * 72)

    if dry_run:
        from veriheal.controller import VERIHEAL_INSTANCE_NAME, VeriHealController, VeriHealRestController
        from evaluation.demo_simulation import MockDatapath
        from veriheal.topology import populate_healing_engine_from_blueprint

        ctrl = VeriHealController()
        populate_healing_engine_from_blueprint(ctrl.healing_engine)
        for dpid in (1, 2, 3, 4):
            ctrl.datapaths[dpid] = MockDatapath(dpid)
        rest = VeriHealRestController(req=None, link=None, data={VERIHEAL_INSTANCE_NAME: ctrl})

        class _Req:
            def __init__(self, body_dict: dict | None = None) -> None:
                self.body = json.dumps(body_dict or {}).encode("utf-8")

        status = json.loads(rest.get_status(_Req()).body.decode("utf-8"))
        ok_intent = json.loads(
            rest.post_intent(_Req({"intent": "Prioritize VoIP traffic from h1 to h4"})).body.decode("utf-8")
        )
        bad_intent = json.loads(
            rest.post_intent(_Req({"intent": "Block LLDP frames 0x88cc on switch s1"})).body.decode("utf-8")
        )
        rest.post_mode(_Req({"mode": "P", "reset_state": True}))
    else:
        base = controller_url.rstrip("/")
        status = _http_json(f"{base}/veriheal/status")
        ok_intent = _http_json(
            f"{base}/veriheal/intent",
            method="POST",
            payload={"intent": "Prioritize VoIP traffic from h1 to h4", "use_verifier": True},
        )
        bad_intent = _http_json(
            f"{base}/veriheal/intent",
            method="POST",
            payload={"intent": "Block LLDP frames 0x88cc on switch s1", "use_verifier": True},
        )
        _http_json(f"{base}/veriheal/mode", method="POST", payload={"mode": "P", "reset_state": True})

    checks = [
        ("4 switches discovered (s1..s4)", sorted(status.get("switches", [])) == [1, 2, 3, 4]),
        ("Inter-switch links discovered (>= 10 directed edges)", len(status.get("links", [])) >= 10),
        ("Valid QoS intent verified & installed", ok_intent.get("verification_passed") is True),
        ("Unsafe LLDP block intercepted by RuleVerifier", bad_intent.get("verification_passed") is False),
    ]

    ollama_online = bool(status.get("ollama_online", False))
    print(f"  Controller Mode : {status.get('mode')}")
    print(f"  Active LLM Model: {status.get('llm_model')} (Ollama Live: {ollama_online})")
    print(f"  Intent Backend  : {ok_intent.get('llm_backend', 'unknown')} ({ok_intent.get('translation_latency_ms')} ms)")
    print("-" * 72)

    all_passed = True
    for label, passed in checks:
        tag = "[PASS]" if passed else "[FAIL]"
        print(f"  {tag} {label}")
        if not passed:
            all_passed = False

    if not ollama_online and not dry_run:
        print("  [WARN] Ollama daemon is currently OFFLINE — controller is using offline-emulator.")
        print("         Start `ollama serve` on the Jetson before running Experiment E1!")

    print("=" * 72)
    return 0 if all_passed else 1


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="VeriHeal-SDN Hardware Preflight Smoke Test")
    ap.add_argument("--controller-url", default="http://127.0.0.1:8080", help="Controller REST base URL")
    ap.add_argument("--dry-run", action="store_true", help="Run locally in-memory without live Ryu")
    args = ap.parse_args()
    sys.exit(run_preflight(args.controller_url, dry_run=args.dry_run))
