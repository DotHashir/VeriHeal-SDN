# VeriHeal-SDN: Architecture & Viva Study Guide (`EXPLANATION.md`)

This document breaks down the theoretical foundations, architectural design, and implementation details of **VeriHeal-SDN**—an Intent-Based, Self-Healing Software-Defined Networking (SDN) controller—specifically structured to help you answer viva/oral examination questions with precision.

---

## 1. System Architecture Overview

```
+-------------------------------------------------------------------------+
|                    OPERATOR / HIGH-LEVEL INTENT LAYER                   |
|        "Block HTTP from h1 to h4"  |  "Prioritize VoIP h1 to h4"        |
+------------------------------------+------------------------------------+
                                     |  (Natural Language / REST API)
                                     v
+-------------------------------------------------------------------------+
|                      VERIHEAL-SDN CONTROL PLANE (Ryu)                   |
|                                                                         |
|  +---------------------------+       +-------------------------------+  |
|  |   Intent Parser Module    |       |   Self-Healing Engine (MAPE)  |  |
|  |    (intent_parser.py)     |       |       (self_healing.py)       |  |
|  | - Regex/NLP Tokenization  |       | - Live NetworkX DiGraph       |  |
|  | - Service -> L3/L4 Match  |       | - Link/Switch Failure Detect  |  |
|  | - Priority Conflict Res.  |       | - Dijkstra Backup Path Calc   |  |
|  +-------------+-------------+       +---------------+---------------+  |
|                |                                     |                  |
|                +------------------+------------------+                  |
|                                   v                                     |
|                    OpenFlow v1.3 FlowMod Reconciler                     |
|                            (controller.py)                              |
+-----------------------------------+-------------------------------------+
                                    |  OpenFlow v1.3 (Port 6653)
                                    |  (FlowMod, PacketIn, PortStatus, LLDP)
                                    v
+-------------------------------------------------------------------------+
|                        MININET DATA PLANE FABRIC                        |
|                        (topology.py - Open vSwitch)                     |
|                                                                         |
|                     [s2]  (Primary Low-Latency Core)                    |
|                    /    \                                               |
|      [h1] --- [s1]        [s4] --- [h3]                                 |
|      [h2] ---     \      /     --- [h4]                                 |
|                     [s3]  (Redundant Backup Core)                       |
+-------------------------------------------------------------------------+
```

---

## 2. Core Concept 1: The Intent Gap

### What is the Intent Gap?
In networking, **The Intent Gap** is the semantic divide between:
1. **What the network operator wants (Business / Security Policy):** Declarative, human-readable goals expressed in terms of applications, endpoints, and service-level objectives—for example, *"Isolate HTTP traffic between Host 1 and Host 4"* or *"Ensure low-latency VoIP routing between branch offices."*
2. **How the underlying hardware executes it (Device-Level Configuration):** Imperative, switch-specific, bit-level forwarding rules such as OpenFlow `OFPFlowMod` messages (`eth_type=0x0800`, `ip_proto=6`, `tcp_dst=80`, `priority=200`, `OFPInstructionActions`, egress port mappings, and TCAM table priorities).

### Why does the Intent Gap matter in SDN?
Manually translating high-level policies into hundreds of switch-level OpenFlow rules is error-prone and brittle:
- **Topology Coupling:** A traditional rule hardcodes output ports (e.g., `OUTPUT:3`). If a link fails, the rule silently blackholes traffic unless a controller dynamically recomputes the port mapping.
- **Priority Conflicts:** A general forwarding rule (`Allow all IPv4 between h1 and h4`) can accidentally shadow a security policy (`Block HTTP from h1 to h4`) if priorities are not systematically assigned.

### How VeriHeal-SDN Bridges the Intent Gap (`intent_parser.py`)
`IntentParser` acts as a **Northbound Policy Compiler**:
1. **Entity & Service Extraction:** Uses structured pattern matching to extract endpoints (`h1 -> 10.0.0.1`), protocols (`HTTP -> ip_proto=6, tcp_dst=80`; `VoIP -> ip_proto=17, udp_dst=5060`; `ICMP -> ip_proto=1`), and optional topological constraints (`via s3 -> waypoint_dpid=3`).
2. **Deterministic Priority Stratification:** Automatically assigns non-overlapping OpenFlow priorities so security intents always preempt forwarding intents:
   - `BLOCK / DENY`: **Priority 200** (highest precedence; empty instruction action list drops matching packets at the ingress switch).
   - `PRIORITIZE (QoS)`: **Priority 150** (attaches `OFPActionSetQueue(1)` before `OFPActionOutput`).
   - `WAYPOINT`: **Priority 120** (steers traffic through an inspection/middlebox switch).
   - `ALLOW / ROUTE`: **Priority 110** (standard L3 shortest-path forwarding).
   - `Table-Miss Default`: **Priority 0** (punts unknown flows to the controller via `OFPP_CONTROLLER`).

---

## 3. Core Concept 2: The Closed-Loop Control Loop (MAPE-K)

VeriHeal-SDN implements an autonomic **MAPE-K (Monitor, Analyze, Plan, Execute over a shared Knowledge base)** control loop across `controller.py` and `self_healing.py`:

| MAPE-K Phase | VeriHeal-SDN Implementation | OpenFlow / Python Mechanism |
| :--- | :--- | :--- |
| **Knowledge (K)** | Real-time directed weighted topology graph (`nx.DiGraph`), host attachment table (`hosts[ip] = (dpid, port, mac)`), and active intent/flow registry (`active_flows`). | `SelfHealingEngine.graph` & `IntentParser.active_intents` |
| **Monitor (M)** | Continuously observes switch handshakes, LLDP link discovery packets, switch port state transitions, and background health checks. | `@set_ev_cls(EventOFPPortStatus)`, `EventLinkAdd/Delete`, and `hub.spawn(_self_healing_loop)` |
| **Analyze (A)** | When link `(u, v)` fails, removes the directed edges from the NetworkX graph and checks every registered `ActiveFlowPath` via `_is_path_valid()` to determine which active flows traverse the broken link. | `SelfHealingEngine.handle_link_failure()` & `reconcile_affected_flows()` |
| **Plan (P)** | Runs Dijkstra's algorithm (`nx.shortest_path(..., weight="weight")`) over the surviving subgraph to compute a loop-free backup path from `src_dpid` to `dst_dpid` (respecting or gracefully relaxing waypoints). | `SelfHealingEngine.compute_path()` & `get_Path_ports()` |
| **Execute (E)** | Purges stale OpenFlow entries on the broken path (`OFPFC_DELETE`) and pushes new `OFPFlowMod` rules (`OFPIT_APPLY_ACTIONS -> OFPActionOutput(port)`) along the newly computed backup switches. | `VeriHealController._on_flow_rerouted()` & `_program_path_flows()` |

### Reactive vs. Proactive Flow Installation
- **Reactive (First Packet / Packet-In):** When `h1` first pings `h4`, switch `s1` hits its priority-0 table-miss entry and sends an `OFPPacketIn` to Ryu. Ryu learns the host locations, computes the shortest path `[s1, s2, s4]`, installs flow rules along the path, and sends an `OFPPacketOut` so the initial packet is delivered.
- **Proactive (Intent & Self-Healing):** When an operator submits an intent or when a link fails, VeriHeal-SDN **proactively** pushes `OFPFlowMod` updates to all switches along the new path `[s1, s3, s4]` *before* waiting for new `PacketIn` timeouts—dramatically reducing failover convergence time.

---

## 4. Core Concept 3: Remediation Actions

When the control loop detects a fault or policy violation, VeriHeal-SDN executes four classes of **Remediation Actions**:

1. **Automated Topological Rerouting (Fast Failover):**
   - **Scenario:** Primary core link `s1 <-> s2` goes down (either via physical port-down `OFPPS_LINK_DOWN` or simulated failure).
   - **Remediation:** The controller deletes `(1, 2)` and `(2, 1)` from `nx.DiGraph`, identifies affected flows (`[1, 2, 4]`), computes the next-best path (`[1, 3, 2, 4]` or `[1, 3, 4]`), deletes stale flow entries on `s1`/`s2`, and programs the new output ports on `s1` (`port 4 -> s3`), `s3`, and `s4`.
2. **Waypoint Relaxation (Graceful Degradation):**
   - **Scenario:** An intent requires traffic to traverse middlebox switch `s2` (`via s2`), but `s2` completely fails or becomes isolated.
   - **Remediation:** In `reconcile_affected_flows()`, if `compute_path(..., waypoint_dpid=2)` returns `None`, the engine automatically falls back to `compute_path(..., waypoint_dpid=None)` and marks `relaxed_waypoint=True` in the audit log so connectivity is preserved when possible.
3. **Ingress Security Quarantine (`BLOCK` Intent):**
   - **Scenario:** Operator issues `"Block HTTP traffic from h1 to h4"`.
   - **Remediation:** Controller compiles an OpenFlow v1.3 rule with `priority=200`, `match(eth_type=0x0800, ipv4_src='10.0.0.1', ipv4_dst='10.0.0.4', ip_proto=6, tcp_dst=80)`, and an **empty action list (`actions=[]`)**, dropping unauthorized packets at line rate in OVS kernel space without burdening the controller CPU.
4. **QoS Queue Promotion (`PRIORITIZE` Intent):**
   - **Scenario:** Operator issues `"Prioritize VoIP traffic from h1 to h4"`.
   - **Remediation:** Controller installs a `priority=150` rule matching UDP port `5060` with `[OFPActionSetQueue(1), OFPActionOutput(out_port)]`, steering latency-sensitive packets into a high-priority egress queue.

---

## 5. High-Yield Viva Questions & Model Answers

### Q1: Why did you use OpenFlow v1.3 instead of OpenFlow v1.0?
> **Answer:** OpenFlow v1.3 introduces multiple flow tables (pipeline processing), explicit **Instruction sets** (`OFPInstructionActions`), extensible `OXM` (OpenFlow Extensible Match) TLV structures, group tables (such as `OFPGT_FF` Fast-Failover groups), and per-flow meters. In OpenFlow v1.3, the table-miss behavior is no longer implicit as in v1.0—the controller must explicitly install a priority-0 table-miss flow entry on `EventOFPSwitchFeatures` to punt unknown packets (`OFPP_CONTROLLER`) with `OFPCML_NO_BUFFER`.

### Q2: How does the Ryu controller discover the network topology and detect link failures?
> **Answer:** Topology discovery uses two complementary mechanisms:
> 1. **LLDP (Link Layer Discovery Protocol):** When `ryu-manager` runs with `--observe-links`, Ryu periodically instructs switches to emit LLDP frames out of all ports. When neighbor switch `s2` receives an LLDP frame from `s1`, its table-miss or LLDP rule forwards it to the controller as an `OFPPacketIn`, allowing Ryu to infer the directed link `(s1, port_a) -> (s2, port_b)` and fire `EventLinkAdd` / `EventLinkDelete`.
> 2. **Port-Status Asynchronous Notifications (`EventOFPPortStatus`):** When a physical interface or Mininet virtual Ethernet pair (`veth`) goes down, Open vSwitch immediately sends an `OFPPortStatus` message with flag `OFPPS_LINK_DOWN`. Handling `EventOFPPortStatus` detects link failures in milliseconds, whereas waiting for LLDP timeout alone can take several seconds.

### Q3: Why do we delete old flows (`OFPFC_DELETE`) during self-healing instead of just installing new ones?
> **Answer:** Two reasons:
> 1. **Preventing Blackholes & Forwarding Loops:** If an upstream switch (`s1`) still has a flow rule pointing out of a dead port or toward a switch whose downstream path was torn down, packets will be dropped or looped until `idle_timeout` expires.
> 2. **TCAM Memory Hygiene:** Hardware switches have limited Ternary Content-Addressable Memory (TCAM). Leaving orphaned rules on switches that are no longer on the active path (`s2`) wastes flow table capacity and skews flow statistics counters.

### Q4: How does Dijkstra's algorithm in NetworkX choose between the upper path (`s2`) and lower path (`s3`)?
> **Answer:** In `topology.py`, links via `s2` are configured with `weight=1` (100 Mbps, 2ms delay), whereas backup links via `s3` are configured with `weight=2` (50 Mbps, 5ms delay). `nx.shortest_path(graph, source=1, target=4, weight="weight")` minimizes the sum of edge weights:
> - Initial state: Path `1 -> 2 -> 4` has total cost `1 + 1 = 2`, while `1 -> 3 -> 4` has cost `2 + 2 = 4`. Thus `1 -> 2 -> 4` is chosen.
> - After link `(1, 2)` fails: Edge `(1, 2)` is removed from the graph, so Dijkstra automatically selects the lowest-cost surviving path through `s3`.
