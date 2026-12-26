**VeriHeal-SDN: An LLM-Driven Intent-Based and Self-Healing SDN Controller with Deterministic Rule Verification**

**Muhammad Hashir Saleem** (CMS ID: 549261, Section: A)   |   **Saadain Zahid** (CMS ID: 540229, Section: A)

*Class: BESE-16A  |  EE-353 Computer Networks  |  Instructor: Ali Hassan  |  Stage 1: Project Proposal*

**Abstract—** SDN centralises network control, but administrators still hand-translate policies into low-level OpenFlow rules, and common controllers react badly to partial link failures (brownouts) because byte-counter metrics *fall* on a lossy link. We propose **VeriHeal-SDN**, a Ryu-based controller that (i) translates natural-language intent into OpenFlow rules with a local LLM and installs a rule only after a deterministic NetworkX verifier proves it free of loops, conflicts and blackholes, and (ii) runs a multi-metric telemetry loop (loss, RTT jitter, drop delta) that detects degrading links, reroutes traffic and writes a root-cause report. We compare it with three named baselines on a Mininet and Raspberry Pi 5/Open vSwitch testbed.

**Index Terms—** SDN, OpenFlow, Ryu, intent-based networking, LLM, self-healing, rule verification.

**1. PROBLEM DESCRIPTION**

SDN centralises control in a controller (e.g., Ryu) that programs switches such as Open vSwitch through OpenFlow \[1\]. Two real-world problems remain. **(P1) Operational complexity:** administrators must hand-translate security and QoS policies into match fields, priorities and actions; one wrong wildcard, an equal-priority conflict or a forwarding loop silently breaks connectivity. Intent-based networking (IBN) lets operators state *what* they want and derives *how* \[2\]. **(P2) Reactive failure vulnerability:** balancers that poll port counters (*tx\_bytes*) read a degrading link as lightly loaded: loss-sensitive flows back off, measured throughput falls, and the controller sends *more* traffic onto the failing link. Such gray failures (degraded but not down) evade simple health checks \[3\] and need loss and latency measurements to detect \[4\].

**2. EXISTING APPROACH**

The baseline is the conventional open-source stack: (a) Ryu's stock OpenFlow 1.3 applications (*simple\_switch\_13*, *ofctl\_rest*) or ONOS/OpenDaylight, where even ONOS intents must be structured objects rather than natural language \[5\]; (b) hop-count or fixed-cost routing with Dijkstra's algorithm \[6\]; (c) load balancing by periodic *OFPPortStatsRequest* polling of *tx\_bytes* against a fixed threshold; and (d) manual rule installation by REST/CLI. **Identified limitations:** no free-form intent, no safety check between a rule's authorship and its installation, and throughput as the only health signal.

**3. LITERATURE REVIEW (2022–2026)**

*IBN and LLMs.* RFC 9315 defines the IBN lifecycle \[2\] and Leivadeas and Falkner survey IBN architectures \[7\]. Wang *et al.* present NetConfEval, a benchmark in which LLMs turn requirements into specifications, API calls, routing code and device configurations, and show that LLM-based configuration is feasible but needs careful system design \[8\]. Dzeparoska *et al.* convert intents into API-mapped policies by few-shot prompting in a closed loop \[9\]; Mani *et al.* study LLM-generated code for network management \[10\].

*Guardrails.* LLMs hallucinate \[12\]. Mondal *et al.* show that GPT-4 makes topology, syntax and semantic errors in router configurations and propose verified prompt programming, where verifiers give localised feedback that the LLM uses to repair its output \[11\]. VeriFlow checks network-wide invariants such as loops and blackholes as rules are inserted \[13\].

*Telemetry-driven control.* Owusu *et al.* combine a Temporal Fusion Transformer with a Deep Q-Network for load balancing on a Mininet/Ryu fat-tree \[14\]. Makiyah *et al.* train a PPO agent for self-healing recovery on Mininet/Faucet, choosing device-level actions such as port or switch resets \[15\].

*Gap.* Prior work treats LLM translation \[8\]–\[11\], verification \[11\], \[13\] and ML-based balancing or recovery \[14\], \[15\] separately. None, to our knowledge, places a deterministic OpenFlow verifier between a local LLM and the switches *and* couples it with loss-aware, path-level healing compared against utilisation-based routing.

**TABLE I.** Literature comparison table

| **Paper (authors)** | **Year** | **Problem** | **Existing algorithm / approach** | **Dataset / environment** | **Key metric** | **Main limitation** |
| - | - | - | - | - | - | - |
| **Wang *et al.* (NetConfEval) \[8\]** | **2024** | **LLM translation of requirements into network configs** | **GPT-4 prototypes (P4 device configuration, synthesizer integration)** | **Benchmark of 4 tasks; P4 devices** | **Task correctness** | **Measures generation only; no OpenFlow verification or runtime failure handling** |
| **Mondal *et al.* \[11\]** | **2023** | **LLM errors in router configuration** | **Verified prompt programming (GPT-4 + verifiers)** | **Cisco→Juniper translation; no-transit policy** | **Automation leverage (10×, 6×)** | **Router configs, not OpenFlow tables; cloud LLM; no telemetry loop** |
| **Dzeparoska *et al.* \[9\]** | **2024** | **Intent to executable policy** | **Few-shot LLM, intent → policy → API** | **VNF service chain** | **Policy correctness** | **No graph-based loop/conflict check before deployment** |
| **Owusu *et al.* \[14\]** | **2025** | **Dynamic SDN load balancing** | **Temporal Fusion Transformer + DQN** | **Mininet, 16-host fat-tree, Ryu** | **Throughput, latency, loss** | **Load-driven; no loss/jitter fault detection; no intent interface** |
| **Makiyah *et al.* \[15\]** | **2026** | **Self-healing fault recovery** | **PPO agent selects recovery action** | **Mininet + Faucet + Prometheus** | **Reward; correct-action rate (\>85%)** | **Device-level actions, not path rerouting; emulation only; no verifier** |
| **Khurshid *et al.* (VeriFlow) \[13\]** | **2013** | **Rule-installation faults** | **Real-time invariant checking on rule insertion** | **Emulated OpenFlow networks** | **Verification latency** | **Assumes rules already written; no intent or healing (foundational, older)** |
| **VeriHeal-SDN (ours)** | **2026** | **P1 + P2** | **Local LLM + NetworkX verifier + health-weighted rerouting** | **Jetson Orin Nano + Pi 5/OVS + Mininet** | **Intent accuracy, convergence time, PDR** | **To be evaluated** |

**4. PROPOSED SOLUTION**

**(i) Verified intent translation.** A quantised open-weight LLM (Llama-3.1-8B \[16\] or Qwen2.5-Coder \[17\]) served by Ollama on an NVIDIA Jetson Orin Nano returns rules as strict JSON. A NetworkX verifier builds the forwarding graph from candidate plus installed rules and checks (1) schema and whitelisted actions, (2) forwarding loops by cycle search, (3) equal-priority conflicts and shadowing, and (4) blackholes or blocked control traffic. Failures return localised errors to the LLM for up to three retries \[11\]; otherwise the rule is rejected.

**(ii) Multi-metric self-healing.** Every T = 250 ms the controller measures per-link loss L = (tx\_a − rx\_b)/tx\_a, RTT jitter J and drop delta D, and computes

*H(l) = w\_L·L + w\_J·J + w\_D·D,    c(l) = 1 + γ·H(l)*	(1)

A link is *degraded* after H \> θ\_high for 3 samples and restored after H \< θ\_low for 10 samples (hysteresis). Dijkstra \[6\] runs on the health-aware cost c(l), so a lossy link is avoided, not preferred; reroutes pass through the verifier and a root-cause report is emitted.

**5. PLANNED EXPERIMENTS**

**Testbed:** Jetson Orin Nano (LLM, Ryu), Raspberry Pi 5 running Open vSwitch, Mininet \[18\] topologies (diamond with primary/backup path, 4-switch mesh); iperf3/Scapy traffic; faults via *tc-netem*. **Compared systems:** B1 Ryu + Dijkstra; B2 Ryu + *tx\_bytes* load balancer; B3 LLM without verifier (ablation); **P** VeriHeal-SDN.

- **E1 Intent translation:** 100 intents in five categories (ACL, QoS, rate limit, path preference, isolation) incl. 20 ambiguous, 20 malformed and 20 loop/conflict-inducing; B3 vs. P, two LLMs.

- **E2 Brownout:** 5/10/20/30% loss and a jitter-only fault injected on the primary link during a 60 s iperf3 flow; B1, B2, P compared.

- **E3 Overhead:** verifier latency vs. 100–1000 rules; CPU/memory and probe cost on the Jetson.

Each configuration is run 30 times; we report mean ± 95% CI and use Welch's *t*-test (α = 0.05).

**6. EVALUATION METRICS**

Intent compilation accuracy (%); unsafe-rule rate (%); verifier interception TPR/FPR; translation latency (s); failover convergence time (ms); packet delivery ratio / packet loss (%); goodput and jitter; controller CPU and memory.

**7. EXPECTED OUTCOMES**

- **H1:** verifier-in-the-loop reaches ≥ 90% accuracy on valid intents, ≥ 20 pp above B3.

- **H2:** 100% of modelled unsafe rules (loops, conflicts, blackholes) intercepted, false rejections ≤ 5%.

- **H3:** verification ≤ 100 ms for 500 rules; intent-to-rule ≤ 10 s on the Jetson.

- **H4:** convergence ≤ 1000 ms at ≥ 10% loss (3 × 250 ms detection + install), whereas B1/B2 never leave the lossy path.

- **H5:** PDR ≥ 98% at 20% loss versus ≈ 80% for B2; at most one reroute per fault.

Deliverables: prototype code with README, intent dataset, fault traces, final report and demo.

**8. REQUIRED SOFTWARE, TOOLS AND RESOURCES**

**Hardware:** NVIDIA Jetson Orin Nano, Raspberry Pi 5, laptop. **Software:** Python 3, Ryu, Mininet, Open vSwitch, Ollama (Llama-3.1-8B / Qwen2.5-Coder), LangChain, NetworkX, Scapy, iperf3, *tc-netem*, Wireshark.

**REFERENCES**

\[1\]	N. McKeown *et al.*, "OpenFlow: Enabling innovation in campus networks," *ACM SIGCOMM CCR*, vol. 38, no. 2, pp. 69–74, 2008.

\[2\]	A. Clemm, L. Ciavaglia, L. Z. Granville, and G. Tarkoma, "Intent-based networking – Concepts and definitions," IETF RFC 9315, 2022.

\[3\]	P. Huang *et al.*, "Gray failure: The Achilles' heel of cloud-scale systems," in *Proc. ACM HotOS*, 2017.

\[4\]	C. Guo *et al.*, "Pingmesh: A large-scale system for data center network latency measurement and analysis," in *Proc. ACM SIGCOMM*, 2015.

\[5\]	P. Berde *et al.*, "ONOS: Towards an open, distributed SDN OS," in *Proc. ACM HotSDN*, 2014.

\[6\]	E. W. Dijkstra, "A note on two problems in connexion with graphs," *Numer. Math.*, vol. 1, no. 1, pp. 269–271, 1959.

\[7\]	A. Leivadeas and M. Falkner, "A survey on intent-based networking," *IEEE Commun. Surveys Tuts.*, vol. 25, no. 1, pp. 625–655, 2023.

\[8\]	C. Wang, M. Scazzariello, A. Farshin, S. Ferlin, D. Kostić, and M. Chiesa, "NetConfEval: Can LLMs facilitate network configuration?," *Proc. ACM Netw.*, vol. 2, no. CoNEXT2, Art. 7, 2024, doi: 10.1145/3656296.

\[9\]	K. Dzeparoska *et al.*, "LLM-based policy generation for intent-based management of applications," arXiv:2402.10067, 2024.

\[10\]	S. K. Mani *et al.*, "Enhancing network management using code generated by large language models," in *Proc. ACM HotNets*, 2023.

\[11\]	R. Mondal, A. Tang, R. Beckett, T. Millstein, and G. Varghese, "What do LLMs need to synthesize correct router configurations?," in *Proc. ACM HotNets*, 2023.

\[12\]	Z. Ji *et al.*, "Survey of hallucination in natural language generation," *ACM Comput. Surv.*, vol. 55, no. 12, Art. 248, 2023.

\[13\]	A. Khurshid, X. Zou, W. Zhou, M. Caesar, and P. B. Godfrey, "VeriFlow: Verifying network-wide invariants in real time," in *Proc. USENIX NSDI*, 2013.

\[14\]	E. T. Owusu *et al.*, "A transformer-based deep Q learning approach for dynamic load balancing in software-defined networks," arXiv:2501.12829, 2025.

\[15\]	E. H. Makiyah, M. N. Rasool, and F. A. Rawdhan, "A reinforcement learning framework for self-healing fault recovery in intent-based SDNs," *Discover Netw.*, vol. 2, no. 1, Art. 14, 2026.

\[16\]	A. Grattafiori *et al.*, "The Llama 3 herd of models," arXiv:2407.21783, 2024.

\[17\]	B. Hui *et al.*, "Qwen2.5-Coder technical report," arXiv:2409.12186, 2024.

\[18\]	B. Lantz, B. Heller, and N. McKeown, "A network in a laptop: Rapid prototyping for software-defined networks," in *Proc. ACM HotNets-IX*, 2010.
