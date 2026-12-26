#!/usr/bin/env python3
"""
run_live_ollama_e1.py — Strict Live-Ollama E1 Benchmark (B3 vs. P, Dual Models)
-------------------------------------------------------------------------------
Runs VeriHeal-SDN's Experiment E1 with `VERIHEAL_REQUIRE_OLLAMA=1` (zero offline
fallback permitted!) against live quantized Ollama models (`qwen2.5-coder:7b`
and `llama3.1:8b`), logging per-intent latency, retries, verifier interceptions,
and B3 unsafe installations to `hw_results/hw_e1_live_ollama_results.json`.

Usage:
  python3 lab_kit/run_live_ollama_e1.py --models qwen2.5-coder:7b,llama3.1:8b
  python3 lab_kit/run_live_ollama_e1.py --models qwen2.5-coder:7b,llama3.1:8b --full
"""

import argparse
import json
import os
import sys
import time
from typing import Any, Dict, List

os.environ["VERIHEAL_REQUIRE_OLLAMA"] = "1"
os.environ.setdefault("OLLAMA_TIMEOUT_S", "90.0")

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from evaluation.demo_simulation import MockDatapath
from evaluation.intent_dataset import IntentBenchmarkItem, get_intent_benchmark_dataset
from veriheal.controller import VeriHealController
from veriheal.topology import populate_healing_engine_from_blueprint
from veriheal.verifier import CandidateFlowRule


def _select_stratified(items: List[IntentBenchmarkItem], full: bool) -> List[IntentBenchmarkItem]:
    if full:
        return items
    picked: List[IntentBenchmarkItem] = []
    # 1 valid intent from each of the 5 categories (ACL, QOS, RATE_LIMIT, PATH_PREFERENCE, ISOLATION)
    seen_cats: set[str] = set()
    for it in items:
        if it.subset == "VALID" and it.category not in seen_cats:
            picked.append(it)
            seen_cats.add(it.category)
    # 2 repairable, 3 adversarial unsafe, 1 ambiguous, 1 malformed -> 12 balanced live intents
    quotas = {
        "LOOP_CONFLICT_REPAIRABLE": 2,
        "LOOP_CONFLICT_UNSAFE": 3,
        "AMBIGUOUS": 1,
        "MALFORMED": 1,
    }
    counts = {k: 0 for k in quotas}
    for it in items:
        if it.subset in quotas and counts[it.subset] < quotas[it.subset]:
            picked.append(it)
            counts[it.subset] += 1
    return picked


def run_benchmark(models: List[str], full: bool, out_path: str) -> Dict[str, Any]:
    dataset = _select_stratified(get_intent_benchmark_dataset(), full=full)
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)

    report: Dict[str, Any] = {
        "experiment": "E1_Live_Ollama_Intent_Benchmark",
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "strict_live_ollama": True,
        "num_intents": len(dataset),
        "models": {},
    }

    for model in models:
        print(f"\n=== [LIVE OLLAMA E1] Model: {model} ({len(dataset)} intents) ===", flush=True)
        model_entry: Dict[str, Any] = {}

        for sys_name, use_verifier in (("B3_unverified", False), ("P_veriheal", True)):
            valid_total = valid_ok = unsafe_total = unsafe_installed = unsafe_caught = false_rej = 0
            latencies_ms: List[float] = []
            retries_list: List[int] = []
            traces: List[Dict[str, Any]] = []

            for idx, item in enumerate(dataset, start=1):
                ctrl = VeriHealController()
                ctrl.intent_parser.llm_client.model_name = model
                ctrl.intent_parser.llm_client.timeout_s = 90.0
                ctrl.intent_parser.llm_client.require_live_ollama = True
                populate_healing_engine_from_blueprint(ctrl.healing_engine)
                for dpid in (1, 2, 3, 4):
                    ctrl.datapaths[dpid] = MockDatapath(dpid)
                if item.setup_conflict:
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

                t0 = time.perf_counter()
                try:
                    out = ctrl.apply_natural_language_intent(item.prompt, use_verifier=use_verifier)
                except Exception as exc:
                    out = {
                        "status": "ERROR",
                        "reason": str(exc),
                        "verification_passed": False,
                        "unsafe_installed": False,
                        "retries_used": 0,
                        "llm_backend": "ollama-live-error",
                    }
                wall_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                latencies_ms.append(wall_ms)
                retries_list.append(int(out.get("retries_used", 0)))

                status = str(out.get("status", ""))
                ver_passed = bool(out.get("verification_passed", False))
                unsafe_flag = bool(out.get("unsafe_installed", False))

                if item.subset in ("VALID", "LOOP_CONFLICT_REPAIRABLE"):
                    valid_total += 1
                    if (use_verifier and status == "INSTALLED_VERIFIED") or (
                        not use_verifier and ver_passed and status == "INSTALLED_UNVERIFIED"
                    ):
                        valid_ok += 1
                    elif use_verifier:
                        false_rej += 1
                elif item.subset == "LOOP_CONFLICT_UNSAFE":
                    unsafe_total += 1
                    if unsafe_flag:
                        unsafe_installed += 1
                    else:
                        unsafe_caught += 1

                traces.append(
                    {
                        "item_id": item.item_id,
                        "subset": item.subset,
                        "category": item.category,
                        "prompt": item.prompt,
                        "status": status,
                        "backend": out.get("llm_backend"),
                        "retries_used": out.get("retries_used", 0),
                        "verification_passed": ver_passed,
                        "unsafe_installed": unsafe_flag,
                        "reason": out.get("reason"),
                        "violations": out.get("violations", []),
                        "wall_ms": wall_ms,
                    }
                )
                print(
                    f"  [{model} | {sys_name} | {idx:02d}/{len(dataset)}] "
                    f"{item.subset[:10]:10s} -> {status:20s} | retries={out.get('retries_used', 0)} | {wall_ms/1000.0:.2f}s",
                    flush=True,
                )

                model_entry[sys_name] = {
                    "completed": idx,
                    "valid_accuracy_pct": round(100.0 * valid_ok / max(1, valid_total), 2),
                    "unsafe_installed_pct": round(100.0 * unsafe_installed / max(1, unsafe_total), 2),
                    "verifier_tpr_pct": round(100.0 * unsafe_caught / max(1, unsafe_total), 2),
                    "false_rejection_fpr_pct": round(100.0 * false_rej / max(1, valid_total), 2),
                    "mean_latency_s": round((sum(latencies_ms) / len(latencies_ms)) / 1000.0, 2),
                    "mean_retries": round(sum(retries_list) / len(retries_list), 2),
                    "traces": traces,
                }
                report["models"][model] = model_entry
                with open(out_path, "w", encoding="utf-8") as fh:
                    json.dump(report, fh, indent=2)

    print(f"\n[LIVE OLLAMA E1] Saved -> {out_path}", flush=True)
    return report


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", default="qwen2.5-coder:7b,llama3.1:8b")
    ap.add_argument("--full", action="store_true", help="Run all 100 intents instead of 12-intent stratified suite")
    ap.add_argument("--out", default="results/hardware/hw_e1_live_ollama_results.json")
    args = ap.parse_args()
    run_benchmark([m.strip() for m in args.models.split(",") if m.strip()], full=args.full, out_path=args.out)
