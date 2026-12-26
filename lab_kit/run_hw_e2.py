#!/usr/bin/env python3
"""
run_hw_e2.py — Live Hardware Experiment E2 Runner (Raspberry Pi 5 OVS + tc-netem + iperf3)
------------------------------------------------------------------------------------------
Run on the Raspberry Pi 5 while `topology.py` is running in another terminal
(connected to the Jetson Ryu controller).

For each fault scenario (5%, 10%, 20%, 30% loss and 15ms jitter-only) and each
routing mode (`B1`, `B2`, `P`):
  1. Switches controller mode via `POST http://<JETSON_IP>:8080/veriheal/mode`
  2. Launches `iperf3` UDP/TCP flow from Mininet host `h1` (10.0.0.1) -> `h4` (10.0.0.4)
  3. Injects real Linux `tc qdisc replace dev s1-eth3 root netem ...` during fault window
  4. Clears `tc-netem`, parses `iperf3 -J` goodput/loss/jitter + `/veriheal/rca_reports`
     convergence time, and checkpoints every trial to `hw_results/hw_e2_results.json`!

Usage on Pi 5:
  sudo python3 lab_kit/run_hw_e2.py --controller-url http://192.168.10.20:8080 --trials 5 --duration 30
"""

import argparse
import json
import math
import os
import subprocess
import sys
import time
import urllib.request
from typing import Any, Dict, List, Optional, Tuple

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

SCENARIOS: List[Tuple[str, float, float]] = [
    ("5pct_loss_4ms_jitter", 5.0, 4.0),
    ("10pct_loss_6ms_jitter", 10.0, 6.0),
    ("20pct_loss_10ms_jitter", 20.0, 10.0),
    ("30pct_loss_15ms_jitter", 30.0, 15.0),
    ("0pct_loss_15ms_jitter_only", 0.0, 15.0),
]


def _mean_ci95(vals: List[float]) -> Dict[str, float]:
    n = len(vals)
    if n == 0:
        return {"mean": 0.0, "ci95": 0.0}
    m = sum(vals) / n
    if n < 2:
        return {"mean": round(m, 4), "ci95": 0.0}
    var = sum((x - m) ** 2 for x in vals) / (n - 1)
    sd = math.sqrt(var)
    return {"mean": round(m, 4), "ci95": round(1.96 * sd / math.sqrt(n), 4)}


def _http_json(url: str, method: str = "GET", payload: Optional[dict] = None) -> dict:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(
        url, data=data, headers={"Content-Type": "application/json"}, method=method
    )
    with urllib.request.urlopen(req, timeout=20.0) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _host_cmd_prefix(host_name: str) -> List[str]:
    """Returns command prefix to execute inside host `host_name` (supports both `ip netns` and Mininet `mnexec`)."""
    netns_out = subprocess.run(["ip", "netns", "list"], text=True, capture_output=True, check=False).stdout
    if any(line.split()[0] == host_name for line in netns_out.splitlines() if line.strip()):
        return ["ip", "netns", "exec", host_name]

    out = subprocess.check_output(["ps", "-eo", "pid,args"], text=True)
    for line in out.splitlines():
        if f"mininet:{host_name}" in line:
            return ["mnexec", "-a", line.strip().split()[0]]
    raise RuntimeError(
        f"Host '{host_name}' not found in `ip netns` or Mininet! "
        "Start `02_setup_fedora_ovs.sh` or `02_setup_pi5.sh` first."
    )


def _run_in_host(prefix: List[str], cmd: List[str], check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(prefix + cmd, text=True, capture_output=True, check=check)


def run_e2(
    controller_url: str,
    trials: int,
    duration_s: int,
    intf_name: str,
    out_path: str,
    dry_run: bool = False,
) -> Dict[str, Any]:
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)

    if dry_run:
        from evaluation.experiments import run_experiment_e2

        print("[E2] Running dry-run validation via discrete-event brownout harness...")
        sim = run_experiment_e2(num_trials=max(2, trials))
        payload = {
            "experiment": "E2_Hardware_Brownout_DryRun",
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "results": sim,
        }
        with open(out_path, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=2)
        print(f"[E2] Dry-run saved -> {out_path}")
        return payload

    base = controller_url.rstrip("/")
    h1_prefix = _host_cmd_prefix("h1")
    h4_prefix = _host_cmd_prefix("h4")

    # Seed static ARP entries on h1 <-> h4 so cyclic diamond never stalls on ARP
    _run_in_host(h1_prefix, ["ip", "neigh", "replace", "10.0.0.4", "lladdr", "00:00:00:00:00:04", "dev", "h1-eth0"], check=False)
    _run_in_host(h4_prefix, ["ip", "neigh", "replace", "10.0.0.1", "lladdr", "00:00:00:00:00:01", "dev", "h4-eth0"], check=False)

    # Ensure iperf3 server is running inside h4
    _run_in_host(h4_prefix, ["pkill", "-f", "iperf3 -s"], check=False)
    subprocess.Popen(h4_prefix + ["iperf3", "-s", "-D"])
    time.sleep(0.5)

    fault_start_s = max(3, int(duration_s * 0.20))
    fault_len_s = max(8, int(duration_s * 0.60))

    results: Dict[str, Any] = {
        "experiment": "E2_Hardware_Brownout_Comparison",
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "controller_url": controller_url,
        "duration_s": duration_s,
        "fault_window_s": [fault_start_s, fault_start_s + fault_len_s],
        "interface": intf_name,
        "scenarios": {},
    }

    try:
        for scen_name, loss_pct, jitter_ms in SCENARIOS:
            results["scenarios"][scen_name] = {}
            for mode in ("B1", "B2", "P"):
                goodputs: List[float] = []
                pdrs: List[float] = []
                convergences: List[float] = []

                for trial in range(trials):
                    subprocess.run(["tc", "qdisc", "del", "dev", intf_name, "root"], stderr=subprocess.DEVNULL)
                    _http_json(f"{base}/veriheal/mode", method="POST", payload={"mode": mode, "reset_state": True})
                    prev_rcas = len(_http_json(f"{base}/veriheal/rca_reports").get("rca_reports", []))

                    # Warm up ARP & baseline path [s1, s2, s4]
                    _run_in_host(h1_prefix, ["ping", "-c", "2", "-W", "1", "10.0.0.4"], check=False)
                    time.sleep(0.5)

                    # Launch iperf3 TCP flow in background inside h1
                    iperf_proc = subprocess.Popen(
                        h1_prefix + ["iperf3", "-c", "10.0.0.4", "-t", str(duration_s), "-J"],
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                        text=True,
                    )

                    time.sleep(fault_start_s)
                    # Inject real kernel tc-netem brownout on s1-eth3
                    netem_cmd = [
                        "tc", "qdisc", "replace", "dev", intf_name, "root", "netem",
                        "delay", "2ms", f"{jitter_ms}ms", "loss", f"{loss_pct}%",
                    ]
                    t_fault_injected = time.time()
                    subprocess.run(netem_cmd, check=True)

                    time.sleep(fault_len_s)
                    subprocess.run(["tc", "qdisc", "del", "dev", intf_name, "root"], stderr=subprocess.DEVNULL)

                    stdout_str, _ = iperf_proc.communicate(timeout=duration_s + 15)
                    iperf_json = json.loads(stdout_str) if stdout_str.strip() else {}
                    end_sum = iperf_json.get("end", {}).get("sum_received", {})
                    bps = float(end_sum.get("bits_per_second", 0.0))
                    goodput_mbps = bps / 1_000_000.0

                    sent_sum = iperf_json.get("end", {}).get("sum_sent", {})
                    retrans = float(sent_sum.get("retransmits", 0.0))
                    approx_pkts = max(1.0, float(sent_sum.get("bytes", 1500.0)) / 1448.0)
                    est_pdr = max(0.0, min(100.0, 100.0 * (1.0 - retrans / (approx_pkts + retrans))))

                    rca_list = _http_json(f"{base}/veriheal/rca_reports").get("rca_reports", [])
                    conv_ms = float("inf")
                    if len(rca_list) > prev_rcas:
                        latest = rca_list[-1]
                        conv_ms = float(
                            latest.get("total_convergence_ms")
                            or max(0.0, (float(latest.get("timestamp", t_fault_injected)) - t_fault_injected) * 1000.0)
                        )
                        convergences.append(conv_ms)

                    goodputs.append(goodput_mbps)
                    pdrs.append(est_pdr)
                    print(
                        f"  [{scen_name} | {mode} | Trial {trial + 1}/{trials}] "
                        f"Goodput={goodput_mbps:.2f} Mbps | EstPDR={est_pdr:.2f}% | Conv={conv_ms:.1f} ms"
                    )

                    results["scenarios"][scen_name][mode] = {
                        "completed_trials": trial + 1,
                        "goodput_mbps": _mean_ci95(goodputs),
                        "pdr_pct": _mean_ci95(pdrs),
                        "convergence_ms": _mean_ci95(convergences) if convergences else {"mean": None, "ci95": None},
                        "reroute_triggered_count": len(convergences),
                    }
                    with open(out_path, "w", encoding="utf-8") as fh:
                        json.dump(results, fh, indent=2)
    finally:
        subprocess.run(["tc", "qdisc", "del", "dev", intf_name, "root"], stderr=subprocess.DEVNULL)

    print(f"\n[E2] Saved hardware brownout results -> {out_path}")
    return results


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="VeriHeal-SDN Hardware Experiment E2 Runner")
    ap.add_argument("--controller-url", default="http://192.168.10.20:8080")
    ap.add_argument("--trials", type=int, default=5, help="Trials per mode/scenario (use 5 first, scale to 30 if time allows)")
    ap.add_argument("--duration", type=int, default=30, help="iperf3 flow duration in seconds (30s or 60s)")
    ap.add_argument("--intf", default="s1-eth3", help="Primary link OVS interface on Pi 5")
    ap.add_argument("--out", default="results/hardware/hw_e2_results.json")
    ap.add_argument("--dry-run", action="store_true", help="Validate script locally without root/Mininet")
    args = ap.parse_args()

    run_e2(
        controller_url=args.controller_url,
        trials=args.trials,
        duration_s=args.duration,
        intf_name=args.intf,
        out_path=args.out,
        dry_run=args.dry_run,
    )
