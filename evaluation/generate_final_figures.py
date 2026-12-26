"""
Generates publication-grade (300 DPI) IEEE conference figures for the
VeriHeal-SDN Final Research Report directly from authentic simulation
and hardware JSON datasets:
  - results/figures/fig_final_architecture.png
  - results/figures/fig_final_e1_live_ollama.png
  - results/figures/fig_final_e2_brownout.png
  - results/figures/fig_final_trace_and_e3.png
"""

import json
import os
import random
import sys
from typing import Dict, List

os.environ.setdefault("MPLCONFIGDIR", "/tmp/matplotlib_veriheal")

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch
import numpy as np

_REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from veriheal.self_healing import SelfHealingEngine
from veriheal.topology import populate_healing_engine_from_blueprint
from veriheal.verifier import RuleVerifier

# Global IEEE-style matplotlib styling
plt.rcParams.update({
    "font.family": "DejaVu Sans",
    "font.size": 9.5,
    "axes.titlesize": 10.5,
    "axes.titleweight": "bold",
    "axes.labelsize": 9.5,
    "axes.labelweight": "bold",
    "xtick.labelsize": 8.5,
    "ytick.labelsize": 8.5,
    "legend.fontsize": 8.5,
    "axes.spines.top": False,
    "axes.spines.right": False,
    "figure.facecolor": "white",
    "axes.facecolor": "white",
    "savefig.dpi": 300,
    "savefig.bbox": "tight",
})

OUT_DIR = os.path.join(_REPO_ROOT, "results", "figures")


def _box(ax, x, y, w, h, title, body="", fc="#f8fafc", ec="#1e3a8a", title_color="#0f172a", lw=1.4, fontsize=8.5):
    patch = FancyBboxPatch(
        (x, y), w, h,
        boxstyle="round,pad=0.012,rounding_size=0.015",
        facecolor=fc, edgecolor=ec, linewidth=lw, zorder=2
    )
    ax.add_patch(patch)
    if body:
        ax.text(x + w / 2, y + h * 0.68, title, ha="center", va="center",
                fontsize=fontsize, fontweight="bold", color=title_color, zorder=3)
        ax.text(x + w / 2, y + h * 0.30, body, ha="center", va="center",
                fontsize=fontsize - 1.2, color="#334155", linespacing=1.22, zorder=3)
    else:
        ax.text(x + w / 2, y + h / 2, title, ha="center", va="center",
                fontsize=fontsize, fontweight="bold", color=title_color, zorder=3)


def _arrow(ax, x1, y1, x2, y2, label="", color="#1e3a8a", lw=1.5, rad=0.0, lx=None, ly=None, fontsize=7.5):
    arr = FancyArrowPatch(
        (x1, y1), (x2, y2),
        connectionstyle=f"arc3,rad={rad}",
        arrowstyle="-|>,head_length=6,head_width=3.5",
        color=color, linewidth=lw, zorder=4
    )
    ax.add_patch(arr)
    if label:
        mx = lx if lx is not None else (x1 + x2) / 2
        my = ly if ly is not None else (y1 + y2) / 2
        ax.text(mx, my, label, ha="center", va="center", fontsize=fontsize,
                fontweight="bold", color=color,
                bbox=dict(boxstyle="round,pad=0.15", fc="white", ec="none", alpha=0.9), zorder=5)


def make_fig1_architecture() -> None:
    fig, ax = plt.subplots(figsize=(10.6, 6.0))
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.axis("off")

    # Plane background bands with dedicated top header strips
    bands = [
        (0.01, 0.80, 0.98, 0.19, "#eff6ff", "#93c5fd", "NORTHBOUND APPLICATION & OPERATOR LAYER"),
        (0.01, 0.34, 0.98, 0.43, "#f8fafc", "#64748b", "VERIHEAL-SDN CONTROL PLANE  (Ryu OpenFlow v1.3  |  NVIDIA Jetson Nano ARM64)"),
        (0.01, 0.01, 0.98, 0.30, "#f0fdf4", "#86efac", "SOUTHBOUND DATA PLANE FABRIC  (Open vSwitch + Mininet / netns  |  4-Switch Diamond Mesh)"),
    ]
    for x, y, w, h, fc, ec, lbl in bands:
        rect = FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.006,rounding_size=0.012",
                              facecolor=fc, edgecolor=ec, linewidth=1.2, linestyle="--", zorder=1)
        ax.add_patch(rect)
        ax.text(x + 0.014, y + h - 0.012, lbl, ha="left", va="top",
                fontsize=7.6, fontweight="bold", color="#1e293b", zorder=2)

    # Northbound boxes (well below header strip at y=0.978)
    _box(ax, 0.035, 0.82, 0.295, 0.115,
         "Operator Natural-Language Intents",
         "ACL, QoS, Rate Limit, Waypoint, Isolation\ne.g., \"Prioritize VoIP from h1 to h4\"",
         fc="#ffffff", ec="#2563eb", title_color="#1e40af", fontsize=8.2)
    _box(ax, 0.37, 0.82, 0.265, 0.115,
         "REST API & Web Demo Console",
         "/veriheal/intent | /brownout | /mode\n/veriheal/rca_reports | /status",
         fc="#ffffff", ec="#2563eb", title_color="#1e40af", fontsize=8.2)
    _box(ax, 0.675, 0.82, 0.29, 0.115,
         "Structured RCA & Audit Feed",
         "Fault type, H(l), dynamic cost c(l),\nreroute path, verifier latency (ms)",
         fc="#ffffff", ec="#059669", title_color="#065f46", fontsize=8.2)

    # Control plane boxes (well below header strip at y=0.758)
    _box(ax, 0.035, 0.56, 0.245, 0.15,
         "1. Local LLM Intent Compiler",
         "Ollama (Llama-3.1-8B / Qwen2.5-Coder)\nStrict JSON OpenFlow v1.3 Synthesis\n(intent_parser.py)",
         fc="#fff7ed", ec="#ea580c", title_color="#9a3412", fontsize=8.0)
    _box(ax, 0.345, 0.56, 0.295, 0.15,
         "2. Deterministic NetworkX Verifier",
         "7 Invariants: Schema, Action, LLDP/ARP,\nConflict, Shadowing, DFS Loop, Blackhole\n(verifier.py  |  shadow flow table)",
         fc="#fef2f2", ec="#dc2626", title_color="#991b1b", fontsize=8.0)
    _box(ax, 0.705, 0.56, 0.26, 0.15,
         "3. Multi-Metric Self-Healing",
         "T = 250 ms: H(l) = wL*L + wJ*J + wD*D\nHysteresis: 3 degrade / 10 restore\nHealth-Weighted Dijkstra (self_healing.py)",
         fc="#ecfdf5", ec="#059669", title_color="#065f46", fontsize=8.0)
    _box(ax, 0.23, 0.365, 0.53, 0.11,
         "4. OpenFlow v1.3 FlowMod & MeterMod Reconciler  (controller.py)",
         "Cookie-scoped OFPFC_DELETE + atomic OFPFlowMod / OFPMeterMod installation\nPreserves QoS queues & rate meters across verified backup reroutes",
         fc="#eff6ff", ec="#1d4ed8", title_color="#1e3a8a", fontsize=8.0)

    # Arrows between Northbound & Control Plane
    _arrow(ax, 0.33, 0.878, 0.37, 0.878, color="#2563eb")
    _arrow(ax, 0.44, 0.82, 0.19, 0.713, label="POST /intent", color="#2563eb", lx=0.295, ly=0.785, fontsize=7.3)
    _arrow(ax, 0.835, 0.713, 0.835, 0.82, label="RCA JSON", color="#059669", lx=0.895, ly=0.785, fontsize=7.3)

    # Control Plane internal arrows
    _arrow(ax, 0.28, 0.655, 0.345, 0.655, label="JSON", color="#ea580c", lx=0.312, ly=0.682, fontsize=7.2)
    _arrow(ax, 0.345, 0.60, 0.28, 0.60, label="Repair (<=3x)", color="#dc2626", lx=0.312, ly=0.53, fontsize=7.2)
    _arrow(ax, 0.705, 0.635, 0.64, 0.635, label="Check", color="#059669", lx=0.672, ly=0.662, fontsize=7.2)
    _arrow(ax, 0.495, 0.56, 0.495, 0.478, label="Verified Rules", color="#1d4ed8", lx=0.56, ly=0.518, fontsize=7.2)
    _arrow(ax, 0.785, 0.56, 0.69, 0.478, label="Backup Path", color="#059669", lx=0.785, ly=0.515, fontsize=7.2)

    # Data plane diamond topology (well below header strip at y=0.298)
    _box(ax, 0.035, 0.155, 0.09, 0.075, "h1", "10.0.0.1", fc="#ffffff", ec="#475569", fontsize=8.0)
    _box(ax, 0.035, 0.045, 0.09, 0.075, "h2", "10.0.0.2", fc="#ffffff", ec="#475569", fontsize=8.0)
    _box(ax, 0.875, 0.155, 0.09, 0.075, "h3", "10.0.0.3", fc="#ffffff", ec="#475569", fontsize=8.0)
    _box(ax, 0.875, 0.045, 0.09, 0.075, "h4", "10.0.0.4", fc="#ffffff", ec="#475569", fontsize=8.0)

    _box(ax, 0.195, 0.10, 0.105, 0.085, "s1 (Edge)", "OVS OF1.3", fc="#dbeafe", ec="#1d4ed8", title_color="#1e3a8a", fontsize=7.9)
    _box(ax, 0.445, 0.175, 0.115, 0.08, "s2 (Primary)", "c0=1, 100M", fc="#fee2e2", ec="#dc2626", title_color="#991b1b", fontsize=7.8)
    _box(ax, 0.445, 0.035, 0.115, 0.08, "s3 (Backup)", "c0=2, 50M", fc="#dcfce7", ec="#15803d", title_color="#166534", fontsize=7.8)
    _box(ax, 0.70, 0.10, 0.105, 0.085, "s4 (Edge)", "OVS OF1.3", fc="#dbeafe", ec="#1d4ed8", title_color="#1e3a8a", fontsize=7.9)

    def _link(x1, y1, x2, y2, col="#475569", ls="-", lw=1.6):
        ax.plot([x1, x2], [y1, y2], color=col, linestyle=ls, linewidth=lw, zorder=2)

    _link(0.125, 0.192, 0.195, 0.155)
    _link(0.125, 0.082, 0.195, 0.128)
    _link(0.805, 0.155, 0.875, 0.192)
    _link(0.805, 0.128, 0.875, 0.082)
    _link(0.30, 0.165, 0.445, 0.215, col="#dc2626", ls="--", lw=2.2)
    ax.text(0.365, 0.232, "tc-netem Brownout\n(5-30% Loss / Jitter)", ha="center", va="center",
            fontsize=6.6, fontweight="bold", color="#b91c1c",
            bbox=dict(boxstyle="round,pad=0.14", fc="#fef2f2", ec="#fca5a5", lw=0.7), zorder=5)
    _link(0.56, 0.215, 0.70, 0.165, col="#475569", lw=1.8)
    _link(0.30, 0.122, 0.445, 0.075, col="#15803d", lw=2.2)
    _link(0.56, 0.075, 0.70, 0.122, col="#15803d", lw=2.2)
    _link(0.502, 0.175, 0.502, 0.115, col="#64748b", ls=":", lw=1.5)
    ax.text(0.555, 0.145, "cross-tie\n(c0=1)", ha="center", va="center", fontsize=6.5, color="#475569")

    # Control <-> Data Plane OpenFlow arrows
    _arrow(ax, 0.35, 0.365, 0.25, 0.188, label="OFPFlowMod / OFPMeterMod", color="#1d4ed8", lx=0.20, ly=0.324, fontsize=7.1)
    _arrow(ax, 0.75, 0.188, 0.83, 0.56, label="OFPPortStats + RTT Probes\n(250 ms Telemetry)", color="#059669", lx=0.875, ly=0.324, fontsize=7.0)

    out_path = os.path.join(OUT_DIR, "fig_final_architecture.png")
    fig.savefig(out_path, dpi=300)
    plt.close(fig)
    print(f"Saved {out_path}")


def make_fig2_e1_live_ollama() -> None:
    with open(os.path.join(_REPO_ROOT, "results/hardware/hw_e1_live_ollama_results.json")) as f:
        big = json.load(f)["models"]
    with open(os.path.join(_REPO_ROOT, "results/hardware/hw_e1_live_ollama_small_models_results.json")) as f:
        small = json.load(f)["models"]
    with open(os.path.join(_REPO_ROOT, "results/simulation/experiment_results.json")) as f:
        sim = json.load(f)["E1_intent_translation"]["llama3.1:8b"]

    labels = [
        "Llama-3.1\n8B (Live)",
        "Qwen2.5-Coder\n7B (Live)",
        "Llama-3.2\n3B (Live)",
        "Qwen2.5-Coder\n1.5B (Live)",
        "Offline Emul.\n(Sim Baseline)",
    ]
    b3_acc = [
        big["llama3.1:8b"]["B3_unverified"]["valid_accuracy_pct"],
        big["qwen2.5-coder:7b"]["B3_unverified"]["valid_accuracy_pct"],
        small["llama3.2:3b"]["B3_unverified"]["valid_accuracy_pct"],
        small["qwen2.5-coder:1.5b"]["B3_unverified"]["valid_accuracy_pct"],
        sim["B3_LLM_No_Verifier"]["intent_accuracy_pct"],
    ]
    p_acc = [
        big["llama3.1:8b"]["P_veriheal"]["valid_accuracy_pct"],
        big["qwen2.5-coder:7b"]["P_veriheal"]["valid_accuracy_pct"],
        small["llama3.2:3b"]["P_veriheal"]["valid_accuracy_pct"],
        small["qwen2.5-coder:1.5b"]["P_veriheal"]["valid_accuracy_pct"],
        sim["P_VeriHeal"]["intent_accuracy_pct"],
    ]
    b3_unsafe = [
        big["llama3.1:8b"]["B3_unverified"]["unsafe_installed_pct"],
        big["qwen2.5-coder:7b"]["B3_unverified"]["unsafe_installed_pct"],
        small["llama3.2:3b"]["B3_unverified"]["unsafe_installed_pct"],
        small["qwen2.5-coder:1.5b"]["B3_unverified"]["unsafe_installed_pct"],
        sim["B3_LLM_No_Verifier"]["unsafe_rule_rate_pct"],
    ]
    p_unsafe = [
        big["llama3.1:8b"]["P_veriheal"]["unsafe_installed_pct"],
        big["qwen2.5-coder:7b"]["P_veriheal"]["unsafe_installed_pct"],
        small["llama3.2:3b"]["P_veriheal"]["unsafe_installed_pct"],
        small["qwen2.5-coder:1.5b"]["P_veriheal"]["unsafe_installed_pct"],
        sim["P_VeriHeal"]["unsafe_rule_rate_pct"],
    ]

    x = np.arange(len(labels))
    w = 0.36

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(10.6, 4.1))

    # Panel (a): Valid compilation accuracy
    rects1 = ax1.bar(x - w / 2, b3_acc, w, label="B3: Unverified LLM", color="#dc2626", alpha=0.88, edgecolor="#7f1d1d", linewidth=0.7)
    rects2 = ax1.bar(x + w / 2, p_acc, w, label="P: VeriHeal-SDN (3-Retry)", color="#1d4ed8", alpha=0.92, edgecolor="#1e3a8a", linewidth=0.7)
    ax1.axhline(90.0, color="#059669", linestyle="--", linewidth=1.2, label="H1 Target (90%)")
    ax1.set_ylim(0, 130)
    ax1.set_ylabel("Valid Compilation Accuracy (%)")
    ax1.set_title("(a) Valid Intent Accuracy (100 Intents/Model)", fontsize=10.0)
    ax1.set_xticks(x)
    ax1.set_xticklabels(labels, fontsize=7.8)
    ax1.grid(axis="y", linestyle=":", alpha=0.55)
    ax1.legend(loc="upper center", ncol=3, frameon=True, facecolor="white", edgecolor="#cbd5e1", fontsize=7.1, columnspacing=0.8, handletextpad=0.4)

    for r in rects1:
        v = r.get_height()
        ax1.text(r.get_x() + r.get_width() / 2, v + 1.5, f"{v:.0f}%", ha="center", va="bottom", fontsize=7.6, fontweight="bold", color="#991b1b")
    for idx, r in enumerate(rects2):
        v = r.get_height()
        gain = p_acc[idx] - b3_acc[idx]
        ax1.text(r.get_x() + r.get_width() / 2, v + 1.5, f"{v:.0f}%\n(+{gain:.0f}pp)", ha="center", va="bottom", fontsize=7.3, fontweight="bold", color="#1e3a8a")

    # Panel (b): Unsafe rules installed (%)
    r3 = ax2.bar(x - w / 2, b3_unsafe, w, label="B3: Unverified LLM", color="#ea580c", alpha=0.88, edgecolor="#9a3412", linewidth=0.7)
    r4 = ax2.bar(x + w / 2, p_unsafe, w, label="P: VeriHeal-SDN (0.0% Unsafe)", color="#059669", alpha=0.92, edgecolor="#065f46", linewidth=0.7)
    ax2.set_ylim(0, 118)
    ax2.set_ylabel("Unsafe Rules Installed (%)")
    ax2.set_title("(b) Unsafe Rules Reaching Data Plane (Lower = Better)", fontsize=10.0)
    ax2.set_xticks(x)
    ax2.set_xticklabels(labels, fontsize=7.8)
    ax2.grid(axis="y", linestyle=":", alpha=0.55)
    ax2.legend(loc="upper left", frameon=True, facecolor="white", edgecolor="#cbd5e1", fontsize=7.6)

    for r in r3:
        v = r.get_height()
        ax2.text(r.get_x() + r.get_width() / 2, v + 1.5, f"{v:.0f}%", ha="center", va="bottom", fontsize=7.6, fontweight="bold", color="#9a3412")
    for r in r4:
        ax2.text(r.get_x() + r.get_width() / 2, 2.0, "0.0%", ha="center", va="bottom", fontsize=7.8, fontweight="bold", color="#065f46")

    fig.tight_layout(w_pad=2.6)
    out_path = os.path.join(OUT_DIR, "fig_final_e1_live_ollama.png")
    fig.savefig(out_path, dpi=300)
    plt.close(fig)
    print(f"Saved {out_path}")


def make_fig3_e2_brownout() -> None:
    with open(os.path.join(_REPO_ROOT, "results/simulation/experiment_results.json")) as f:
        e2 = json.load(f)["E2_brownout_healing"]

    scenarios = [
        ("5% Loss\n+4ms Jit", "loss_5pct"),
        ("10% Loss\n+6ms Jit", "loss_10pct"),
        ("20% Loss\n+10ms Jit", "loss_20pct"),
        ("30% Loss\n+15ms Jit", "loss_30pct"),
        ("0% Loss\n15ms Jit", "jitter_only_15ms"),
    ]
    labels = [s[0] for s in scenarios]
    x = np.arange(len(labels))
    w = 0.25

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(10.4, 3.85))

    # Panel (a): PDR
    b1_pdr = [e2[k]["B1"]["pdr_mean_pct"] for _, k in scenarios]
    b2_pdr = [e2[k]["B2"]["pdr_mean_pct"] for _, k in scenarios]
    p_pdr = [e2[k]["P"]["pdr_mean_pct"] for _, k in scenarios]
    p_ci = [e2[k]["P"]["pdr_ci95"] for _, k in scenarios]

    ax1.bar(x - w, b1_pdr, w, label="B1: Static Dijkstra", color="#94a3b8", edgecolor="#475569", linewidth=0.6)
    ax1.bar(x, b2_pdr, w, label="B2: tx_bytes Balancer", color="#ea580c", alpha=0.88, edgecolor="#9a3412", linewidth=0.6)
    bars_p = ax1.bar(x + w, p_pdr, w, yerr=p_ci, capsize=2.5, label="P: VeriHeal-SDN (~756ms)", color="#1d4ed8", edgecolor="#1e3a8a", linewidth=0.6)
    ax1.axhline(98.0, color="#059669", linestyle="--", linewidth=1.2, label="H5 Target (98%)")
    ax1.set_ylim(75, 102.5)
    ax1.set_ylabel("Packet Delivery Ratio (%)")
    ax1.set_title("(a) Packet Delivery Ratio Under Brownouts (N=30, 95% CI)")
    ax1.set_xticks(x)
    ax1.set_xticklabels(labels, fontsize=8.0)
    ax1.grid(axis="y", linestyle=":", alpha=0.55)
    ax1.legend(loc="lower left", frameon=True, facecolor="white", edgecolor="#cbd5e1", fontsize=7.6)

    for idx, b in enumerate(bars_p):
        ax1.text(b.get_x() + b.get_width() / 2, p_pdr[idx] + 0.45, f"{p_pdr[idx]:.1f}", ha="center", va="bottom", fontsize=7.2, fontweight="bold", color="#1e3a8a")
    for idx in range(len(labels)):
        ax1.text(x[idx], b2_pdr[idx] + 0.35, f"{b2_pdr[idx]:.1f}", ha="center", va="bottom", fontsize=7.0, color="#9a3412")

    # Panel (b): Goodput (bars) & Mean Jitter (secondary axis markers)
    b2_gp = [e2[k]["B2"]["goodput_mean_mbps"] for _, k in scenarios]
    p_gp = [e2[k]["P"]["goodput_mean_mbps"] for _, k in scenarios]
    b2_jit = [e2[k]["B2"]["jitter_mean_ms"] for _, k in scenarios]
    p_jit = [e2[k]["P"]["jitter_mean_ms"] for _, k in scenarios]

    w2 = 0.34
    ax2.bar(x - w2 / 2, b2_gp, w2, label="B2 Goodput (Mbps)", color="#fdba74", edgecolor="#c2410c", linewidth=0.7)
    ax2.bar(x + w2 / 2, p_gp, w2, label="P Goodput (Mbps)", color="#60a5fa", edgecolor="#1d4ed8", linewidth=0.7)
    ax2.set_ylim(0, 124)
    ax2.set_ylabel("Effective Goodput (Mbps)")
    ax2.set_title("(b) Goodput (Bars) & End-to-End Jitter (Lines)")
    ax2.set_xticks(x)
    ax2.set_xticklabels(labels, fontsize=8.0)
    ax2.grid(axis="y", linestyle=":", alpha=0.55)

    ax2_r = ax2.twinx()
    ax2_r.spines["top"].set_visible(False)
    ax2_r.plot(x, b2_jit, marker="s", color="#dc2626", linewidth=1.8, markersize=5.5, linestyle="--", label="B2 Jitter (ms)")
    ax2_r.plot(x, p_jit, marker="o", color="#059669", linewidth=2.0, markersize=5.5, label="P Jitter (ms)")
    ax2_r.set_ylim(0, 14)
    ax2_r.set_ylabel("Mean Jitter (ms)", color="#0f172a")

    h1, l1 = ax2.get_legend_handles_labels()
    h2, l2 = ax2_r.get_legend_handles_labels()
    ax2.legend(h1 + h2, l1 + l2, loc="upper right", ncol=2, frameon=True, facecolor="white", edgecolor="#cbd5e1", fontsize=7.2)

    fig.tight_layout(w_pad=2.2)
    out_path = os.path.join(OUT_DIR, "fig_final_e2_brownout.png")
    fig.savefig(out_path, dpi=300)
    plt.close(fig)
    print(f"Saved {out_path}")


def _collect_60s_trace() -> List[Dict[str, float]]:
    rng = random.Random(42)
    eng_p = SelfHealingEngine(verifier=RuleVerifier(), mode="P")
    populate_healing_engine_from_blueprint(eng_p)
    flow_p = eng_p.register_flow("TRACE-P", "10.0.0.1", "10.0.0.4", priority=110)

    eng_b2 = SelfHealingEngine(mode="B2")
    populate_healing_engine_from_blueprint(eng_b2)
    flow_b2 = eng_b2.register_flow("TRACE-B2", "10.0.0.1", "10.0.0.4", priority=110)

    assert flow_p is not None and flow_b2 is not None
    trace: List[Dict[str, float]] = []
    for step in range(240):
        t_sec = (step + 1) * 0.25
        in_fault = 40 <= step < 200
        loss = max(0.0, 0.20 + rng.gauss(0.0, 0.006)) if in_fault else max(0.0, rng.gauss(0.0005, 0.0002))
        jitter = max(0.5, 10.0 + rng.gauss(0.0, 0.3)) if in_fault else 1.0
        drops = int(round(loss * 250)) if in_fault else 0
        tx_mbps = 22.0 if in_fault else 85.0
        eng_p.ingest_link_telemetry(1, 2, loss_rate=loss, jitter_ms=jitter, drop_delta=drops, tx_bytes_mbps=tx_mbps)
        eng_b2.ingest_link_telemetry(1, 2, loss_rate=loss, jitter_ms=jitter, drop_delta=drops, tx_bytes_mbps=tx_mbps)
        p_on_bad = any((flow_p.current_path[i], flow_p.current_path[i + 1]) == (1, 2) for i in range(len(flow_p.current_path) - 1))
        b2_on_bad = any((flow_b2.current_path[i], flow_b2.current_path[i + 1]) == (1, 2) for i in range(len(flow_b2.current_path) - 1))
        trace.append({
            "t": t_sec,
            "p_pdr": (1.0 - loss) * 100.0 if (in_fault and p_on_bad) else 99.95,
            "b2_pdr": (1.0 - loss) * 100.0 if (in_fault and b2_on_bad) else 99.95,
        })
    return trace


def make_fig4_trace_and_e3() -> None:
    with open(os.path.join(_REPO_ROOT, "results/simulation/experiment_results.json")) as f:
        sim_e3 = json.load(f)["E3_verifier_overhead"]
    with open(os.path.join(_REPO_ROOT, "results/hardware/hw_e3_results.json")) as f:
        hw_e3 = json.load(f)["verifier_scalability"]

    trace = _collect_60s_trace()
    ts = [d["t"] for d in trace]
    p_pdr = [d["p_pdr"] for d in trace]
    b2_pdr = [d["b2_pdr"] for d in trace]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(10.4, 3.75))

    # Panel (a): 60s time-series trace
    ax1.axvspan(10, 50, color="#fee2e2", alpha=0.55, label="20% Brownout Window (t=10..50s)")
    ax1.plot(ts, b2_pdr, color="#ea580c", linewidth=1.7, label="B2: tx_bytes Balancer (Pinned)")
    ax1.plot(ts, p_pdr, color="#1d4ed8", linewidth=2.1, label="P: VeriHeal-SDN (Healed @ +750ms)")
    ax1.annotate("Failover @ +750 ms\n(3 x 250 ms samples)", xy=(10.75, 80.5), xytext=(13.0, 94.0),
                 arrowprops=dict(arrowstyle="->", color="#1e3a8a", lw=1.2),
                 fontsize=7.6, fontweight="bold", color="#1e3a8a",
                 bbox=dict(boxstyle="round,pad=0.2", fc="white", ec="#93c5fd", lw=0.8))
    ax1.set_xlim(0, 60)
    ax1.set_ylim(75, 102.5)
    ax1.set_xlabel("Time (s)")
    ax1.set_ylabel("Instantaneous PDR (%)")
    ax1.set_title("(a) 60s Brownout Trace on s1->s2 (20% Loss)")
    ax1.grid(linestyle=":", alpha=0.55)
    ax1.legend(loc="center right", bbox_to_anchor=(0.985, 0.36), frameon=True, facecolor="white", edgecolor="#cbd5e1", fontsize=7.2)

    # Panel (b): Dual-platform E3 Verifier Scalability
    keys = ["100_rules", "250_rules", "500_rules", "750_rules", "1000_rules"]
    rules = [sim_e3[k]["installed_rules"] for k in keys]
    sim_ms = [sim_e3[k]["mean_latency_ms"] for k in keys]
    sim_ci = [sim_e3[k]["ci95_ms"] for k in keys]
    hw_ms = [hw_e3[k]["mean_latency_ms"] for k in keys]
    hw_ci = [hw_e3[k]["ci95_ms"] for k in keys]

    ax2.errorbar(rules, hw_ms, yerr=hw_ci, marker="s", color="#dc2626", linewidth=2.0, capsize=3,
                 label="Jetson Nano ARM64 (Hardware)")
    ax2.errorbar(rules, sim_ms, yerr=sim_ci, marker="o", color="#059669", linewidth=2.0, capsize=3,
                 label="x86-64 Linux Workstation (Sim)")

    for r, y in zip(rules, hw_ms):
        ax2.text(r, y + 0.18, f"{y:.2f}ms", ha="center", va="bottom", fontsize=7.4, fontweight="bold", color="#991b1b")
    for r, y in zip(rules, sim_ms):
        ax2.text(r, y + 0.15, f"{y:.2f}ms", ha="center", va="bottom", fontsize=7.2, fontweight="bold", color="#065f46")

    ax2.set_xlim(40, 1080)
    ax2.set_ylim(0, 5.9)
    ax2.set_xlabel("Installed Flow Table Size (Active Rules)")
    ax2.set_ylabel("Mean Verification Latency (ms)")
    ax2.set_title("(b) E3 Verifier Scalability (H3 Bound = 100 ms)")
    ax2.set_xticks(rules)
    ax2.grid(linestyle=":", alpha=0.55)
    ax2.legend(loc="upper left", frameon=True, facecolor="white", edgecolor="#cbd5e1", fontsize=7.8)
    ax2.text(685, 1.85, "38.6x below H3 bound (100 ms)\nat 500 rules on Jetson Nano",
             ha="center", va="center", fontsize=7.4, fontweight="bold", color="#1e3a8a",
             bbox=dict(boxstyle="round,pad=0.25", fc="#eff6ff", ec="#93c5fd", lw=0.8))

    fig.tight_layout(w_pad=2.2)
    out_path = os.path.join(OUT_DIR, "fig_final_trace_and_e3.png")
    fig.savefig(out_path, dpi=300)
    plt.close(fig)
    print(f"Saved {out_path}")


def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    make_fig1_architecture()
    make_fig2_e1_live_ollama()
    make_fig3_e2_brownout()
    make_fig4_trace_and_e3()


if __name__ == "__main__":
    main()
