# VeriHeal-SDN: An LLM-Driven Intent-Based and Self-Healing SDN Controller with Deterministic Rule Verification

**Muhammad Hashir Saleem** (CMS ID: 549261, Section: A) &nbsp;|&nbsp; **Saadain Zahid** (CMS ID: 540229, Section: A)  
*National University of Sciences and Technology (NUST) — School of Electrical Engineering and Computer Science (SEECS)*  
*Class: BESE-16A &nbsp;|&nbsp; Course: EE-353 Computer Networks &nbsp;|&nbsp; Instructor: Ali Hassan &nbsp;|&nbsp; Lab Engineer: Rafia Ahmad &nbsp;|&nbsp; Stage 3: Final Research Report*

---

## Abstract

Software-Defined Networking (SDN) centralizes network programmability via OpenFlow v1.3, yet operational networks still suffer from two coupled reliability failures: **(P1)** authoring low-level match-action rules manually or with unverified Large Language Models (LLMs) introduces forwarding loops, priority conflicts, rule shadowing, blackholes, and accidental drops of control-plane frames; and **(P2)** utilization-based load balancers that poll byte counters (`tx_bytes`) misread partial link brownouts (gray failures) as lightly loaded links because TCP congestion backoff drives measured throughput downward, pinning flows to lossy paths. We present **VeriHeal-SDN**, a Ryu-based OpenFlow v1.3 controller that unifies (i) *Closed-Loop Verified Prompt Programming*, pairing local open-weight LLMs (Ollama `Llama-3.1-8B` and `Qwen2.5-Coder-7B`) with a deterministic 7-invariant NetworkX verifier and localized 3-retry repair loop prior to switch programming, and (ii) *Multi-Metric Brownout Self-Healing*, polling per-link loss, active-probe RTT jitter, and drop delta every $T = 250\text{ ms}$ with asymmetric hysteresis (3 samples to degrade, 10 samples to restore) to drive health-weighted Dijkstra rerouting and structured Root-Cause Analysis (RCA) reporting. Evaluated across a 100-intent benchmark, 30-trial statistical brownout simulations, live 4-model Ollama inference, and an NVIDIA Jetson Nano ARM64 + Open vSwitch (`tc-netem` / `iperf3`) hardware testbed, VeriHeal-SDN raises live `Llama-3.1-8B` compilation accuracy from 56.0% to **94.0% (+38.0 pp)** and `Qwen2.5-Coder-7B` from 30.0% to **86.0% (+56.0 pp)** while cutting unsafe rule installations from 30%–90% down to **0.0% (100% interception TPR)**. Under 20% brownout loss, VeriHeal-SDN converges in **756.5 ms**, raising Packet Delivery Ratio (PDR) from 86.67% (`tx_bytes` baseline) to **99.83%** (Welch $t = 2477.6$, $p < 0.0001$), while running in **2.59 ms** at 500 rules on Jetson Nano hardware (38.6× below our 100 ms bound).

**Index Terms—** Software-Defined Networking (SDN), OpenFlow v1.3, Ryu, Intent-Based Networking (IBN), Large Language Models (LLMs), Formal Rule Verification, Gray Failure, Self-Healing Networks, Root-Cause Analysis.

---

## I. Introduction

Software-Defined Networking (SDN) decouples the logically centralized control plane from distributed packet-forwarding switches via southbound protocols such as OpenFlow v1.3 [1]. Although centralization simplifies global visibility, deploying resilient policies in campus and enterprise fabrics remains brittle in practice. Operators must translate declarative business requirements (e.g., *"Prioritize VoIP traffic from h1 to h4"* or *"Isolate compromised host h2"*) into ordered `OFPFlowMod` and `OFPMeterMod` instructions across multiple switches. A single misplaced wildcard, equal-priority conflict, or erroneous egress port can silently blackhole traffic, create a forwarding loop, or sever Link Layer Discovery Protocol (LLDP) and Address Resolution Protocol (ARP) control-plane reachability.

Recent work explores Intent-Based Networking (IBN) [2], [7] and Large Language Models (LLMs) [8]–[10] to bridge this semantic "intent gap." However, LLMs are stochastic generators prone to hallucinating invalid OpenFlow match fields (such as OpenFlow v1.0 `tp_dst` in an OpenFlow v1.3 pipeline), omitting egress actions, or emitting conflicting priorities [11], [12]. Simultaneously, even when rules are installed correctly, physical networks frequently experience *gray failures* (brownouts)—partial link degradation exhibiting 5%–30% packet loss or elevated latency jitter while the physical port remains administratively `UP` [3], [4]. Conventional static shortest-path controllers never react to brownouts, and reactive load balancers that rely on `OFPPortStats` byte counters (`tx_bytes`) suffer from a counterintuitive inversion: packet loss triggers TCP congestion backoff, reducing transmitted bytes and tricking the balancer into treating the failing link as lightly utilized.

To solve both problems within one cohesive architecture, we design, implement, and evaluate **VeriHeal-SDN**. Our contributions are fourfold: (1) a 5-category natural-language intent compiler backed by local quantized Ollama models and gated by a deterministic 7-invariant NetworkX verifier with a 3-retry localized repair loop; (2) a $T = 250\text{ ms}$ multi-metric brownout detection and asymmetric-hysteresis rerouting engine that verifies backup paths before reprogramming switches and emits machine-readable Root-Cause Analysis (RCA) reports; (3) complete implementation of three comparative baselines (**B1** static Dijkstra, **B2** `tx_bytes` load balancer, **B3** unverified LLM ablation) alongside a 100-intent benchmark, 26 automated unit/integration tests, and an interactive web console; and (4) dual validation via 30-trial discrete-event statistical experiments and physical hardware benchmarking on an NVIDIA Jetson Nano ARM64 controller paired with Open vSwitch (`tc-netem` + `iperf3`) and four live open-weight LLMs.

---

## II. Problem Statement and Motivation

This project directly addresses two coupled real-world reliability failures in OpenFlow v1.3 SDN deployments:

- **(P1) Operational Complexity and Unverified Policy Compilation:** Hand-coding OpenFlow v1.3 match fields, priorities, queues, and meters across multi-hop topologies is slow and error-prone. While LLMs lower the authoring barrier, our live measurements show that unverified open-weight LLMs (1.5B–8B parameters) install unsafe or malformed rules on **30%–90%** of adversarial/tricky prompts and succeed on only **20%–56%** of valid intents in a single pass. Deploying LLM outputs directly to switches without deterministic pre-installation verification is unacceptable in production networks.
- **(P2) Gray-Failure (Brownout) Blindness in Byte-Counter Routing:** Hardware link flaps, optical transceiver degradation, and interface buffer corruption commonly manifest as partial packet loss (5%–30%) or jitter spikes without triggering an `OFPPS_LINK_DOWN` port-down interrupt [3]. Static shortest-path routing (**B1**) ignores packet loss entirely. Worse, utilization-based balancers (**B2**) computing link cost from `tx_bytes` observe throughput collapsing under TCP backoff (e.g., from 85 Mbps to ~22 Mbps at 20% loss), lower the computed link cost, and keep traffic pinned to the failing link.

Solving (P1) and (P2) together is essential because self-healing reroutes must themselves obey active security, QoS, and loop-freedom invariants, while intent compilation must target live, health-aware topologies rather than static snapshots.

---

## III. Related Work

Prior research spans three largely separate tracks: LLM-assisted intent translation, formal data-plane verification, and telemetry-driven SDN recovery.

- **Intent-Based Networking and LLMs:** IETF RFC 9315 formalizes the IBN lifecycle [2], and Leivadeas and Falkner survey IBN compilation architectures [7]. Wang *et al.* introduce NetConfEval [8], showing GPT-4 is promising yet brittle without structured validation. Dzeparoska *et al.* [9] map intents to VNF service-chain APIs via few-shot prompting, and Mani *et al.* [10] evaluate LLM-generated network scripts. None place a deterministic graph-based OpenFlow verifier inline before rule deployment.
- **Verification Guardrails:** Hallucination is inherent to neural generation [12]. Mondal *et al.* [11] propose *verified prompt programming* using GPT-4 and router verifiers, while Khurshid *et al.* introduced VeriFlow [13] for real-time OpenFlow invariant checking. However, VeriFlow assumes pre-authored rules and offers no intent translation or brownout healing, while Mondal *et al.* rely on cloud LLMs for CLI router configs without live telemetry recovery.
- **Telemetry-Driven Load Balancing and Recovery:** Huang *et al.* [3] characterize gray failures and Guo *et al.* [4] demonstrate active probing (Pingmesh). Owusu *et al.* [14] combine a Temporal Fusion Transformer with DQN for fat-tree load balancing, and Makiyah *et al.* [15] train a PPO agent for device-level recovery on Mininet/Faucet. Both require offline RL training, lack formal verification, and do not provide path-level brownout healing against a `tx_bytes` baseline.

**TABLE I.** Literature Comparison Matrix (2022–2026 Research & Foundational Baseline vs. VeriHeal-SDN)

| Work | Year | Target Problem | Existing Approach | Environment | Key Metrics | Main Limitation |
| :--- | :---: | :--- | :--- | :--- | :--- | :--- |
| **Wang *et al.* (NetConfEval) [8]** | 2024 | LLM translation of network configs | GPT-4 prototypes + P4 synthesizer | 4-task benchmark; P4 devices | Task correctness | Generation only; no OpenFlow verifier or runtime healing |
| **Mondal *et al.* [11]** | 2023 | LLM router config hallucinations | Verified prompt programming (GPT-4) | Cisco→Juniper; no-transit BGP | Automation leverage (6×–10×) | CLI router configs, cloud LLM; no OpenFlow or telemetry loop |
| **Dzeparoska *et al.* [9]** | 2024 | Intent to executable policy | Few-shot LLM (intent→policy→API) | VNF service chaining | Policy correctness | No graph-based loop/conflict verification before install |
| **Owusu *et al.* [14]** | 2025 | Dynamic SDN load balancing | Temporal Fusion Transformer + DQN | Mininet 16-host fat-tree + Ryu | Throughput, latency, loss | Utilization-driven; no brownout fault detection or intent UI |
| **Makiyah *et al.* [15]** | 2026 | Self-healing fault recovery | PPO RL agent selecting recovery | Mininet + Faucet + Prometheus | Reward; action accuracy (>85%) | Device-level resets, not path rerouting; no rule verifier |
| **Khurshid *et al.* (VeriFlow) [13]** | 2013 | OpenFlow rule-insertion faults | Real-time invariant checking | Emulated OpenFlow networks | Verification latency (ms) | Assumes rules pre-authored; no LLM intent or brownout healing |
| **VeriHeal-SDN (Ours)** | **2026** | **P1 (Intent Safety) + P2 (Brownouts)** | **Local Ollama LLM + 7-Inv. NetworkX Verifier + Health-Weighted Hysteresis** | **Jetson Nano ARM64 + OVS/`tc-netem` + Sim** | **Accuracy, TPR/FPR, PDR, Conv., Latency** | **Evaluated on 4-switch mesh; edge 8B LLM latency ~37–50 s** |

---

## IV. Existing Approach

We implement and benchmark three representative existing approaches as named baselines:

1. **B1 — Ryu + Static Dijkstra [6]:** Computes shortest paths using fixed base weights $c_0(l)$ and recomputes routes only upon hard physical link-down events (`OFPPS_LINK_DOWN`). *Limitation:* Completely blind to gray failures where links suffer 5%–30% loss or high jitter while remaining physically `UP`.
2. **B2 — Ryu + `tx_bytes` Load Balancer:** Polls `OFPPortStatsRequest` to measure link utilization $u(l) = \text{tx\_mbps} / \text{capacity\_mbps}$ and sets $c(l) = 1 + 4\cdot u(l)$. *Limitation:* Under brownout packet loss, TCP congestion backoff reduces `tx_bytes`, lowering computed link cost and pinning flows onto the failing path.
3. **B3 — Unverified LLM Intent Translation (Ablation):** Installs first-pass LLM-generated JSON rules directly into switches (`use_verifier=False`, `max_retries=0`). *Limitation:* Hallucinated match fields, missing egress ports, forwarding loops, priority conflicts, and LLDP/ARP drops propagate directly to the data plane.

---

## V. Proposed Methodology

![Fig. 1: VeriHeal-SDN Three-Plane System Architecture](../results/figures/fig_final_architecture.png)

### A. Closed-Loop Verified Prompt Programming
Operators submit free-form policies across five categories (**ACL**, **QoS**, **Rate Limiting**, **Path Preference**, and **Isolation**). A local open-weight LLM served by Ollama synthesizes candidate OpenFlow v1.3 rules as strict JSON. Before any `OFPFlowMod` reaches a switch, `RuleVerifier` (`veriheal/verifier.py`) checks **seven deterministic invariants** on a shadow flow table and topology graph: (1) `SCHEMA_ERROR`, (2) `UNSAFE_ACTION`, (3) `CONTROL_TRAFFIC_BLOCKED` (`LLDP 0x88cc`, `ARP 0x0806`, `0x88b5` probes), (4) `PRIORITY_CONFLICT`, (5) `RULE_SHADOWING` (forward & reverse with IPv4 CIDR overlap), (6) `FORWARDING_LOOP` (DFS cycle search), and (7) `BLACKHOLE`. Failures emit localized repair diagnostics back to the LLM for up to $K = 3$ retries; unrepairable adversarial prompts are deterministically blocked.

### B. Multi-Metric Brownout Self-Healing with Asymmetric Hysteresis
Every $T = 250\text{ ms}$, `SelfHealingEngine` (`veriheal/self_healing.py`) ingests per-link loss $L$, active-probe (`0x88b5`) RTT jitter $J$, and drop delta $D$, computing:

$$H(l) = w_L \cdot L + w_J \cdot J + w_D \cdot D, \qquad c(l) = c_0(l) + \gamma \cdot H(l) \tag{1}$$

with $w_L = 0.65$, $w_J = 0.008\text{ ms}^{-1}$, $w_D = 0.004\text{ pkt}^{-1}$, and $\gamma = 20.0$. A link transitions to `DEGRADED` after $H(l) > \theta_{\text{high}} = 0.05$ holds for **3 consecutive intervals (750 ms)** and restores only after $H(l) < \theta_{\text{low}} = 0.02$ for **10 consecutive intervals (2.5 s)**. Backup paths computed via Dijkstra are gated through `RuleVerifier` while preserving QoS queues and `OFPMeterMod` policies, stale rules are purged via cookie-scoped `OFPFC_DELETE`, and a structured JSON Root-Cause Analysis (RCA) report is archived.

---

## VI. Implementation and Experimental Setup

VeriHeal-SDN comprises ~4,577 LOC across five core modules in `veriheal/` (`controller.py`, `intent_parser.py`, `verifier.py`, `self_healing.py`, `topology.py`) plus a zero-dependency web console (`web/`), benchmark suite (`evaluation/`), hardware lab kit (`lab_kit/`), and **26 automated unit & integration tests** (`tests/test_veriheal.py`, 100% pass in 0.818 s). Deterministic priority stratification prevents security shadowing (`Isolation=210`, `ACL Block=200`, `Rate Limit=160`, `QoS=150`, `Path Preference=120`, `ACL Allow=110`, `Probes=50`, `Table-Miss=0`).

We evaluate on a 4-switch, 4-host redundant diamond topology (`s2` primary $c_0=1$, `s3` backup $c_0=2$, cross-tie $c_0=1$) using: (1) a 30-trial discrete-event simulation testbed (x86-64 Linux, Python 3.14.7, Welch's *t*-test at $\alpha=0.05$); and (2) physical hardware consisting of an **NVIDIA Jetson Nano 4 GB (ARM64, Python 3.8.10)** running Ryu + `tegrastats`, a live **Open vSwitch + `tc-netem` + `iperf3`** fabric, and **strict live Ollama inference** across four open-weight models (`Llama-3.1-8B`, `Qwen2.5-Coder-7B`, `Llama-3.2-3B`, `Qwen2.5-Coder-1.5B`).

---

## VII. Results and Analysis

### A. Experiment E1: Intent Translation & Deterministic Safety

| LLM Backend & Model | System | Valid Accuracy (%) | Gain vs. B3 | Unsafe Installed (%) | Verifier TPR (%) | False Rej. FPR (%) | Mean Retries | Mean Latency |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Live Ollama** `Llama-3.1-8B` | B3 (Unverified) | 56.0% | — | 30.0% | 70.0% | 0.0% | 0.00 | 26.75 s |
| **Live Ollama** `Llama-3.1-8B` | **P (VeriHeal-SDN)** | **94.0%** | **+38.0 pp** | **0.0%** | **100.0%** | 6.0% | 0.64 | 50.07 s |
| **Live Ollama** `Qwen2.5-Coder-7B` | B3 (Unverified) | 30.0% | — | 50.0% | 50.0% | 0.0% | 0.00 | 19.15 s |
| **Live Ollama** `Qwen2.5-Coder-7B` | **P (VeriHeal-SDN)** | **86.0%** | **+56.0 pp** | **0.0%** | **100.0%** | 14.0% | 0.66 | 36.94 s |
| **Live Ollama** `Llama-3.2-3B` | B3 (Unverified) | 30.0% | — | 50.0% | 50.0% | 0.0% | 0.00 | 7.42 s |
| **Live Ollama** `Llama-3.2-3B` | **P (VeriHeal-SDN)** | **48.0%** | **+18.0 pp** | **0.0%** | **100.0%** | 52.0% | 1.55 | 21.58 s |
| **Live Ollama** `Qwen2.5-Coder-1.5B` | B3 (Unverified) | 20.0% | — | 90.0% | 10.0% | 0.0% | 0.00 | 3.22 s |
| **Live Ollama** `Qwen2.5-Coder-1.5B` | **P (VeriHeal-SDN)** | **46.0%** | **+26.0 pp** | **0.0%** | **100.0%** | 54.0% | 1.20 | 5.76 s |
| **Simulation** Offline Emulator | B3 (Unverified) | 80.0% | — | 95.0% | 5.0% | 0.0% | 0.00 | 0.048 ms |
| **Simulation** Offline Emulator | **P (VeriHeal-SDN)** | **100.0%** | **+20.0 pp** | **0.0%** | **100.0%** | **0.0%** | 1.00 | 0.081 ms |

![Fig. 2: Experiment E1 Live Ollama 4-Model Benchmark](../results/figures/fig_final_e1_live_ollama.png)

### B. Experiment E2: Brownout Self-Healing (Simulation & Hardware OVS)

| Fault Scenario on `s1<->s2` | B1 PDR (%) | B2 (`tx_bytes`) PDR (%) | P (VeriHeal) PDR (%) | Goodput: P vs. B2 (Mbps) | Jitter: P vs. B2 (ms) | P Convergence (ms) | Welch *t* (P vs. B2) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| 5% Loss + 4 ms Jitter | 96.66 ± 0.01 | 96.66 ± 0.01 | **99.85 ± 0.22** | **91.68** vs. 86.00 | **1.87** vs. 3.26 | 756.13 ± 0.46 | 28.99* |
| 10% Loss + 6 ms Jitter | 93.33 ± 0.01 | 93.33 ± 0.01 | **99.92 ± 0.00** | **91.81** vs. 80.33 | **1.84** vs. 4.60 | 756.70 ± 0.52 | 1567.06* |
| 20% Loss + 10 ms Jitter | 86.66 ± 0.01 | 86.67 ± 0.01 | **99.83 ± 0.00** | **91.68** vs. 69.91 | **1.87** vs. 7.27 | 756.50 ± 0.60 | 2477.55* |
| 30% Loss + 15 ms Jitter | 80.01 ± 0.01 | 80.00 ± 0.01 | **99.75 ± 0.00** | **91.56** vs. 60.70 | **1.91** vs. 10.60 | 756.37 ± 0.55 | 4103.12* |
| 0% Loss + 15 ms Jitter | 99.87 ± 0.01 | 99.87 ± 0.01 | **100.00 ± 0.00** | **91.95** vs. 91.74 | **1.91** vs. 10.60 | 756.44 ± 0.51 | 42.98* |

*\*All $p < 0.0001$. Physical OVS + `tc-netem` hardware validation confirmed 100% failover trigger rate (10/10 trials, 756.7 ms at 20% loss) for **P** vs. 0/10 for **B1** and **B2**.*

![Fig. 3: Experiment E2 Brownout Comparison](../results/figures/fig_final_e2_brownout.png)

### C. Experiment E3: Verifier Scalability & Jetson Resource Overhead

- **x86-64 Linux:** `0.081 ms` (100 rules) → `0.305 ms` (500 rules) → `0.619 ms` (1,000 rules), 752.11 KB peak heap.
- **NVIDIA Jetson Nano ARM64:** `0.776 ms` (100 rules) → **`2.588 ± 0.026 ms`** (500 rules, **38.6× below 100 ms H3 target**) → `4.908 ± 0.045 ms` (1,000 rules).
- **Jetson Daemon Overhead:** Ryu controller averaged **5.26% CPU** and **55.38 MB max RSS**; 187 `tegrastats` samples recorded **1,006 MB mean / 1,042 MB peak RAM** (out of 3,964 MB).

![Fig. 4: 60s Brownout Trace and Dual-Platform E3 Scalability](../results/figures/fig_final_trace_and_e3.png)

---

## VIII. Comparison with Existing Approaches

- **vs. B1/B2:** +13.16 to +19.75 pp higher PDR, +31% to +51% higher goodput, and 74%–82% lower jitter under 20%–30% brownouts, with zero flapping.
- **vs. B3 / NetConfEval [8] / Dzeparoska *et al.* [9]:** Eliminates 30%–90% unsafe rule installations completely (0.0% unsafe) and boosts valid accuracy by +18 to +56 pp across four live LLMs.
- **vs. Mondal *et al.* [11] & VeriFlow [13]:** Extends verified prompt programming to local open-weight LLMs for OpenFlow v1.3 and embeds real-time invariant verification directly into self-healing rerouting.
- **vs. RL Controllers (Owusu *et al.* [14], Makiyah *et al.* [15]):** Requires zero offline training, generalizes immediately to arbitrary switch graphs, guarantees loop/conflict freedom deterministically, and emits structured RCA diagnostics.

---

## IX. Conclusion and Future Work

VeriHeal-SDN solves both unverified SDN intent compilation (P1) and byte-counter brownout blindness (P2) within a single OpenFlow v1.3 controller. Validated by 26 unit/integration tests, 30-trial simulations, four live Ollama models, and a physical Jetson Nano + Open vSwitch testbed, VeriHeal-SDN achieves 94.0% live `Llama-3.1-8B` accuracy (+38.0 pp), 0.0% unsafe rule installations (100% TPR), 756.5 ms brownout failover (99.83% PDR at 20% loss, $p < 0.0001$), and 2.59 ms verification at 500 rules on Jetson hardware. Future work will integrate GPU-accelerated TensorRT-LLM inference to cut 8B intent latency below 5 s, add VeriFlow-style equivalence-class caching for 10,000+ flow rules, and add Raft-based multi-controller high availability.

---

## References

[1] N. McKeown *et al.*, "OpenFlow: Enabling innovation in campus networks," *ACM SIGCOMM Comput. Commun. Rev.*, vol. 38, no. 2, pp. 69–74, Apr. 2008, doi: 10.1145/1355734.1355746.  
[2] A. Clemm, L. Ciavaglia, L. Z. Granville, and J. Tantsura, "Intent-based networking – Concepts and definitions," IRTF RFC 9315, Oct. 2022, doi: 10.17487/RFC9315.  
[3] P. Huang *et al.*, "Gray failure: The Achilles' heel of cloud-scale systems," in *Proc. 16th Workshop on Hot Topics in Operating Systems (HotOS '17)*, May 2017, doi: 10.1145/3102980.3103005.  
[4] C. Guo *et al.*, "Pingmesh: A large-scale system for data center network latency measurement and analysis," in *Proc. ACM SIGCOMM*, Aug. 2015, pp. 139–152, doi: 10.1145/2785956.2787496.  
[5] P. Berde *et al.*, "ONOS: Towards an open, distributed SDN OS," in *Proc. 3rd Workshop on Hot Topics in Software Defined Networking (HotSDN '14)*, Aug. 2014, pp. 1–6, doi: 10.1145/2620728.2620744.  
[6] E. W. Dijkstra, "A note on two problems in connexion with graphs," *Numerische Mathematik*, vol. 1, no. 1, pp. 269–271, 1959.  
[7] A. Leivadeas and M. Falkner, "A survey on intent-based networking," *IEEE Commun. Surveys Tuts.*, vol. 25, no. 1, pp. 625–655, First Quarter 2023, doi: 10.1109/COMST.2022.3215919.  
[8] C. Wang, M. Scazzariello, A. Farshin, S. Ferlin, D. Kostić, and M. Chiesa, "NetConfEval: Can LLMs facilitate network configuration?," *Proc. ACM Netw.*, vol. 2, no. CoNEXT2, Art. 7, Jun. 2024, doi: 10.1145/3656296.  
[9] K. Dzeparoska, J. Lin, A. Tizghadam, and A. Leon-Garcia, "LLM-based policy generation for intent-based management of applications," *arXiv preprint arXiv:2402.10067*, Feb. 2024.  
[10] S. K. Mani *et al.*, "Enhancing network management using code generated by large language models," in *Proc. 22nd ACM Workshop on Hot Topics in Networks (HotNets '23)*, Nov. 2023, pp. 196–204, doi: 10.1145/3626111.3628183.  
[11] R. Mondal, A. Tang, R. Beckett, T. Millstein, and G. Varghese, "What do LLMs need to synthesize correct router configurations?," in *Proc. 22nd ACM Workshop on Hot Topics in Networks (HotNets '23)*, Nov. 2023, pp. 189–195, doi: 10.1145/3626111.3628194.  
[12] Z. Ji *et al.*, "Survey of hallucination in natural language generation," *ACM Comput. Surv.*, vol. 55, no. 12, Art. 248, Dec. 2023, doi: 10.1145/3571730.  
[13] A. Khurshid, X. Zou, W. Zhou, M. Caesar, and P. B. Godfrey, "VeriFlow: Verifying network-wide invariants in real time," in *Proc. 10th USENIX Symp. Networked Systems Design and Implementation (NSDI '13)*, Apr. 2013, pp. 15–27.  
[14] E. T. Owusu *et al.*, "A transformer-based deep Q learning approach for dynamic load balancing in software-defined networks," *arXiv preprint arXiv:2501.12829*, Jan. 2025.  
[15] E. H. Makiyah, M. N. Rasool, and F. A. Rawdhan, "A reinforcement learning framework for self-healing fault recovery in intent-based SDNs," *Discover Networks*, vol. 2, Art. 14, 2026.  
[16] A. Grattafiori *et al.*, "The Llama 3 herd of models," *arXiv preprint arXiv:2407.21783*, Jul. 2024.  
[17] B. Hui *et al.*, "Qwen2.5-Coder technical report," *arXiv preprint arXiv:2409.12186*, Sep. 2024.  
[18] B. Lantz, B. Heller, and N. McKeown, "A network in a laptop: Rapid prototyping for software-defined networks," in *Proc. 9th ACM SIGCOMM Workshop on Hot Topics in Networks (HotNets-IX)*, Oct. 2010, Art. 19, pp. 1–6, doi: 10.1145/1868447.1868466.
