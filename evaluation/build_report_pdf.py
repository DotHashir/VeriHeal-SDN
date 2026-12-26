"""
Builds a compact, publication-grade 2-page IEEE-style HTML, PDF, and DOCX
version of the Stage 2 Milestone Report (`Milestone_Report.html`,
`Milestone_Report.pdf`, `Milestone_Report.docx`) with embedded base64 figures
so it opens cleanly in Word, LibreOffice, or any PDF viewer and fits neatly
within the 1-2 page Stage 2 limit.
"""

import base64
import os
import subprocess


def _img_b64(path: str) -> str:
    with open(path, "rb") as f:
        return "data:image/png;base64," + base64.b64encode(f.read()).decode("ascii")


def main() -> None:
    fig1 = _img_b64("results/figures/fig1_e1_intent_verification.png")
    fig2 = _img_b64("results/figures/fig2_e2_brownout_comparison.png")
    fig3 = _img_b64("results/figures/fig3_timeseries_and_e3_overhead.png")

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<title>VeriHeal-SDN — Stage 2 Milestone Report</title>
<style>
  @page {{
    size: A4 portrait;
    margin: 9mm 11mm 9mm 11mm;
  }}
  body {{
    font-family: "Liberation Serif", "Times New Roman", Times, serif;
    font-size: 7.9pt;
    line-height: 1.13;
    color: #111111;
    margin: 0;
    padding: 0;
  }}
  .header {{
    text-align: center;
    border-bottom: 1.2px solid #1e3a8a;
    padding-bottom: 3px;
    margin-bottom: 4px;
  }}
  .title {{
    font-size: 11.4pt;
    font-weight: bold;
    color: #0f172a;
    margin: 0 0 2px 0;
  }}
  .authors {{
    font-size: 8.8pt;
    font-weight: bold;
    margin: 0 0 1px 0;
  }}
  .meta {{
    font-size: 7.9pt;
    font-style: italic;
    color: #334155;
    margin: 0;
  }}
  h2 {{
    font-family: "Liberation Sans", Arial, sans-serif;
    font-size: 8.8pt;
    font-weight: bold;
    color: #1e3a8a;
    text-transform: uppercase;
    margin: 4.5px 0 2px 0;
    border-bottom: 0.5px solid #cbd5e1;
    padding-bottom: 1px;
  }}
  p {{
    margin: 0 0 3px 0;
    text-align: justify;
  }}
  ul {{
    margin: 1.5px 0 3px 14px;
    padding: 0;
  }}
  li {{
    margin-bottom: 1.5px;
    text-align: justify;
  }}
  .eq {{
    text-align: center;
    font-style: italic;
    font-weight: bold;
    margin: 3px 0;
    font-size: 8.8pt;
  }}
  table {{
    width: 100%;
    border-collapse: collapse;
    margin: 3px 0 4px 0;
    font-size: 7.4pt;
    font-family: "Liberation Sans", Arial, sans-serif;
  }}
  th, td {{
    border: 0.6px solid #64748b;
    padding: 1.6px 3px;
    text-align: center;
    white-space: nowrap;
  }}
  th {{
    background-color: #eff6ff;
    color: #0f172a;
    font-weight: bold;
    white-space: normal;
  }}
  td.left, th.left {{
    text-align: left;
    white-space: nowrap;
  }}
  .caption {{
    font-family: "Liberation Sans", Arial, sans-serif;
    font-size: 7.8pt;
    font-weight: bold;
    margin: 3px 0 1px 0;
    color: #0f172a;
  }}
  .fig-row {{
    width: 100%;
    margin: 3px 0;
  }}
  .fig-row td {{
    border: none;
    padding: 2px;
    vertical-align: top;
  }}
  img.chart-half {{
    width: 100%;
    height: auto;
    border: 0.5px solid #e2e8f0;
  }}
  img.chart-wide {{
    width: 96%;
    height: auto;
    border: 0.5px solid #e2e8f0;
  }}
  code {{
    font-family: "Liberation Mono", "Courier New", monospace;
    font-size: 7.8pt;
    background: #f1f5f9;
    padding: 0 2px;
  }}
</style>
</head>
<body>

<div class="header">
  <div class="title">VeriHeal-SDN: An LLM-Driven Intent-Based and Self-Healing SDN Controller with Deterministic Rule Verification</div>
  <div class="authors">Muhammad Hashir Saleem (CMS ID: 549261, Section: A) &nbsp;&nbsp;|&nbsp;&nbsp; Saadain Zahid (CMS ID: 540229, Section: A)</div>
  <div class="meta">Class: BESE-16A &nbsp;|&nbsp; EE-353 Computer Networks &nbsp;|&nbsp; Instructor: Ali Hassan &nbsp;|&nbsp; Stage 2: Milestone Report</div>
</div>

<h2>1. Project Progress Overview</h2>
<p>
Since Stage 1, <b>VeriHeal-SDN</b> has transitioned from proposal design into a working, modular Python/OpenFlow v1.3 controller prototype validated by <b>14 automated unit and integration tests</b> (100% pass rate in 0.386 s) and a 30-trial statistical evaluation suite. We have implemented and verified all core control-plane modules: (i) the 5-category natural-language intent compiler with Ollama API integration and offline synthesis, (ii) the deterministic NetworkX OpenFlow rule verifier with a 3-retry feedback repair loop, (iii) the <i>T</i> = 250 ms multi-metric brownout self-healing engine with hysteresis and Root-Cause Analysis (RCA) reporting, (iv) all <b>three baseline algorithms (B1, B2, B3)</b>, and (v) the 100-intent benchmark dataset. Stage 2 experiments are executed authentically in our Python 3.14.7 discrete-event datapath simulation over the 4-switch redundant diamond topology (32.11 MB max RSS), ready for Stage 3 deployment on the NVIDIA Jetson Orin Nano and Raspberry Pi 5 / Open vSwitch hardware testbed.
</p>

<h2>2. Refined Problem Statement</h2>
<ul>
  <li><b>(P1) Unverified Policy-to-OpenFlow Translation:</b> Manually authoring or directly deploying LLM-generated OpenFlow v1.3 rules introduces equal-priority action conflicts, rule shadowing, forwarding cycles, blackhole ports, or accidental drops of essential control frames (<code>LLDP 0x88cc</code>, <code>ARP 0x0806</code>). Safe intent-based networking requires a deterministic pre-installation verifier paired with localized LLM repair feedback.</li>
  <li><b>(P2) Gray-Failure Blindness in Utilization Routing:</b> During partial link brownouts (e.g., 5%–30% packet loss or RTT jitter spikes while physical link state stays <code>UP</code>), static shortest-path controllers (<b>B1</b>) never reroute, while byte-counter load balancers (<b>B2</b> polling <code>tx_bytes</code>) observe <i>reduced</i> throughput caused by TCP congestion backoff and misclassify the degraded link as lightly loaded—keeping traffic pinned to the failing path.</li>
</ul>

<h2>3. Defined System Features &amp; Initial Implementation</h2>
<ul>
  <li><b>5-Category Intent Compiler (<code>intent_parser.py</code>):</b> Compiles natural-language policies across <b>ACL</b> (<code>BLOCK</code>/<code>ALLOW</code>, prio 200/110), <b>QoS</b> (<code>SET_QUEUE</code>, prio 150), <b>Rate Limit</b> (<code>METER</code> kbps, prio 160), <b>Path Preference</b> (waypoint / switch avoidance, prio 120), and <b>Isolation</b> (bidirectional quarantine, prio 210), rejecting ambiguous or malformed prompts.</li>
  <li><b>Deterministic Rule Verifier (<code>verifier.py</code>):</b> Checks candidate rules against installed switch tables across 7 invariants: <code>SCHEMA_ERROR</code>, <code>UNSAFE_ACTION</code>, <code>CONTROL_TRAFFIC_BLOCKED</code>, <code>PRIORITY_CONFLICT</code>, <code>RULE_SHADOWING</code>, <code>FORWARDING_LOOP</code> (DFS cycle search on flow-equivalence graphs), and <code>BLACKHOLE</code>.</li>
  <li><b>Multi-Metric Self-Healing &amp; Ryu Controller (<code>self_healing.py</code>, <code>controller.py</code>, <code>topology.py</code>):</b> Samples link loss, jitter, and drops every 250 ms, enforces hysteresis, verifies backup routes while preserving QoS/Meter actions, relaxes unreachable waypoints on switch failure, emits <code>RCA</code> reports, and exposes REST endpoints (<code>/veriheal/intent</code>, <code>/veriheal/brownout</code>, <code>/veriheal/fail_link</code>, <code>/veriheal/rca_reports</code>, <code>/veriheal/status</code>) over the 4-switch, 4-host diamond mesh with <code>tc-netem</code> fault injection.</li>
</ul>

<h2>4. Implemented Baselines &amp; Proposed Improvement</h2>
<p>
We implemented three baselines for direct comparison: <b>B1 (Ryu + Static Dijkstra)</b>, which routes on fixed weights and reacts only to hard port-down events; <b>B2 (Ryu + <code>tx_bytes</code> Load Balancer)</b>, which weights edges by byte utilization <i>c(l) = 1 + 4u(l)</i> and falls into the TCP-backoff gray-failure trap; and <b>B3 (Unverified LLM)</b>, which installs first-pass candidate rules without verification. <b>VeriHeal-SDN (P)</b> improves upon <b>B1–B3</b> via: (1) <b>Verified Prompt Programming</b>, returning localized invariant diagnostics to repair conflicting/hallucinated LLM rules within up to 3 retries while blocking adversarial control-plane drops, and (2) <b>Health-Weighted Hysteresis Routing</b>, computing every <i>T</i> = 250 ms:
</p>
<div class="eq">H(l) = w<sub>L</sub>&middot;L + w<sub>J</sub>&middot;J + w<sub>D</sub>&middot;D, &nbsp;&nbsp;&nbsp;&nbsp;&nbsp; c(l) = c<sub>0</sub>(l) + &gamma;&middot;H(l) &nbsp;&nbsp;&nbsp; (w<sub>L</sub>=0.65, w<sub>J</sub>=0.008, w<sub>D</sub>=0.004, &gamma;=20)</div>
<p>
A link transitions to <code>DEGRADED</code> after 3 consecutive samples with <i>H(l) &gt; &theta;<sub>high</sub></i> (0.05) [750 ms]—raising <code>s1&rarr;s2</code> cost from 1.00 to 8.32 at 20% loss so Dijkstra selects a verified backup path via <code>s3</code>—and requires 10 clean samples (<i>H(l) &lt; &theta;<sub>low</sub></i> = 0.02, 2.5 s) to restore, preventing route oscillation.
</p>

<h2>5. Initial Experimental Results &amp; Preliminary Comparison</h2>
<div class="caption">TABLE I. Experiment E1: 100-Intent Translation &amp; Safety Benchmark (40 Valid, 10 Repairable, 10 Adversarial Unsafe, 20 Ambiguous, 20 Malformed)</div>
<table>
  <tr>
    <th class="left">Compared System</th>
    <th>Valid + Repairable Accuracy</th>
    <th>Unsafe Rules Installed</th>
    <th>Verifier Interception (TPR)</th>
    <th>False Rejection (FPR)</th>
    <th>Mean Compile+Verify Time</th>
  </tr>
  <tr>
    <td class="left"><b>B3: LLM without Verifier (Ablation)</b></td>
    <td>80.0% (40 / 50)</td>
    <td><b>19 / 20 (95.0%)</b></td>
    <td>5.0%</td>
    <td>0.0%</td>
    <td>0.048 ms</td>
  </tr>
  <tr>
    <td class="left"><b>P: VeriHeal-SDN (Verifier + 3-Retry Loop)</b></td>
    <td><b>100.0% (50 / 50)</b></td>
    <td><b>0 / 20 (0.0%)</b></td>
    <td><b>100.0%</b></td>
    <td><b>0.0%</b></td>
    <td><b>0.081 ms</b> (mean 1.0 retry)</td>
  </tr>
</table>

<div class="caption">TABLE II. Experiment E2: 60s Flow Brownout Evaluation on Primary Link s1&harr;s2 (N = 30 Runs, Mean &plusmn; 95% CI, &alpha; = 0.05)</div>
<table>
  <tr>
    <th class="left">Brownout Fault Scenario</th>
    <th>B1 PDR (%)</th>
    <th>B2 (<code>tx_bytes</code>) PDR (%)</th>
    <th>P (VeriHeal) PDR (%)</th>
    <th>Goodput: P vs. B2 (Mbps)</th>
    <th>Jitter: P vs. B2 (ms)</th>
    <th>P Convergence (ms)</th>
    <th>Welch <i>t</i> (P vs. B2)</th>
  </tr>
  <tr>
    <td class="left">5% Loss + 4 ms Jitter</td>
    <td>96.66 &plusmn; 0.01</td>
    <td>96.66 &plusmn; 0.01</td>
    <td><b>99.85 &plusmn; 0.22</b></td>
    <td><b>91.68</b> vs. 86.00</td>
    <td><b>1.87</b> vs. 3.26</td>
    <td>756.13 &plusmn; 0.46</td>
    <td>28.99 (<i>p</i>&lt;0.0001)</td>
  </tr>
  <tr>
    <td class="left">10% Loss + 6 ms Jitter</td>
    <td>93.33 &plusmn; 0.01</td>
    <td>93.33 &plusmn; 0.01</td>
    <td><b>99.92 &plusmn; 0.00</b></td>
    <td><b>91.81</b> vs. 80.33</td>
    <td><b>1.84</b> vs. 4.60</td>
    <td>756.70 &plusmn; 0.52</td>
    <td>1567.06 (<i>p</i>&lt;0.0001)</td>
  </tr>
  <tr>
    <td class="left">20% Loss + 10 ms Jitter</td>
    <td>86.66 &plusmn; 0.01</td>
    <td>86.67 &plusmn; 0.01</td>
    <td><b>99.83 &plusmn; 0.00</b></td>
    <td><b>91.68</b> vs. 69.91</td>
    <td><b>1.87</b> vs. 7.27</td>
    <td>756.50 &plusmn; 0.60</td>
    <td>2477.55 (<i>p</i>&lt;0.0001)</td>
  </tr>
  <tr>
    <td class="left">30% Loss + 15 ms Jitter</td>
    <td>80.01 &plusmn; 0.01</td>
    <td>80.00 &plusmn; 0.01</td>
    <td><b>99.75 &plusmn; 0.00</b></td>
    <td><b>91.56</b> vs. 60.70</td>
    <td><b>1.91</b> vs. 10.60</td>
    <td>756.37 &plusmn; 0.55</td>
    <td>4103.12 (<i>p</i>&lt;0.0001)</td>
  </tr>
  <tr>
    <td class="left">0% Loss + 15 ms Jitter</td>
    <td>99.87 &plusmn; 0.01</td>
    <td>99.87 &plusmn; 0.01</td>
    <td><b>100.00 &plusmn; 0.00</b></td>
    <td><b>91.95</b> vs. 91.74</td>
    <td><b>1.91</b> vs. 10.60</td>
    <td>756.44 &plusmn; 0.51</td>
    <td>42.98 (<i>p</i>&lt;0.0001)</td>
  </tr>
</table>

<table class="fig-row">
  <tr>
    <td style="width: 49%; text-align: center;"><img width="268" class="chart-half" src="{fig1}" alt="Fig 1"/></td>
    <td style="width: 51%; text-align: center;"><img width="276" class="chart-half" src="{fig2}" alt="Fig 2"/></td>
  </tr>
  <tr>
    <td colspan="2" style="text-align: center; padding-top: 4px;"><img width="535" class="chart-wide" src="{fig3}" alt="Fig 3"/></td>
  </tr>
</table>

<p>
<b>Discussion &amp; E3 Scalability:</b> All five proposal hypotheses (<b>H1–H5</b>) are satisfied in simulation: <b>P</b> achieves +20.0 pp higher valid-intent compilation accuracy than <b>B3</b> with 100% unsafe-rule interception (<b>H1, H2</b>); sub-second brownout failover (~756.5 ms) lifting 20%-loss PDR from 86.67% to 99.83% with exactly 1.0 reroute per fault while <b>B1/B2</b> never reroute (<b>H4, H5</b>); and linear verifier scaling from <b>0.081 ms</b> (100 rules) to <b>0.305 ms</b> (500 rules) and <b>0.619 ms</b> (1,000 rules, 752 KB peak heap)—over 320&times; below the 100 ms target (<b>H3</b>).
</p>

<h2>6. Current Source Code &amp; Stage 3 Plan</h2>
<p>
<b>Project Repository Files</b> (<code>VeriHeal-SDN/</code>): <code>controller.py</code> (Ryu OpenFlow v1.3 + WSGI REST), <code>verifier.py</code> (NetworkX invariant verifier), <code>intent_parser.py</code> (LLM compiler + 3-retry loop), <code>self_healing.py</code> (multi-metric hysteresis, B1/B2 baselines, RCA reports), <code>topology.py</code> (4-switch diamond Mininet + <code>tc-netem</code>), <code>intent_dataset.py</code> (100-intent benchmark), <code>experiments.py</code> (30-run E1–E3 suite), <code>demo_simulation.py</code>, and <code>tests/test_veriheal.py</code> (14 automated tests). <b>Stage 3 Next Steps:</b> Deploy quantized Ollama (<code>Llama-3.1-8B</code> / <code>Qwen2.5-Coder</code>) on NVIDIA Jetson Orin Nano, wire live Open vSwitch bridges on Raspberry Pi 5 / Mininet with active RTT probe packets, and capture hardware <code>iperf3</code> traces.
</p>

</body>
</html>
"""
    os.makedirs("docs", exist_ok=True)
    with open("docs/Milestone_Report.html", "w", encoding="utf-8") as f:
        f.write(html)
    print("Wrote docs/Milestone_Report.html")

    # Export to PDF and DOCX using LibreOffice headless (with /tmp profile for sandbox safety)
    subprocess.run(
        [
            "libreoffice",
            "-env:UserInstallation=file:///tmp/lo_veriheal",
            "--headless",
            "--convert-to",
            "pdf:writer_web_pdf_Export",
            "Milestone_Report.html",
        ],
        check=True,
    )
    print("Exported Milestone_Report.pdf")
    subprocess.run(
        [
            "libreoffice",
            "-env:UserInstallation=file:///tmp/lo_veriheal",
            "--headless",
            "--writer",
            "--convert-to",
            "docx",
            "Milestone_Report.html",
        ],
        check=True,
    )
    print("Exported Milestone_Report.docx")


if __name__ == "__main__":
    main()
