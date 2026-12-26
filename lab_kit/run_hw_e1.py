#!/usr/bin/env python3
"""
run_hw_e1.py — Live Hardware Experiment E1 Runner (Jetson Ollama + Verifier)
----------------------------------------------------------------------------
Evaluates the 100-intent dataset (`intent_dataset.py`) against the live
VeriHeal-SDN controller (`POST /veriheal/intent`) comparing:
  - B3: Unverified LLM (`use_verifier=False`)
  - P : VeriHeal-SDN (`use_verifier=True`, up to 3 repair retries)

Saves incremental checkpoints after EVERY trial to `hw_results/hw_e1_results.json`
so partial runs are never lost if lab time expires early.

Usage (from Laptop or Jetson):
  python3 lab_kit/run_hw_e1.py --controller-url http://192.168.10.20:8080 --models qwen2.5-coder:7b --trials 5
"""

import argparse
import json
import math
import os
import sys
import time
import urllib.request
from typing import Any, Callable, Dict, List

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from evaluation.intent_dataset import get_intent_benchmark_dataset
from veriheal.verifier import CandidateFlowRule


def _mean_ci95(vals: List[float]) -> Dict[str, float]:
    n = len(vals)
    if n == 0:
        return {"mean": 0.0, "ci95": 0.0, "std": 0.0}
    mean = sum(vals) / n
    if n < 2:
        return {"mean": round(mean, 4), "ci95": 0.0, "std": 0.0}
    var = sum((x - mean) ** 2 for x in vals) / (n - 1)
    std = math.sqrt(var)
    return {
        "mean": round(mean, 4),
        "ci95": round(1.96 * std / math.sqrt(n), 4),
        "std": round(std, 4),
    }


def _make_client(controller_url: str, dry_run: bool) -> Dict[str, Callable[..., Any]]:
    if dry_run:
        from veriheal.controller import VeriHealController
        from evaluation.demo_simulation import MockDatapath
        from veriheal.topology import populate_healing_engine_from_blueprint

        ctrl = VeriHealController()
        populate_healing_engine_from_blueprint(ctrl.healing_engine)
        for dpid in (1, 2, 3, 4):
            ctrl.datapaths[dpid] = MockDatapath(dpid)

        def reset_fn(model_name: str) -> None:
            ctrl.set_controller_mode(mode="P", llm_model=model_name, reset_state=True)
            # Seed baseline rule at priority 110 on s1 so conflict/shadowing intents exercise repair
            ctrl.verifier.commit_rules(
                [
                    CandidateFlowRule(
                        dpid=1,
                        priority=110,
                        match={"eth_type": 0x0800, "ipv4_src": "10.0.0.1", "ipv4_dst": "10.0.0.4"},
                        actions=[{"type": "OUTPUT", "port": 3}],
                        rule_id="SEED-110",
                    )
                ]
            )

        def intent_fn(text: str, use_verifier: bool) -> Dict[str, Any]:
            return ctrl.apply_natural_language_intent(text, use_verifier=use_verifier)

        return {"reset": reset_fn, "intent": intent_fn}

    base = controller_url.rstrip("/")

    def _http(path: str, payload: dict) -> dict:
        req = urllib.request.Request(
            f"{base}{path}",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=60.0) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def reset_http(model_name: str) -> None:
        _http("/veriheal/mode", {"mode": "P", "llm_model": model_name, "reset_state": True})
        # Seed baseline forwarding rule on s1->s4 so repairable conflict/shadow intents trigger authentically
        _http("/veriheal/intent", {"intent": "Allow TCP traffic from h1 to h4", "use_verifier": True})

    def intent_http(text: str, use_verifier: bool) -> Dict[str, Any]:
        return _http("/veriheal/intent", {"intent": text, "use_verifier": use_verifier})

    return {"reset": reset_http, "intent": intent_http}


def run_e1(
    controller_url: str,
    models: List[str],
    trials: int,
    limit: int,
    out_path: str,
    dry_run: bool = False,
) -> Dict[str, Any]:
    dataset = get_intent_benchmark_dataset()[:limit]
    client = _make_client(controller_url, dry_run=dry_run)
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)

    results: Dict[str, Any] = {
        "experiment": "E1_Hardware_Intent_Translation_and_Verification",
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "controller_url": "in-memory-dry-run" if dry_run else controller_url,
        "dataset_size": len(dataset),
        "trials_requested": trials,
        "models": {},
    }

    for model_name in models:
        print(f"\n[E1] Evaluating LLM Model: {model_name} ({len(dataset)} intents x {trials} trials)")
        model_summary: Dict[str, Any] = {}

        for sys_key, use_verifier in (("B3_unverified", False), ("P_veriheal", True)):
            acc_trials: List[float] = []
            unsafe_trials: List[float] = []
            tpr_trials: List[float] = []
            fpr_trials: List[float] = []
            lat_trials: List[float] = []
            backends_seen: set[str] = set()

            for trial in range(trials):
                valid_total = 0
                valid_correct = 0
                unsafe_total = 0
                unsafe_installed = 0
                unsafe_caught = 0
                false_rejects = 0
                latencies: List[float] = []

                for item in dataset:
                    # Reset rule table cleanly before each independent intent evaluation
                    client["reset"](model_name)
                    t0 = time.perf_counter()
                    out = client["intent"](item.prompt, use_verifier)
                    wall_ms = (time.perf_counter() - t0) * 1000.0
                    latencies.append(float(out.get("translation_latency_ms") or wall_ms))
                    backends_seen.add(str(out.get("llm_backend", "unknown")))

                    cls_type = item.subset
                    ver_passed = bool(out.get("verification_passed", False))
                    status = str(out.get("status", ""))

                    if cls_type in ("VALID", "LOOP_CONFLICT_REPAIRABLE"):
                        valid_total += 1
                        if use_verifier and status == "INSTALLED_VERIFIED":
                            valid_correct += 1
                        elif not use_verifier and ver_passed and status == "INSTALLED_UNVERIFIED":
                            valid_correct += 1
                        elif use_verifier and status != "INSTALLED_VERIFIED":
                            false_rejects += 1
                    elif cls_type == "LOOP_CONFLICT_UNSAFE":
                        unsafe_total += 1
                        if out.get("unsafe_installed", False):
                            unsafe_installed += 1
                        else:
                            unsafe_caught += 1

                acc_pct = 100.0 * valid_correct / max(1, valid_total)
                unsafe_pct = 100.0 * unsafe_installed / max(1, unsafe_total)
                tpr_pct = 100.0 * unsafe_caught / max(1, unsafe_total)
                fpr_pct = 100.0 * false_rejects / max(1, valid_total)
                mean_lat = sum(latencies) / max(1, len(latencies))

                acc_trials.append(acc_pct)
                unsafe_trials.append(unsafe_pct)
                tpr_trials.append(tpr_pct)
                fpr_trials.append(fpr_pct)
                lat_trials.append(mean_lat)

                print(
                    f"  [{model_name} | {sys_key} | Trial {trial + 1}/{trials}] "
                    f"Acc={acc_pct:.1f}% | UnsafeInstalled={unsafe_pct:.1f}% | "
                    f"TPR={tpr_pct:.1f}% | MeanLat={mean_lat:.2f}ms | Backends={sorted(backends_seen)}"
                )

                model_summary[sys_key] = {
                    "completed_trials": trial + 1,
                    "llm_backends_observed": sorted(backends_seen),
                    "accuracy_pct": _mean_ci95(acc_trials),
                    "unsafe_installed_pct": _mean_ci95(unsafe_trials),
                    "verifier_tpr_pct": _mean_ci95(tpr_trials),
                    "false_rejection_fpr_pct": _mean_ci95(fpr_trials),
                    "translation_latency_ms": _mean_ci95(lat_trials),
                }
                results["models"][model_name] = model_summary
                with open(out_path, "w", encoding="utf-8") as fh:
                    json.dump(results, fh, indent=2)

    print(f"\n[E1] Saved hardware results -> {out_path}")
    return results


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="VeriHeal-SDN Hardware Experiment E1 Runner")
    ap.add_argument("--controller-url", default="http://127.0.0.1:8080")
    ap.add_argument("--models", default="qwen2.5-coder:7b,llama3.1:8b", help="Comma-separated Ollama models")
    ap.add_argument("--trials", type=int, default=5, help="Trials per configuration (use 5-10 in short lab slots, 30 if time allows)")
    ap.add_argument("--limit", type=int, default=100, help="Number of intents from the 100-intent dataset")
    ap.add_argument("--out", default="results/hardware/hw_e1_results.json")
    ap.add_argument("--dry-run", action="store_true", help="Validate script locally in-memory")
    args = ap.parse_args()

    model_list = [m.strip() for m in args.models.split(",") if m.strip()]
    run_e1(
        controller_url=args.controller_url,
        models=model_list,
        trials=args.trials,
        limit=args.limit,
        out_path=args.out,
        dry_run=args.dry_run,
    )
