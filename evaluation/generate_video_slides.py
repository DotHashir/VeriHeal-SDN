"""
Generates two balanced, structured 16:9 (1920x1080) presentation figures
for the VeriHeal-SDN Demo Video — rich visual structure with concise,
scannable labels designed to support verbal narration:
  - results/figures/video_slide1_problem.png   (Part 1: Problem Explanation)
  - results/figures/video_slide2_existing.png  (Part 2: Existing Approaches & Limitations)
  - results/figures/video_slide3_solution.png  (Part 3: Proposed Solution — VeriHeal-SDN)
"""

import os

os.environ.setdefault("MPLCONFIGDIR", "/tmp/matplotlib_veriheal")

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch, Ellipse

OUT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "results", "figures"))
os.makedirs(OUT_DIR, exist_ok=True)

plt.rcParams["font.family"] = "DejaVu Sans"


def _rbox(ax, x, y, w, h, fc="#ffffff", ec="#cbd5e1", lw=1.6, rad=0.014, ls="-", z=2):
    p = FancyBboxPatch(
        (x, y), w, h,
        boxstyle=f"round,pad=0.008,rounding_size={rad}",
        facecolor=fc, edgecolor=ec, linewidth=lw, linestyle=ls, zorder=z,
    )
    ax.add_patch(p)
    return p


def _arrow(ax, x1, y1, x2, y2, color="#334155", lw=2.2, z=4):
    a = FancyArrowPatch(
        (x1, y1), (x2, y2),
        arrowstyle="-|>,head_length=8,head_width=4.5",
        color=color, linewidth=lw, zorder=z,
    )
    ax.add_patch(a)


def make_slide1_problem() -> None:
    fig, ax = plt.subplots(figsize=(16, 9), dpi=120)
    fig.subplots_adjust(left=0, right=1, top=1, bottom=0)
    fig.patch.set_facecolor("#f8fafc")
    ax.set_facecolor("#f8fafc")
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.axis("off")

    # Clean top header bar
    _rbox(ax, 0.02, 0.87, 0.96, 0.10, fc="#0f172a", ec="#0f172a", lw=0, rad=0.012, z=2)
    ax.text(0.045, 0.935, "PART 1: THE REAL-WORLD PROBLEM",
            fontsize=22, fontweight="bold", color="#ffffff", va="center", zorder=3)
    ax.text(0.045, 0.892, "VeriHeal-SDN  |  Two Coupled Reliability Failures in Software-Defined Networks",
            fontsize=13, color="#93c5fd", va="center", zorder=3)

    # ================= LEFT CARD: PROBLEM 1 =================
    _rbox(ax, 0.025, 0.05, 0.46, 0.78, fc="#ffffff", ec="#cbd5e1", lw=1.6, rad=0.015, z=2)
    _rbox(ax, 0.045, 0.74, 0.42, 0.068, fc="#fef2f2", ec="#ef4444", lw=1.4, rad=0.01, z=3)
    ax.text(0.255, 0.774, "Problem 1: Unsafe Policy Translation",
            fontsize=16.5, fontweight="bold", color="#991b1b", ha="center", va="center", zorder=4)

    # Step 1: Operator Intent
    _rbox(ax, 0.08, 0.59, 0.35, 0.09, fc="#eff6ff", ec="#2563eb", lw=1.6, rad=0.01, z=3)
    ax.text(0.255, 0.652, "Natural-Language Intent", fontsize=11.5, fontweight="bold", color="#1e40af", ha="center", va="center", zorder=4)
    ax.text(0.255, 0.614, "\"Prioritize VoIP from h1 to h4\"", fontsize=12.5, style="italic", color="#0f172a", ha="center", va="center", zorder=4)

    _arrow(ax, 0.255, 0.582, 0.255, 0.525, color="#dc2626", lw=2.4)

    # Step 2: Manual / Raw LLM
    _rbox(ax, 0.08, 0.43, 0.35, 0.085, fc="#fff7ed", ec="#ea580c", lw=1.6, rad=0.01, z=3)
    ax.text(0.255, 0.486, "Manual Config  /  Raw LLM", fontsize=12.5, fontweight="bold", color="#9a3412", ha="center", va="center", zorder=4)
    ax.text(0.255, 0.452, "No Pre-Deployment Verification", fontsize=11, color="#c2410c", ha="center", va="center", zorder=4)

    _arrow(ax, 0.255, 0.422, 0.255, 0.365, color="#dc2626", lw=2.4)

    # 3 Clean Failure Boxes
    failures = [
        ("Forwarding\nLoops", "s2 ↔ s4 cycle"),
        ("Silent\nBlackholes", "Missing OUTPUT"),
        ("Control-Plane\nDrops", "LLDP / ARP cut"),
    ]
    for i, (ftitle, fsub) in enumerate(failures):
        fx = 0.045 + i * 0.144
        _rbox(ax, fx, 0.185, 0.128, 0.165, fc="#fee2e2", ec="#dc2626", lw=1.4, rad=0.01, z=3)
        ax.text(fx + 0.064, 0.295, ftitle, fontsize=11.2, fontweight="bold", color="#991b1b", ha="center", va="center", linespacing=1.2, zorder=4)
        ax.text(fx + 0.064, 0.218, fsub, fontsize=10, color="#7f1d1d", ha="center", va="center", zorder=4)

    _rbox(ax, 0.06, 0.085, 0.39, 0.06, fc="#1e293b", ec="#1e293b", lw=0, rad=0.008, z=3)
    ax.text(0.255, 0.115, "One bad OpenFlow rule breaks connectivity",
            fontsize=11.5, fontweight="bold", color="#fca5a5", ha="center", va="center", zorder=4)

    # ================= RIGHT CARD: PROBLEM 2 =================
    _rbox(ax, 0.515, 0.05, 0.46, 0.78, fc="#ffffff", ec="#cbd5e1", lw=1.6, rad=0.015, z=2)
    _rbox(ax, 0.535, 0.74, 0.42, 0.068, fc="#fff7ed", ec="#ea580c", lw=1.4, rad=0.01, z=3)
    ax.text(0.745, 0.774, "Problem 2: Silent Link Brownouts (Gray Failures)",
            fontsize=14.8, fontweight="bold", color="#9a3412", ha="center", va="center", zorder=4)

    # Spacious 4-switch diamond diagram
    _rbox(ax, 0.54, 0.22, 0.41, 0.48, fc="#f8fafc", ec="#94a3b8", lw=1.2, rad=0.012, z=3)

    # Switches
    _rbox(ax, 0.56, 0.43, 0.075, 0.08, fc="#dbeafe", ec="#1d4ed8", lw=1.8, rad=0.01, z=5)
    ax.text(0.5975, 0.47, "s1\n(Edge)", fontsize=11, fontweight="bold", color="#1e3a8a", ha="center", va="center", zorder=6)

    _rbox(ax, 0.705, 0.57, 0.082, 0.08, fc="#fee2e2", ec="#dc2626", lw=1.8, rad=0.01, z=5)
    ax.text(0.746, 0.61, "s2\n(Primary)", fontsize=11, fontweight="bold", color="#991b1b", ha="center", va="center", zorder=6)

    _rbox(ax, 0.705, 0.295, 0.082, 0.08, fc="#dcfce7", ec="#15803d", lw=1.8, rad=0.01, z=5)
    ax.text(0.746, 0.335, "s3\n(Backup)", fontsize=11, fontweight="bold", color="#166534", ha="center", va="center", zorder=6)

    _rbox(ax, 0.858, 0.43, 0.075, 0.08, fc="#dbeafe", ec="#1d4ed8", lw=1.8, rad=0.01, z=5)
    ax.text(0.8955, 0.47, "s4\n(Edge)", fontsize=11, fontweight="bold", color="#1e3a8a", ha="center", va="center", zorder=6)

    # Links
    ax.plot([0.64, 0.70], [0.495, 0.60], color="#dc2626", lw=3.6, ls="--", zorder=4)
    ax.plot([0.792, 0.853], [0.60, 0.495], color="#475569", lw=2.4, zorder=4)
    ax.plot([0.64, 0.70], [0.445, 0.345], color="#15803d", lw=2.8, zorder=4)
    ax.plot([0.792, 0.853], [0.345, 0.445], color="#15803d", lw=2.8, zorder=4)
    ax.plot([0.746, 0.746], [0.382, 0.562], color="#cbd5e1", lw=1.6, ls=":", zorder=4)

    # Callout on degraded link
    _rbox(ax, 0.552, 0.59, 0.138, 0.082, fc="#fef2f2", ec="#dc2626", lw=1.4, rad=0.008, z=6)
    ax.text(0.621, 0.631, "Port Status: UP\n20% Packet Loss", fontsize=10.2, fontweight="bold", color="#b91c1c", ha="center", va="center", zorder=7)

    ax.text(0.746, 0.245, "Healthy backup path sits unused",
            fontsize=11.2, fontweight="bold", color="#166534", ha="center", va="center", zorder=6)

    _rbox(ax, 0.55, 0.085, 0.39, 0.06, fc="#1e293b", ec="#1e293b", lw=0, rad=0.008, z=3)
    ax.text(0.745, 0.115, "Degraded link stays active — throughput collapses",
            fontsize=11.5, fontweight="bold", color="#fdba74", ha="center", va="center", zorder=4)

    out = os.path.join(OUT_DIR, "video_slide1_problem.png")
    fig.savefig(out, dpi=120)
    plt.close(fig)
    print(f"Saved {out}")


def make_slide2_existing() -> None:
    fig, ax = plt.subplots(figsize=(16, 9), dpi=120)
    fig.subplots_adjust(left=0, right=1, top=1, bottom=0)
    fig.patch.set_facecolor("#f8fafc")
    ax.set_facecolor("#f8fafc")
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.axis("off")

    # Top title bar
    _rbox(ax, 0.02, 0.87, 0.96, 0.10, fc="#0f172a", ec="#0f172a", lw=0, rad=0.012, z=2)
    ax.text(0.045, 0.935, "PART 2: EXISTING APPROACHES & LIMITATIONS",
            fontsize=22, fontweight="bold", color="#ffffff", va="center", zorder=3)
    ax.text(0.045, 0.892, "Three Standard SDN Baselines Benchmarked Against VeriHeal-SDN (B1, B2, B3)",
            fontsize=13, color="#93c5fd", va="center", zorder=3)

    # ================= COL 1: B1 =================
    _rbox(ax, 0.025, 0.145, 0.295, 0.685, fc="#ffffff", ec="#94a3b8", lw=1.6, rad=0.015, z=2)
    _rbox(ax, 0.042, 0.735, 0.261, 0.075, fc="#f1f5f9", ec="#475569", lw=1.4, rad=0.01, z=3)
    ax.text(0.1725, 0.772, "B1: Static Shortest Path\n(Ryu + Dijkstra)", fontsize=13.5, fontweight="bold", color="#1e293b", ha="center", va="center", zorder=4)

    # Clean mini diamond showing stuck path
    p1, p2, p3, p4 = (0.075, 0.56), (0.1725, 0.65), (0.1725, 0.47), (0.27, 0.56)
    ax.plot([p1[0], p2[0]], [p1[1], p2[1]], color="#dc2626", lw=3.0, ls="--", zorder=3)
    ax.plot([p2[0], p4[0]], [p2[1], p4[1]], color="#dc2626", lw=2.4, zorder=3)
    ax.plot([p1[0], p3[0]], [p1[1], p3[1]], color="#cbd5e1", lw=2.0, zorder=2)
    ax.plot([p3[0], p4[0]], [p3[1], p4[1]], color="#cbd5e1", lw=2.0, zorder=2)
    for (nx, ny), lbl, fc, ec, tc in [
        (p1, "s1", "#eff6ff", "#1d4ed8", "#1e3a8a"),
        (p2, "s2", "#fee2e2", "#dc2626", "#991b1b"),
        (p3, "s3", "#f8fafc", "#cbd5e1", "#94a3b8"),
        (p4, "s4", "#eff6ff", "#1d4ed8", "#1e3a8a"),
    ]:
        c = Ellipse((nx, ny), width=0.046 * (9 / 16), height=0.046, facecolor=fc, edgecolor=ec, lw=1.8, zorder=5)
        ax.add_patch(c)
        ax.text(nx, ny, lbl, ha="center", va="center", fontsize=10, fontweight="bold", color=tc, zorder=6)

    _rbox(ax, 0.045, 0.31, 0.255, 0.11, fc="#fef2f2", ec="#ef4444", lw=1.3, rad=0.01, z=3)
    ax.text(0.1725, 0.388, "Limitation", fontsize=11.5, fontweight="bold", color="#991b1b", ha="center", va="center", zorder=4)
    ax.text(0.1725, 0.342, "Reacts only to hard LINK_DOWN\nBlind to loss & jitter",
            fontsize=10.5, color="#7f1d1d", ha="center", va="center", linespacing=1.25, zorder=4)

    _rbox(ax, 0.045, 0.175, 0.255, 0.10, fc="#1e293b", ec="#1e293b", lw=0, rad=0.008, z=3)
    ax.text(0.1725, 0.240, "0 Reroutes", fontsize=14, fontweight="bold", color="#fca5a5", ha="center", va="center", zorder=4)
    ax.text(0.1725, 0.198, "80.0% PDR @ 30% loss", fontsize=10.5, color="#e2e8f0", ha="center", va="center", zorder=4)

    # ================= COL 2: B2 =================
    _rbox(ax, 0.352, 0.145, 0.296, 0.685, fc="#ffffff", ec="#ea580c", lw=2.0, rad=0.015, z=2)
    _rbox(ax, 0.369, 0.735, 0.262, 0.075, fc="#fff7ed", ec="#ea580c", lw=1.5, rad=0.01, z=3)
    ax.text(0.50, 0.772, "B2: Byte-Counter Balancer\n(tx_bytes Utilization)", fontsize=13.5, fontweight="bold", color="#9a3412", ha="center", va="center", zorder=4)

    ax.text(0.50, 0.688, "The TCP Backoff Trap", fontsize=12, fontweight="bold", color="#c2410c", ha="center", zorder=3)

    steps = [
        ("1. Link suffers 20% loss", "#fee2e2", "#dc2626", "#991b1b"),
        ("2. TCP backs off (85 → 22 Mbps)", "#ffedd5", "#ea580c", "#9a3412"),
        ("3. tx_bytes counter drops low", "#fef9c3", "#ca8a04", "#854d0e"),
        ("4. Misread as 'lightly loaded'", "#fee2e2", "#dc2626", "#991b1b"),
    ]
    for idx, (txt, fc, ec, tc) in enumerate(steps):
        sy = 0.608 - idx * 0.095
        _rbox(ax, 0.372, sy, 0.256, 0.056, fc=fc, ec=ec, lw=1.3, rad=0.008, z=3)
        ax.text(0.50, sy + 0.028, txt, fontsize=10.8, fontweight="bold", color=tc, ha="center", va="center", zorder=4)
        if idx < 3:
            _arrow(ax, 0.50, sy - 0.004, 0.50, sy - 0.035, color="#c2410c", lw=1.8)

    _rbox(ax, 0.372, 0.175, 0.256, 0.10, fc="#1e293b", ec="#1e293b", lw=0, rad=0.008, z=3)
    ax.text(0.50, 0.240, "Trapped on Lossy Link", fontsize=13.5, fontweight="bold", color="#fdba74", ha="center", va="center", zorder=4)
    ax.text(0.50, 0.198, "0 Reroutes  |  86.7% PDR @ 20% loss", fontsize=10.2, color="#e2e8f0", ha="center", va="center", zorder=4)

    # ================= COL 3: B3 =================
    _rbox(ax, 0.68, 0.145, 0.295, 0.685, fc="#ffffff", ec="#dc2626", lw=1.6, rad=0.015, z=2)
    _rbox(ax, 0.697, 0.735, 0.261, 0.075, fc="#fef2f2", ec="#dc2626", lw=1.4, rad=0.01, z=3)
    ax.text(0.8275, 0.772, "B3: Unverified LLM\n(Open-Loop AI Rules)", fontsize=13.5, fontweight="bold", color="#991b1b", ha="center", va="center", zorder=4)

    # Clean open-loop diagram
    _rbox(ax, 0.70, 0.525, 0.08, 0.08, fc="#eff6ff", ec="#2563eb", lw=1.6, rad=0.01, z=4)
    ax.text(0.74, 0.565, "LLM", fontsize=12, fontweight="bold", color="#1e40af", ha="center", va="center", zorder=5)
    _rbox(ax, 0.875, 0.525, 0.08, 0.08, fc="#fee2e2", ec="#dc2626", lw=1.6, rad=0.01, z=4)
    ax.text(0.915, 0.565, "OVS", fontsize=12, fontweight="bold", color="#991b1b", ha="center", va="center", zorder=5)
    _arrow(ax, 0.785, 0.565, 0.87, 0.565, color="#dc2626", lw=2.6)
    ax.text(0.8275, 0.62, "No Safety Gate", fontsize=10.5, fontweight="bold", color="#dc2626", ha="center", va="center", zorder=5)

    _rbox(ax, 0.70, 0.31, 0.255, 0.11, fc="#fef2f2", ec="#ef4444", lw=1.3, rad=0.01, z=3)
    ax.text(0.8275, 0.388, "Limitation", fontsize=11.5, fontweight="bold", color="#991b1b", ha="center", va="center", zorder=4)
    ax.text(0.8275, 0.342, "Hallucinated fields (tp_dst),\nloops, blackholes & LLDP drops",
            fontsize=10.5, color="#7f1d1d", ha="center", va="center", linespacing=1.25, zorder=4)

    _rbox(ax, 0.70, 0.175, 0.255, 0.10, fc="#1e293b", ec="#1e293b", lw=0, rad=0.008, z=3)
    ax.text(0.8275, 0.240, "30–90% Unsafe Rules", fontsize=13.5, fontweight="bold", color="#fca5a5", ha="center", va="center", zorder=4)
    ax.text(0.8275, 0.198, "Only 20%–56% live accuracy", fontsize=10.5, color="#e2e8f0", ha="center", va="center", zorder=4)

    # Bottom transition banner
    _rbox(ax, 0.025, 0.032, 0.95, 0.08, fc="#eff6ff", ec="#1d4ed8", lw=1.6, rad=0.012, z=2)
    ax.text(0.50, 0.072, "Solution Needed:   Deterministic Rule Verifier   +   Multi-Metric Brownout Self-Healing",
            fontsize=14, fontweight="bold", color="#1e3a8a", ha="center", va="center", zorder=3)

    out = os.path.join(OUT_DIR, "video_slide2_existing.png")
    fig.savefig(out, dpi=120)
    plt.close(fig)
    print(f"Saved {out}")


def make_slide3_solution() -> None:
    fig, ax = plt.subplots(figsize=(16, 9), dpi=120)
    fig.subplots_adjust(left=0, right=1, top=1, bottom=0)
    fig.patch.set_facecolor("#f8fafc")
    ax.set_facecolor("#f8fafc")
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.axis("off")

    # Top header bar
    _rbox(ax, 0.02, 0.87, 0.96, 0.10, fc="#0f172a", ec="#0f172a", lw=0, rad=0.012, z=2)
    ax.text(0.045, 0.935, "PART 3: PROPOSED SOLUTION — VERIHEAL-SDN",
            fontsize=22, fontweight="bold", color="#ffffff", va="center", zorder=3)
    ax.text(0.045, 0.892, "Two Closed-Loop Upgrades Inside a Ryu OpenFlow v1.3 Controller",
            fontsize=13, color="#86efac", va="center", zorder=3)

    # ================= LEFT CARD: UPGRADE 1 =================
    _rbox(ax, 0.025, 0.05, 0.46, 0.78, fc="#ffffff", ec="#2563eb", lw=1.8, rad=0.015, z=2)
    _rbox(ax, 0.045, 0.74, 0.42, 0.068, fc="#eff6ff", ec="#2563eb", lw=1.4, rad=0.01, z=3)
    ax.text(0.255, 0.774, "Upgrade 1: Verified Prompt Programming",
            fontsize=15.8, fontweight="bold", color="#1e3a8a", ha="center", va="center", zorder=4)

    # Closed-loop diagram
    _rbox(ax, 0.065, 0.615, 0.25, 0.075, fc="#f8fafc", ec="#64748b", lw=1.4, rad=0.01, z=3)
    ax.text(0.19, 0.665, "Plain-English Intent", fontsize=11, fontweight="bold", color="#334155", ha="center", va="center", zorder=4)
    ax.text(0.19, 0.635, "ACL · QoS · Rate · Path · Isolate", fontsize=9.8, color="#64748b", ha="center", va="center", zorder=4)

    _arrow(ax, 0.19, 0.608, 0.19, 0.558, color="#2563eb", lw=2.2)

    _rbox(ax, 0.065, 0.475, 0.25, 0.075, fc="#fff7ed", ec="#ea580c", lw=1.6, rad=0.01, z=3)
    ax.text(0.19, 0.525, "Local Ollama LLM", fontsize=11.5, fontweight="bold", color="#9a3412", ha="center", va="center", zorder=4)
    ax.text(0.19, 0.495, "Llama-3.1-8B / Qwen2.5-Coder", fontsize=9.6, color="#c2410c", ha="center", va="center", zorder=4)

    _arrow(ax, 0.19, 0.468, 0.19, 0.418, color="#2563eb", lw=2.2)

    _rbox(ax, 0.065, 0.325, 0.25, 0.085, fc="#ecfdf5", ec="#059669", lw=2.0, rad=0.01, z=3)
    ax.text(0.19, 0.382, "7-Invariant Verifier", fontsize=12, fontweight="bold", color="#065f46", ha="center", va="center", zorder=4)
    ax.text(0.19, 0.348, "Deterministic NetworkX Gate", fontsize=9.8, color="#047857", ha="center", va="center", zorder=4)

    # Feedback repair loop arrow on the right side of the 2 boxes
    repair_arr = FancyArrowPatch(
        (0.322, 0.368), (0.322, 0.512),
        connectionstyle="arc3,rad=0.45",
        arrowstyle="-|>,head_length=8,head_width=4.5",
        color="#dc2626", linewidth=2.2, zorder=5,
    )
    ax.add_patch(repair_arr)
    _rbox(ax, 0.348, 0.40, 0.118, 0.08, fc="#fef2f2", ec="#dc2626", lw=1.2, rad=0.008, z=4)
    ax.text(0.407, 0.453, "Repair Loop", fontsize=10, fontweight="bold", color="#991b1b", ha="center", va="center", zorder=5)
    ax.text(0.407, 0.422, "up to 3 retries", fontsize=9.2, color="#b91c1c", ha="center", va="center", zorder=5)

    # Pass arrow down to OVS
    _arrow(ax, 0.19, 0.318, 0.19, 0.268, color="#059669", lw=2.4)
    ax.text(0.245, 0.293, "PASS", fontsize=9.8, fontweight="bold", color="#059669", ha="center", va="center", zorder=5)

    # 3 check pills + OVS target
    _rbox(ax, 0.065, 0.185, 0.385, 0.072, fc="#dbeafe", ec="#1d4ed8", lw=1.6, rad=0.01, z=3)
    ax.text(0.2575, 0.233, "Safe OpenFlow v1.3 Install (OFPFlowMod / MeterMod)", fontsize=10.6, fontweight="bold", color="#1e3a8a", ha="center", va="center", zorder=4)
    ax.text(0.2575, 0.203, "Checks: Schema · Actions · LLDP/ARP · Conflicts · Shadowing · Loops · Blackholes", fontsize=8.6, color="#1e40af", ha="center", va="center", zorder=4)

    _rbox(ax, 0.055, 0.085, 0.40, 0.06, fc="#1e293b", ec="#1e293b", lw=0, rad=0.008, z=3)
    ax.text(0.255, 0.115, "0.0% Unsafe Rules   |   +38 to +56 pp Live Accuracy",
            fontsize=11.5, fontweight="bold", color="#86efac", ha="center", va="center", zorder=4)

    # ================= RIGHT CARD: UPGRADE 2 =================
    _rbox(ax, 0.515, 0.05, 0.46, 0.78, fc="#ffffff", ec="#059669", lw=1.8, rad=0.015, z=2)
    _rbox(ax, 0.535, 0.74, 0.42, 0.068, fc="#ecfdf5", ec="#059669", lw=1.4, rad=0.01, z=3)
    ax.text(0.745, 0.774, "Upgrade 2: Multi-Metric Brownout Healing",
            fontsize=15.5, fontweight="bold", color="#065f46", ha="center", va="center", zorder=4)

    # Formula bar
    _rbox(ax, 0.545, 0.615, 0.40, 0.085, fc="#f8fafc", ec="#059669", lw=1.4, rad=0.01, z=3)
    ax.text(0.745, 0.674, "Polled Every T = 250 ms  (Loss + RTT Jitter + Drops)", fontsize=10.5, fontweight="bold", color="#065f46", ha="center", va="center", zorder=4)
    ax.text(0.745, 0.638, "H(l) = wL·L + wJ·J + wD·D     →     c(l) = c0(l) + γ·H(l)",
            fontsize=11.8, fontweight="bold", style="italic", color="#0f172a", ha="center", va="center", zorder=4)

    # Asymmetric Hysteresis pills
    _rbox(ax, 0.545, 0.505, 0.19, 0.072, fc="#fef2f2", ec="#dc2626", lw=1.3, rad=0.008, z=3)
    ax.text(0.64, 0.553, "3 Bad Samples (750 ms)", fontsize=10.2, fontweight="bold", color="#991b1b", ha="center", va="center", zorder=4)
    ax.text(0.64, 0.523, "DEGRADED → Cost Spikes", fontsize=9.5, color="#b91c1c", ha="center", va="center", zorder=4)

    _rbox(ax, 0.755, 0.505, 0.19, 0.072, fc="#ecfdf5", ec="#059669", lw=1.3, rad=0.008, z=3)
    ax.text(0.85, 0.553, "10 Clean Samples (2.5 s)", fontsize=10.2, fontweight="bold", color="#065f46", ha="center", va="center", zorder=4)
    ax.text(0.85, 0.523, "RESTORED → Zero Flapping", fontsize=9.5, color="#047857", ha="center", va="center", zorder=4)

    # Healed diamond topology diagram
    _rbox(ax, 0.545, 0.185, 0.40, 0.285, fc="#f8fafc", ec="#94a3b8", lw=1.2, rad=0.012, z=3)

    _rbox(ax, 0.565, 0.305, 0.068, 0.065, fc="#dbeafe", ec="#1d4ed8", lw=1.6, rad=0.01, z=5)
    ax.text(0.599, 0.3375, "s1", fontsize=11.5, fontweight="bold", color="#1e3a8a", ha="center", va="center", zorder=6)

    _rbox(ax, 0.71, 0.39, 0.072, 0.062, fc="#fee2e2", ec="#dc2626", lw=1.6, rad=0.01, z=5)
    ax.text(0.746, 0.421, "s2", fontsize=11.5, fontweight="bold", color="#991b1b", ha="center", va="center", zorder=6)

    _rbox(ax, 0.71, 0.22, 0.072, 0.062, fc="#dcfce7", ec="#059669", lw=2.0, rad=0.01, z=5)
    ax.text(0.746, 0.251, "s3", fontsize=11.5, fontweight="bold", color="#065f46", ha="center", va="center", zorder=6)

    _rbox(ax, 0.858, 0.305, 0.068, 0.065, fc="#dbeafe", ec="#1d4ed8", lw=1.6, rad=0.01, z=5)
    ax.text(0.892, 0.3375, "s4", fontsize=11.5, fontweight="bold", color="#1e3a8a", ha="center", va="center", zorder=6)

    # Links: degraded faded red, active backup bold green with arrows
    ax.plot([0.638, 0.705], [0.358, 0.412], color="#fca5a5", lw=2.6, ls="--", zorder=4)
    ax.plot([0.787, 0.853], [0.412, 0.358], color="#cbd5e1", lw=1.8, zorder=4)
    _arrow(ax, 0.636, 0.312, 0.706, 0.258, color="#059669", lw=3.2, z=5)
    _arrow(ax, 0.786, 0.258, 0.856, 0.312, color="#059669", lw=3.2, z=5)

    ax.text(0.628, 0.415, "Avoided\n(c = 8.32)", fontsize=9.5, fontweight="bold", color="#dc2626", ha="center", va="center", zorder=6)
    ax.text(0.746, 0.198, "Verified Backup Path + Automatic RCA Report", fontsize=10.2, fontweight="bold", color="#065f46", ha="center", va="center", zorder=6)

    _rbox(ax, 0.545, 0.085, 0.40, 0.06, fc="#1e293b", ec="#1e293b", lw=0, rad=0.008, z=3)
    ax.text(0.745, 0.115, "~756 ms Failover   |   99.83% PDR @ 20% Loss",
            fontsize=11.5, fontweight="bold", color="#86efac", ha="center", va="center", zorder=4)

    out = os.path.join(OUT_DIR, "video_slide3_solution.png")
    fig.savefig(out, dpi=120)
    plt.close(fig)
    print(f"Saved {out}")


if __name__ == "__main__":
    make_slide1_problem()
    make_slide2_existing()
    make_slide3_solution()
