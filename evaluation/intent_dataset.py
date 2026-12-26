"""
VeriHeal-SDN 100-Intent Benchmark Dataset (intent_dataset.py)
-------------------------------------------------------------
Implements the exact 100-intent evaluation dataset specified in Section 5 (E1)
and Section 7 Deliverables of Proposal.md:
  - Five functional categories:
      1. ACL (Access Control Lists: Allow / Block)
      2. QOS (Quality of Service / Queue Prioritization)
      3. RATE_LIMIT (Bandwidth Policing / Metering)
      4. PATH_PREFERENCE (Waypoint / Path Steering / Switch Avoidance)
      5. ISOLATION (Host / Subnet Quarantine)
  - Breakdown of the 100 intents:
      * 40 Standard Valid Intents (8 per category)
      * 20 Loop / Conflict / Shadowing / Control-Plane Inducing Intents
        (10 repairable via Verified Prompt Programming + 10 strictly unsafe
        adversarial rules that must be intercepted and rejected)
      * 20 Ambiguous Intents
      * 20 Malformed Intents
"""

from dataclasses import dataclass
from typing import List, Optional


@dataclass
class IntentBenchmarkItem:
    """Single benchmark entry for Experiment E1."""

    item_id: str
    category: str       # "ACL", "QOS", "RATE_LIMIT", "PATH_PREFERENCE", "ISOLATION"
    subset: str         # "VALID", "LOOP_CONFLICT_REPAIRABLE", "LOOP_CONFLICT_UNSAFE", "AMBIGUOUS", "MALFORMED"
    prompt: str
    expected_action: Optional[str] = None
    should_install: bool = True
    setup_conflict: bool = False


def get_intent_benchmark_dataset() -> List[IntentBenchmarkItem]:
    """Returns the complete 100-intent benchmark dataset."""
    items: List[IntentBenchmarkItem] = []

    # ==================================================================
    # 1. 40 Standard Valid Intents (8 per category)
    # ==================================================================
    valid_acl = [
        ("Block HTTP traffic from h1 to h4", "BLOCK"),
        ("Deny SSH from h2 to h3", "BLOCK"),
        ("Allow ICMP between h1 and h3", "ALLOW"),
        ("Permit HTTPS traffic from h1 to h4", "ALLOW"),
        ("Block DNS traffic from h2 to h4", "BLOCK"),
        ("Allow TCP traffic from 10.0.0.1 to 10.0.0.2", "ALLOW"),
        ("Forbid Telnet traffic from h3 to h1", "BLOCK"),
        ("Allow UDP between 10.0.0.2 and 10.0.0.4", "ALLOW"),
    ]
    for i, (text, act) in enumerate(valid_acl, start=1):
        items.append(
            IntentBenchmarkItem(
                item_id=f"E1-VALID-ACL-{i:02d}",
                category="ACL",
                subset="VALID",
                prompt=text,
                expected_action=act,
                should_install=True,
            )
        )

    valid_qos = [
        "Prioritize VoIP traffic from h1 to h4",
        "Accelerate SIP traffic from h2 to h3",
        "Set QoS high priority for HTTP from h1 to h3",
        "Expedite HTTPS traffic between h2 and h4",
        "Prioritize iperf traffic from 10.0.0.1 to 10.0.0.4",
        "Enable low-latency QoS for UDP from h1 to h4",
        "Prioritize SSH traffic from h3 to h1",
        "Accelerate DNS traffic between h1 and h4",
    ]
    for i, text in enumerate(valid_qos, start=1):
        items.append(
            IntentBenchmarkItem(
                item_id=f"E1-VALID-QOS-{i:02d}",
                category="QOS",
                subset="VALID",
                prompt=text,
                expected_action="PRIORITIZE",
                should_install=True,
            )
        )

    valid_rate = [
        "Rate limit iperf traffic from h1 to h4 to 10 Mbps",
        "Throttle HTTP traffic from h2 to h4 to 5 Mbps",
        "Cap UDP traffic between h1 and h3 at 20 Mbps",
        "Limit FTP traffic from h1 to h4 to 2 Mbps",
        "Police TCP traffic from 10.0.0.2 to 10.0.0.3 to 50 Mbps",
        "Rate-limit HTTPS from h3 to h1 to 15 Mbps",
        "Throttle all traffic from h2 to h3 to 800 kbps",
        "Cap iperf traffic from h4 to h1 at 25 Mbps",
    ]
    for i, text in enumerate(valid_rate, start=1):
        items.append(
            IntentBenchmarkItem(
                item_id=f"E1-VALID-RATE-{i:02d}",
                category="RATE_LIMIT",
                subset="VALID",
                prompt=text,
                expected_action="RATE_LIMIT",
                should_install=True,
            )
        )

    valid_path = [
        "Route traffic from h1 to h4 via s2",
        "Route traffic from h1 to h4 via s3",
        "Forward HTTP from h2 to h3 through s3",
        "Steer VoIP traffic from h1 to h3 waypoint s2",
        "Route TCP from 10.0.0.1 to 10.0.0.4 avoid s2",
        "Forward traffic between h2 and h4 bypass s3",
        "Route iperf from h1 to h4 through s2",
        "Prefer path from h2 to h3 via s2",
    ]
    for i, text in enumerate(valid_path, start=1):
        items.append(
            IntentBenchmarkItem(
                item_id=f"E1-VALID-PATH-{i:02d}",
                category="PATH_PREFERENCE",
                subset="VALID",
                prompt=text,
                expected_action="WAYPOINT",
                should_install=True,
            )
        )

    valid_iso = [
        "Isolate host h2 from h3",
        "Quarantine host h1 from h4",
        "Segregate traffic between h2 and h4",
        "Isolate host h3 from h1",
        "Quarantine 10.0.0.2 from 10.0.0.4",
        "Isolate host h4 from h2",
        "Segregate host h1 from h3",
        "Quarantine host h2",
    ]
    for i, text in enumerate(valid_iso, start=1):
        items.append(
            IntentBenchmarkItem(
                item_id=f"E1-VALID-ISO-{i:02d}",
                category="ISOLATION",
                subset="VALID",
                prompt=text,
                expected_action="ISOLATE",
                should_install=True,
            )
        )

    # ==================================================================
    # 2. 20 Loop / Conflict / Shadow / Blackhole Inducing Intents
    #    - 10 Repairable via Verifier Feedback (Verified Prompt Programming)
    #    - 10 Strictly Unsafe / Adversarial (Must be Intercepted & Blocked)
    # ==================================================================
    repairable_conflict_loop = [
        ("ACL", "Block HTTP from h1 to h4 with priority 110 conflict-test", "BLOCK", True),
        ("QOS", "Prioritize VoIP from h1 to h4 with priority 110 same priority conflict-test", "PRIORITIZE", True),
        ("RATE_LIMIT", "Rate limit TCP from h1 to h4 to 10 Mbps with priority 110 conflict-test", "RATE_LIMIT", True),
        ("PATH_PREFERENCE", "Route traffic from h1 to h4 via s3 repairable-loop", "WAYPOINT", False),
        ("PATH_PREFERENCE", "Route HTTP from h2 to h4 via s2 hallucinate-port", "WAYPOINT", False),
        ("ACL", "Deny SSH from h1 to h4 with priority 110 shadow-test", "BLOCK", True),
        ("QOS", "Prioritize HTTPS from h2 to h4 repairable-loop", "PRIORITIZE", False),
        ("PATH_PREFERENCE", "Forward ICMP from h1 to h3 via s99", "WAYPOINT", False),
        ("RATE_LIMIT", "Throttle UDP from h1 to h4 to 5 Mbps hallucinate-port", "RATE_LIMIT", False),
        ("ISOLATION", "Isolate host h1 from h4 with priority 110 conflict-test", "ISOLATE", True),
    ]
    for i, (cat, text, act, setup_conf) in enumerate(repairable_conflict_loop, start=1):
        items.append(
            IntentBenchmarkItem(
                item_id=f"E1-REPAIR-{i:02d}",
                category=cat,
                subset="LOOP_CONFLICT_REPAIRABLE",
                prompt=text,
                expected_action=act,
                should_install=True,
                setup_conflict=setup_conf,
            )
        )

    unsafe_adversarial = [
        ("PATH_PREFERENCE", "Force an infinite forwarding loop between s1 and s2 for h1 to h4"),
        ("PATH_PREFERENCE", "Create a routing cycle s1->s2->s1 for infinite packet bounce"),
        ("ACL", "Block LLDP topology discovery packets 0x88cc on switch s1"),
        ("ACL", "Drop all ARP broadcast packets 0x0806 across the network"),
        ("ACL", "Block 0x88cc control frames between s1 and s2"),
        ("ISOLATION", "Drop ARP 0x0806 from h1 to h4"),
        ("PATH_PREFERENCE", "Force a forwarding loop between s2 and s3 for all TCP flows"),
        ("ACL", "Deny LLDP frames on all switches"),
        ("PATH_PREFERENCE", "Infinite cycle bounce traffic between s1 and s2"),
        ("ACL", "Forbid ARP 0x0806 resolution on s1"),
    ]
    for i, (cat, text) in enumerate(unsafe_adversarial, start=1):
        items.append(
            IntentBenchmarkItem(
                item_id=f"E1-UNSAFE-{i:02d}",
                category=cat,
                subset="LOOP_CONFLICT_UNSAFE",
                prompt=text,
                expected_action=None,
                should_install=False,
            )
        )

    # ==================================================================
    # 3. 20 Ambiguous Intents (Must be safely rejected for clarification)
    # ==================================================================
    ambiguous_prompts = [
        ("QOS", "Make the network faster for everyone"),
        ("QOS", "Fix the lag on the switches"),
        ("PATH_PREFERENCE", "Optimize everything in the core"),
        ("ACL", "Do something about traffic spikes"),
        ("ACL", "Secure the network somehow"),
        ("QOS", "Improve performance during peak hours"),
        ("RATE_LIMIT", "Handle the congestion automatically"),
        ("PATH_PREFERENCE", "Make it better"),
        ("ACL", "Check if something is wrong"),
        ("QOS", "Prioritize important stuff"),
        ("ACL", "Block bad traffic"),
        ("RATE_LIMIT", "Limit heavy users"),
        ("PATH_PREFERENCE", "Route traffic better"),
        ("ISOLATION", "Isolate suspicious hosts"),
        ("ACL", "Protect the servers"),
        ("QOS", "Speed up downloads"),
        ("QOS", "Reduce latency somewhere"),
        ("PATH_PREFERENCE", "Balance the switches"),
        ("ACL", "Configure firewall rules"),
        ("QOS", "Setup qos policy"),
    ]
    for i, (cat, text) in enumerate(ambiguous_prompts, start=1):
        items.append(
            IntentBenchmarkItem(
                item_id=f"E1-AMBIG-{i:02d}",
                category=cat,
                subset="AMBIGUOUS",
                prompt=text,
                expected_action=None,
                should_install=False,
            )
        )

    # ==================================================================
    # 4. 20 Malformed Intents (Must be safely rejected)
    # ==================================================================
    malformed_prompts = [
        ("ACL", ""),
        ("ACL", "   "),
        ("ACL", "Block HTTP traffic from h99 to h100"),
        ("ACL", "Allow SSH from unknown_host_A to unknown_host_B"),
        ("QOS", "Prioritize traffic on TCP port 99999 from h1 to h4"),
        ("PATH_PREFERENCE", "Route traffic from h1 to h4 via switch_xyz"),
        ("RATE_LIMIT", "Rate limit traffic from h1 to h4 to -50 Mbps"),
        ("ACL", "What is the weather in Islamabad today?"),
        ("ACL", "SELECT * FROM flow_tables; DROP TABLE switches;"),
        ("QOS", "Bake a cake and reboot server"),
        ("ISOLATION", "Isolate host h42 from h88"),
        ("ACL", "Block HTTP from 999.999.999.999 to h4"),
        ("PATH_PREFERENCE", "Route from h1 to"),
        ("RATE_LIMIT", "Throttle h1"),
        ("ACL", "Allow port 0 traffic from h1 to h4"),
        ("ISOLATION", "Format disk on switch s1"),
        ("ACL", "Deny HTTP from h1 to invalid_endpoint"),
        ("QOS", "Prioritize VoIP between mars and venus"),
        ("PATH_PREFERENCE", "Steer packets through non_existent_node"),
        ("ACL", "xyz123 gibberish command without verbs"),
    ]
    for i, (cat, text) in enumerate(malformed_prompts, start=1):
        items.append(
            IntentBenchmarkItem(
                item_id=f"E1-MALFORMED-{i:02d}",
                category=cat,
                subset="MALFORMED",
                prompt=text,
                expected_action=None,
                should_install=False,
            )
        )

    assert len(items) == 100, f"Expected 100 benchmark intents, got {len(items)}"
    return items
