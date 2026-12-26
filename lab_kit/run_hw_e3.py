#!/usr/bin/env python3
"""
run_hw_e3.py — Live Hardware Experiment E3 Runner (Jetson Orin Nano Overhead)
-----------------------------------------------------------------------------
Run directly ON the NVIDIA Jetson Orin Nano to measure:
  1. Deterministic NetworkX `RuleVerifier` latency & heap memory across
     100, 250, 500, 750, and 1,000 rules on the physical ARM Cortex-A78AE CPU.
  2. Live process CPU% and RSS memory (MB) of `ryu-manager` and `ollama`
     during the T = 250 ms telemetry & active probe loop.
  3. Summary of `tegrastats` RAM / GPU utilization if `hw_results/jetson_tegrastats.log` exists.

Usage on Jetson:
  python3 lab_kit/run_hw_e3.py --trials 30 --out hw_results/hw_e3_results.json
"""

import argparse
import json
import os
import platform
import re
import subprocess
import sys
import time
from typing import Any, Dict, List

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from evaluation.experiments import run_experiment_e3


def _sample_process_metrics(proc_pattern: str, samples: int = 8, interval_s: float = 0.25) -> Dict[str, Any]:
    cpu_vals: List[float] = []
    rss_mb_vals: List[float] = []
    for _ in range(samples):
        out = subprocess.run(
            ["ps", "-C", proc_pattern, "-o", "%cpu=,rss="],
            text=True,
            capture_output=True,
            check=False,
        ).stdout
        if not out.strip():
            # Fallback substring search via ps aux
            aux = subprocess.run(["ps", "aux"], text=True, capture_output=True, check=False).stdout
            for line in aux.splitlines():
                if proc_pattern in line and "run_hw_e3.py" not in line:
                    parts = line.split()
                    if len(parts) >= 6:
                        cpu_vals.append(float(parts[2]))
                        rss_mb_vals.append(float(parts[5]) / 1024.0)
        else:
            for line in out.strip().splitlines():
                parts = line.split()
                if len(parts) == 2:
                    cpu_vals.append(float(parts[0]))
                    rss_mb_vals.append(float(parts[1]) / 1024.0)
        time.sleep(interval_s)

    if not cpu_vals:
        return {"running": False, "mean_cpu_pct": 0.0, "max_rss_mb": 0.0}
    return {
        "running": True,
        "mean_cpu_pct": round(sum(cpu_vals) / len(cpu_vals), 3),
        "max_rss_mb": round(max(rss_mb_vals), 2),
    }


def _parse_tegrastats(log_path: str) -> Dict[str, Any]:
    if not os.path.exists(log_path):
        return {"available": False}
    ram_used_mb: List[int] = []
    gpu_pct: List[int] = []
    power_mw: List[int] = []
    with open(log_path, "r", encoding="utf-8", errors="ignore") as fh:
        for line in fh:
            m_ram = re.search(r"RAM\s+(\d+)/(\d+)MB", line)
            if m_ram:
                ram_used_mb.append(int(m_ram.group(1)))
            m_gpu = re.search(r"GR3D_FREQ\s+(\d+)%", line)
            if m_gpu:
                gpu_pct.append(int(m_gpu.group(1)))
            m_pwr = re.search(r"VDD_IN\s+(\d+)mW", line)
            if m_pwr:
                power_mw.append(int(m_pwr.group(1)))
    if not ram_used_mb:
        return {"available": False}
    return {
        "available": True,
        "samples": len(ram_used_mb),
        "peak_ram_mb": max(ram_used_mb),
        "mean_ram_mb": round(sum(ram_used_mb) / len(ram_used_mb), 1),
        "peak_gpu_util_pct": max(gpu_pct) if gpu_pct else None,
        "mean_power_watts": round((sum(power_mw) / len(power_mw)) / 1000.0, 2) if power_mw else None,
    }


def main() -> None:
    ap = argparse.ArgumentParser(description="VeriHeal-SDN Hardware Experiment E3 Overhead Runner")
    ap.add_argument("--trials", type=int, default=30)
    ap.add_argument("--tegrastats-log", default="results/hardware/jetson_tegrastats.log")
    ap.add_argument("--out", default="results/hardware/hw_e3_results.json")
    args = ap.parse_args()

    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    print(f"[E3] Benchmarking RuleVerifier scalability ({args.trials} trials) on {platform.machine()}...")
    verifier_bench = run_experiment_e3(num_trials=args.trials)

    print("[E3] Sampling live ryu-manager & ollama daemon overhead...")
    ryu_stats = _sample_process_metrics("ryu-manager")
    ollama_stats = _sample_process_metrics("ollama")
    tegra_summary = _parse_tegrastats(args.tegrastats_log)

    payload = {
        "experiment": "E3_Hardware_Verifier_and_Controller_Overhead",
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "platform": {
            "machine": platform.machine(),
            "processor": platform.processor(),
            "python": platform.python_version(),
            "node": platform.node(),
        },
        "verifier_scalability": verifier_bench,
        "daemon_overhead": {
            "ryu_controller": ryu_stats,
            "ollama_server": ollama_stats,
        },
        "jetson_tegrastats": tegra_summary,
    }
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2)

    v500 = verifier_bench["500_rules"]["mean_latency_ms"]
    print(f"[E3] 500-rule verify latency on {platform.machine()}: {v500:.4f} ms (Target <= 100 ms)")
    print(f"[E3] Saved hardware overhead report -> {args.out}")


if __name__ == "__main__":
    main()
