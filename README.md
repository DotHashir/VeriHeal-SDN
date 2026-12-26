# VeriHeal-SDN

**An LLM-Driven Intent-Based and Self-Healing SDN Controller with Deterministic Rule Verification**

*Authors: Muhammad Hashir Saleem (CMS ID: 549261) & Saadain Zahid (CMS ID: 540229) — BESE-16A | EE-353 Computer Networks*

---

## Overview

VeriHeal-SDN is an OpenFlow v1.3 SDN controller suite built on Ryu that addresses two core reliability gaps in programmable networks (detailed in [docs/Proposal.md](docs/Proposal.md)):

1. **Verified Intent Translation (`veriheal/intent_parser.py` + `veriheal/verifier.py`)**
   Translates natural-language operator policies across 5 categories (*ACL, QoS, Rate Limit via OpenFlow v1.3 `OFPMeterMod`, Path Preference/Avoidance, Isolation*) into OpenFlow v1.3 rules using a local LLM (Ollama `Llama-3.1-8B` / `Qwen2.5-Coder`, with a deterministic offline synthesizer fallback). Every candidate rule set is gated by a **Deterministic NetworkX Rule Verifier** checking 7 safety violation classes (schema/value errors, non-whitelisted actions, LLDP/ARP control-plane blocking, equal-priority conflicts, forward & reverse rule shadowing with IPv4 CIDR overlap, forwarding loops, and blackholes) with localized diagnostic feedback for up to **3 repair retries**.

2. **Multi-Metric Brownout Self-Healing (`veriheal/self_healing.py`)**
   Polls per-link loss $L$, active probe RTT jitter $J$, and drop delta $D$ every $T = 250\text{ ms}$, computing composite health penalty and health-aware link cost:
   $$H(l) = w_L \cdot L + w_J \cdot J + w_D \cdot D, \quad c(l) = c_0(l) + \gamma \cdot H(l)$$
   Applies **3-sample degradation / 10-sample restoration hysteresis**, verifies backup routes via `RuleVerifier` before reprogramming switches, and emits structured **Root-Cause Analysis (RCA)** reports.

---

## Repository Structure

```text
VeriHeal-SDN/
├── veriheal/                    # Core SDN controller & verification package
│   ├── controller.py            # Ryu OpenFlow v1.3 controller, REST API & 250 ms telemetry loop
│   ├── intent_parser.py         # LLM intent translator + 3-retry Verified Prompt Programming
│   ├── verifier.py              # Deterministic NetworkX rule verifier (7 violation classes)
│   ├── self_healing.py          # Eq. (1) health engine, hysteresis, RCA reports & B1/B2/P modes
│   └── topology.py              # 4-switch diamond Mininet topology + tc-netem fault injector
├── web/                         # Interactive Web Demo Console (zero external web dependencies)
│   ├── server.py                # Python HTTP server (built-in live simulator + Ryu proxy)
│   ├── index.html               # Interactive topology, intent compiler, RCA & E1–E3 views
│   ├── styles.css
│   └── app.js
├── evaluation/                  # Simulation, benchmark suite & figure/report generators
│   ├── demo_simulation.py       # Headless end-to-end simulation (no root/Mininet needed)
│   ├── intent_dataset.py        # 100-intent E1 benchmark dataset across 5 categories
│   ├── experiments.py           # Full E1–E3 evaluation suite (30 trials, Welch's t-test)
│   ├── generate_charts.py       # Publication SVG/PNG chart generator
│   └── build_report_pdf.py      # Milestone report builder
├── results/                     # Experimental outputs & hardware lab traces
│   ├── simulation/              # experiment_results.json, demo & test logs
│   ├── hardware/                # Jetson Orin Nano & OVS hardware benchmark results (E1–E3)
│   └── figures/                 # Generated SVG/PNG evaluation figures
├── lab_kit/                     # Hardware testbed setup & benchmark scripts (Jetson / Pi 5 / OVS)
├── docs/                        # Proposal, Milestone Report, Viva Guide, Lab Playbook & Slides
├── tests/                       # Automated unit & integration test suite (26 tests)
├── Dockerfile                   # Multi-arch (arm64/amd64) Ryu controller image
├── Makefile                     # Convenience targets (`make ui`, `make demo`, `make test`, `make eval`)
├── pyproject.toml               # Python package & test metadata
└── requirements.txt             # Controller & test dependencies
```

---

## Quick Start

### 1. Launch the Interactive Web Demo Console (No Root or Mininet Required)
```bash
python3 web/server.py --port 8090
# or: make ui
```
Open `http://127.0.0.1:8090` to interactively demo the 4-switch diamond topology, inject gray-failure brownouts, compare `P` vs `B1`/`B2` routing modes, compile natural-language intents with/without `RuleVerifier`, inspect RCA reports, and view E1–E3 benchmarks. You can also connect the console directly to a running Ryu controller from the sidebar.

### 2. Run Headless Simulation, Experiments (E1–E3), and Unit Tests
```bash
python3 evaluation/demo_simulation.py           # or: make demo
python3 evaluation/experiments.py               # or: make eval
python3 -m unittest discover -s tests -v        # or: make test
```

### 3. Run Live with Ryu, Ollama & Mininet (`tc-netem`)
```bash
# Terminal 1: Start Ryu OpenFlow v1.3 controller
ryu-manager --observe-links veriheal/controller.py

# Terminal 2: Launch 4-switch diamond Mininet fabric with optional brownout
sudo python3 veriheal/topology.py --brownout-loss 20 --brownout-jitter 15

# Terminal 3: Interact via Northbound REST API
curl -X POST http://127.0.0.1:8080/veriheal/intent \
     -H "Content-Type: application/json" \
     -d '{"intent": "Prioritize VoIP traffic from h1 to h4"}'

curl -X DELETE http://127.0.0.1:8080/veriheal/intent/INTENT-0001

curl -X POST http://127.0.0.1:8080/veriheal/brownout \
     -H "Content-Type: application/json" \
     -d '{"u": 1, "v": 2, "loss_rate": 0.20, "jitter_ms": 12.0, "drop_delta": 35, "samples": 3}'

curl http://127.0.0.1:8080/veriheal/rca_reports
curl http://127.0.0.1:8080/veriheal/status
```
*(Optional: set `VERIHEAL_API_TOKEN=<secret>` to require `X-VeriHeal-Token` or `Authorization: Bearer` on mutating REST endpoints.)*

---

## Key Evaluation Results (H1–H5)

| Experiment | Metric | VeriHeal-SDN (`P`) | Baselines (`B1`/`B2`/`B3`) | Hypothesis |
| :--- | :--- | :---: | :---: | :---: |
| **E1** (Live Ollama `Llama-3.1-8B`, 100 intents) | Valid compilation accuracy | **94.0%** (+38 pp) | 56.0% (`B3`) | **H1 Pass** |
| **E1** (Live Ollama `Qwen2.5-Coder-7B`, 100 intents) | Valid compilation accuracy | **86.0%** (+56 pp) | 30.0% (`B3`) | **H1** (+20 pp gain) |
| **E1** (Live Ollama, both models) | Unsafe rules installed / TPR | **0.0%** / **100.0%** | 30.0%–50.0% (`B3`) | **H2 Pass** |
| **E2** (20% Brownout) | Packet Delivery Ratio (PDR) | **99.83%** | 86.67% (`B1`, `B2`) | **H5 Pass** |
| **E2** (10%–20% Loss) | Failover convergence time | **~756 ms** | Never reroutes (`INF`) | **H4 Pass** |
| **E3** (Jetson Nano) | Verifier latency @ 1,000 rules | **4.91 ms** | < 50 ms bound | **H3 Pass** |

---

## Documentation
- [Project Proposal](docs/Proposal.md)
- [Stage 2 Milestone Report (PDF)](docs/Milestone_Report.pdf) / [Markdown](docs/Milestone_Report.md)
- [Architecture & Viva Guide](docs/EXPLANATION.md)
- [Hardware Lab Playbook](docs/LAB_PLAYBOOK.md)
- [Presentation Deck](docs/VeriHeal_SDN_Presentation.pptx)
