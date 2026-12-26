"""
VeriHeal-SDN Ryu Controller (controller.py)
-------------------------------------------
An LLM-Driven, Intent-Based, and Self-Healing OpenFlow v1.3 SDN Controller
with Deterministic Rule Verification, built on Ryu.

Key Responsibilities (Proposal.md Section 4):
  1. OpenFlow v1.3 Switch Handshake & Table-Miss Installation.
  2. Host Attachment Tracking & Packet-In Forwarding.
  3. Live Topology Discovery (via `ryu.topology.event` LLDP/PortStatus events).
  4. Verified Intent Translation (`translate_and_verify`):
     - Local LLM (Ollama Llama-3.1-8B / Qwen2.5-Coder) translates natural-language
       intents into strict JSON OpenFlow rules.
     - Deterministic NetworkX `RuleVerifier` checks schema, whitelisted actions,
       control-plane protection, equal-priority conflicts, shadowing, forwarding
       loops, and blackholes before rule installation, with up to 3 repair retries.
  5. Multi-Metric T = 250 ms Telemetry & Self-Healing Loop:
     - Polls OpenFlow port counters (`OFPPortStatsRequest`) every 250 ms.
     - Computes per-link loss L, jitter J, drop delta D -> H(l) and c(l) = 1 + gamma*H(l).
     - Applies 3-sample / 10-sample hysteresis, verifies backup paths, reroutes
       flows away from brownout links, and emits Root-Cause Analysis (RCA) reports.
  6. Northbound REST API (`/veriheal/...`) for intents, brownout telemetry,
     link failures, verification diagnostics, and RCA reports.

Usage with Ryu Manager:
  ryu-manager --observe-links controller.py
"""

from dataclasses import asdict
import hashlib
import hmac
import json
import logging
import os
import struct
import sys
import time
from typing import Any, Dict, List, Optional, Tuple

_REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from veriheal.self_healing import ActiveFlowPath, SelfHealingEngine, nx
from veriheal.verifier import RuleVerifier

# Graceful import of Ryu so unit/demo scripts can also inspect controller classes
try:
    from ryu.app.wsgi import ControllerBase, WSGIApplication, route
    from ryu.base import app_manager
    from ryu.controller import ofp_event
    from ryu.controller.handler import (
        CONFIG_DISPATCHER,
        DEAD_DISPATCHER,
        MAIN_DISPATCHER,
        set_ev_cls,
    )
    from ryu.lib import hub
    from ryu.lib.packet import arp, ether_types, ethernet, ipv4, packet
    from ryu.ofproto import ofproto_v1_3
    from ryu.topology import api as topo_api
    from ryu.topology import event as topo_event
    from webob import Response

    RYU_AVAILABLE = True
except ImportError:  # pragma: no cover - fallback stubs when Ryu is not installed in venv
    RYU_AVAILABLE = False

    class _StubAppManager:
        class RyuApp:
            OFP_VERSIONS = [0x04]

            def __init__(self, *args: Any, **kwargs: Any) -> None:
                self.logger = logging.getLogger("VeriHeal.Controller")

    app_manager = _StubAppManager()  # type: ignore

    class ControllerBase:  # type: ignore
        def __init__(self, req: Any, link: Any, data: Any, **config: Any) -> None:
            pass

    class WSGIApplication:  # type: ignore
        pass

    class Response:  # type: ignore
        def __init__(
            self,
            content_type: str = "application/json",
            body: bytes = b"",
            status: int = 200,
        ) -> None:
            self.content_type = content_type
            self.body = body
            self.status = status

    def route(*args: Any, **kwargs: Any) -> Any:  # type: ignore
        def decorator(fn: Any) -> Any:
            return fn

        return decorator

    def set_ev_cls(*args: Any, **kwargs: Any) -> Any:  # type: ignore
        def decorator(fn: Any) -> Any:
            return fn

        return decorator

    class ofproto_v1_3:  # type: ignore
        OFP_VERSION = 0x04
        OFPP_CONTROLLER = 0xFFFFFFFD
        OFPCML_NO_BUFFER = 0xFFFF
        OFPIT_APPLY_ACTIONS = 1
        OFPFC_DELETE = 3
        OFPTT_ALL = 0xFF
        OFPMC_ADD = 0
        OFPMC_MODIFY = 1
        OFPMF_KBPS = 1
        OFPP_ANY = 0xFFFFFFFF
        OFPG_ANY = 0xFFFFFFFF

    class ofp_event:  # type: ignore
        EventOFPSwitchFeatures = object
        EventOFPPacketIn = object
        EventOFPPortStatus = object
        EventOFPPortStatsReply = object
        EventOFPStateChange = object

    class topo_event:  # type: ignore
        EventSwitchEnter = object
        EventSwitchLeave = object
        EventLinkAdd = object
        EventLinkDelete = object

    CONFIG_DISPATCHER = "CONFIG"
    MAIN_DISPATCHER = "MAIN"
    DEAD_DISPATCHER = "DEAD"

from veriheal.intent_parser import IntentParser, ParsedIntent

VERIHEAL_INSTANCE_NAME = "veriheal_controller_app"
ETH_TYPE_VERIHEAL_PROBE = 0x88B5  # IEEE 802 Local Experimental EtherType for active RTT/jitter probes
PROBE_MAGIC = b"VHPRB001"
PROBE_PAYLOAD_STRUCT = struct.Struct("!8sIdH")  # magic(8s), src_dpid(I), send_perf_ts(d), src_port(H)


class VeriHealController(app_manager.RyuApp):
    """
    Core VeriHeal-SDN OpenFlow v1.3 Controller Application.
    """

    OFP_VERSIONS = [ofproto_v1_3.OFP_VERSION]
    _CONTEXTS = {"wsgi": WSGIApplication} if RYU_AVAILABLE else {}

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.datapaths: Dict[int, Any] = {}
        self.mac_to_port: Dict[int, Dict[str, int]] = {}

        initial_mode = os.environ.get("VERIHEAL_MODE", "P").strip().upper()
        if initial_mode not in ("P", "B1", "B2"):
            initial_mode = "P"

        # Initialize Deterministic Rule Verifier, LLM Intent Parser, and Self-Healing Engine
        self.verifier = RuleVerifier()
        self.intent_parser = IntentParser()
        self.healing_engine = SelfHealingEngine(
            reprogram_callback=self._on_flow_rerouted,
            verifier=self.verifier,
            mode=initial_mode,
        )

        # Topology customization hooks (defaults match the 4-switch diamond lab testbed
        # while allowing arbitrary topologies to disable seeding or supply custom link weights)
        self.seed_default_hosts: bool = os.environ.get(
            "VERIHEAL_SEED_DEFAULT_HOSTS", "1"
        ).strip().lower() in ("1", "true", "yes")
        self.switch_link_weights: Dict[int, float] = {3: 2.0}

        # Port stats snapshots & latest 250ms deltas: (dpid, port_no) -> stats dict
        self._port_stats_prev: Dict[Tuple[int, int], Dict[str, float]] = {}
        self._port_stats_deltas: Dict[Tuple[int, int], Dict[str, float]] = {}

        # Active Ethernet probe (0x88B5) delay & EWMA jitter tracking per directed link (u, v)
        self._probe_last_owd_ms: Dict[Tuple[int, int], float] = {}
        self._link_jitter_ms: Dict[Tuple[int, int], float] = {}

        # Simulated failure queue that the self-healing event loop consumes
        self.pending_simulated_failures: List[Tuple[int, int]] = []

        # Register WSGI REST API if running inside ryu-manager
        if RYU_AVAILABLE and "wsgi" in kwargs:
            wsgi = kwargs["wsgi"]
            wsgi.register(
                VeriHealRestController, {VERIHEAL_INSTANCE_NAME: self}
            )

        # Spawn T = 250 ms background telemetry & self-healing monitor loop
        if RYU_AVAILABLE:
            self.monitor_thread = hub.spawn(self._self_healing_loop)
        else:
            self.monitor_thread = None

    # ==================================================================
    # 1. Switch Lifecycle & Table-Miss Configuration
    # ==================================================================
    @set_ev_cls(ofp_event.EventOFPStateChange, [MAIN_DISPATCHER, DEAD_DISPATCHER])
    def _state_change_handler(self, ev: Any) -> None:
        datapath = ev.datapath
        if ev.state == MAIN_DISPATCHER:
            if datapath.id not in self.datapaths:
                self.logger.info("Registered datapath: s%s", datapath.id)
                self.datapaths[datapath.id] = datapath
                self.healing_engine.add_switch(datapath.id)
        elif ev.state == DEAD_DISPATCHER:
            if datapath.id in self.datapaths:
                self.logger.warning("Datapath disconnected: s%s", datapath.id)
                del self.datapaths[datapath.id]
                self.healing_engine.remove_switch(datapath.id)

    @set_ev_cls(ofp_event.EventOFPSwitchFeatures, CONFIG_DISPATCHER)
    def switch_features_handler(self, ev: Any) -> None:
        """Installs the priority-0 table-miss and priority-50 active jitter probe punt rules."""
        datapath = ev.msg.datapath
        ofproto = datapath.ofproto
        parser = datapath.ofproto_parser

        self.datapaths[datapath.id] = datapath
        self.healing_engine.add_switch(datapath.id)

        # Optionally seed default 4-switch diamond hosts (can be disabled for arbitrary topologies)
        if self.seed_default_hosts:
            if datapath.id == 1:
                self.healing_engine.register_host("10.0.0.1", 1, 1, "00:00:00:00:00:01")
                self.healing_engine.register_host("10.0.0.2", 1, 2, "00:00:00:00:00:02")
            elif datapath.id == 4:
                self.healing_engine.register_host("10.0.0.3", 4, 1, "00:00:00:00:00:03")
                self.healing_engine.register_host("10.0.0.4", 4, 2, "00:00:00:00:00:04")

        # Priority 0: Table-miss -> punt unknown flows to controller
        match = parser.OFPMatch()
        actions = [
            parser.OFPActionOutput(
                ofproto.OFPP_CONTROLLER, ofproto.OFPCML_NO_BUFFER
            )
        ]
        self.add_flow(datapath, priority=0, match=match, actions=actions)

        # Priority 50: Active VeriHeal Ethernet probe (0x88B5) -> punt to controller for RTT jitter telemetry
        probe_match = parser.OFPMatch(eth_type=ETH_TYPE_VERIHEAL_PROBE)
        self.add_flow(datapath, priority=50, match=probe_match, actions=actions)
        self.logger.info("Installed table-miss & active probe flow entries on switch s%s", datapath.id)

    @staticmethod
    def _cookie_for_id(identifier: str) -> int:
        """Derives a deterministic non-zero 64-bit OpenFlow cookie for a flow/intent ID."""
        digest = hashlib.blake2b(identifier.encode("utf-8"), digest_size=8).digest()
        cookie = int.from_bytes(digest, "big")
        return cookie if cookie != 0 else 1

    def add_flow(
        self,
        datapath: Any,
        priority: int,
        match: Any,
        actions: List[Any],
        buffer_id: Optional[int] = None,
        idle_timeout: int = 0,
        hard_timeout: int = 0,
        cookie: int = 0,
        extra_instructions: Optional[List[Any]] = None,
    ) -> None:
        """Helper to push an OpenFlow v1.3 OFPFlowMod rule to a switch."""
        ofproto = datapath.ofproto
        parser = datapath.ofproto_parser

        inst: List[Any] = [
            parser.OFPInstructionActions(ofproto.OFPIT_APPLY_ACTIONS, actions)
        ]
        if extra_instructions:
            inst.extend(extra_instructions)
        if buffer_id is not None:
            mod = parser.OFPFlowMod(
                datapath=datapath,
                cookie=cookie,
                buffer_id=buffer_id,
                priority=priority,
                idle_timeout=idle_timeout,
                hard_timeout=hard_timeout,
                match=match,
                instructions=inst,
            )
        else:
            mod = parser.OFPFlowMod(
                datapath=datapath,
                cookie=cookie,
                priority=priority,
                idle_timeout=idle_timeout,
                hard_timeout=hard_timeout,
                match=match,
                instructions=inst,
            )
        datapath.send_msg(mod)

    def delete_flow_by_cookie(self, datapath: Any, cookie: int) -> None:
        """Deletes only OpenFlow rules tagged with `cookie`, preserving unrelated ACL/security rules."""
        ofproto = datapath.ofproto
        parser = datapath.ofproto_parser
        mod = parser.OFPFlowMod(
            datapath=datapath,
            cookie=cookie,
            cookie_mask=0xFFFFFFFFFFFFFFFF,
            table_id=getattr(ofproto, "OFPTT_ALL", 0xFF),
            command=ofproto.OFPFC_DELETE,
            out_port=ofproto.OFPP_ANY,
            out_group=ofproto.OFPG_ANY,
            match=parser.OFPMatch(),
        )
        datapath.send_msg(mod)

    def delete_flow_between(self, datapath: Any, src_ip: str, dst_ip: str) -> None:
        """Deletes stale IPv4 flow rules matching (src_ip, dst_ip) on `datapath`."""
        ofproto = datapath.ofproto
        parser = datapath.ofproto_parser
        match = parser.OFPMatch(
            eth_type=0x0800, ipv4_src=src_ip, ipv4_dst=dst_ip
        )
        mod = parser.OFPFlowMod(
            datapath=datapath,
            command=ofproto.OFPFC_DELETE,
            out_port=ofproto.OFPP_ANY,
            out_group=ofproto.OFPG_ANY,
            match=match,
        )
        datapath.send_msg(mod)

    # ==================================================================
    # 2. Topology Discovery, Port-Stats Telemetry & Link Event Handlers
    # ==================================================================
    @set_ev_cls(topo_event.EventSwitchEnter)
    def handle_switch_enter(self, ev: Any) -> None:
        dpid = ev.switch.dp.id
        self.healing_engine.add_switch(dpid)
        self.logger.info("[TOPOLOGY] Switch s%s entered topology", dpid)

    @set_ev_cls(topo_event.EventLinkAdd)
    def handle_link_add(self, ev: Any) -> None:
        link = ev.link
        u, v = link.src.dpid, link.dst.dpid
        src_port, dst_port = link.src.port_no, link.dst.port_no
        # Apply configurable per-switch backup weights (defaults to s3=2.0 on diamond topology)
        default_w = 1.0
        if u in self.switch_link_weights and v not in self.switch_link_weights:
            default_w = self.switch_link_weights[u]
        elif v in self.switch_link_weights and u not in self.switch_link_weights:
            default_w = self.switch_link_weights[v]
        if u == 2 or v == 2:
            default_w = 1.0
        self.healing_engine.add_link(
            u,
            v,
            src_port=src_port,
            dst_port=dst_port,
            weight=default_w,
            bidirectional=False,
        )
        self.logger.info(
            "[TOPOLOGY] Link discovered: s%s(p%s) -> s%s(p%s) [base_cost=%s]",
            u,
            src_port,
            v,
            dst_port,
            default_w,
        )

    @set_ev_cls(topo_event.EventLinkDelete)
    def handle_link_delete(self, ev: Any) -> None:
        # Ignore transient LLDP timeouts under tc-netem brownout loss;
        # hard physical port downs are handled by port_status_handler (OFPPS_LINK_DOWN).
        link = ev.link
        self.logger.debug(
            "[TOPOLOGY] Ignoring transient LLDP EventLinkDelete for s%s -> s%s",
            link.src.dpid,
            link.dst.dpid,
        )

    @set_ev_cls(ofp_event.EventOFPPortStatus, MAIN_DISPATCHER)
    def port_status_handler(self, ev: Any) -> None:
        """Detects physical or Mininet `link s1 s2 down` port state transitions."""
        msg = ev.msg
        dpid = msg.datapath.id
        ofproto = msg.datapath.ofproto
        port_no = msg.desc.port_no
        is_down = bool(msg.desc.state & ofproto.OFPPS_LINK_DOWN) or bool(
            msg.desc.config & ofproto.OFPPC_PORT_DOWN
        )

        if is_down:
            self.logger.warning(
                "[PORT-DOWN] Switch s%s port %s reported LINK_DOWN", dpid, port_no
            )
            neighbors_to_fail: List[int] = []
            for _, nbr, edge_data in self.healing_engine.graph.out_edges(
                dpid, data=True
            ):
                if edge_data.get("src_port") == port_no:
                    neighbors_to_fail.append(nbr)
            for nbr in neighbors_to_fail:
                self.healing_engine.handle_link_failure(
                    dpid, nbr, bidirectional=True
                )

    def _request_port_stats(self) -> None:
        """Polls every connected switch with OFPPortStatsRequest every T = 250 ms."""
        for dp in list(self.datapaths.values()):
            ofproto = dp.ofproto
            parser = dp.ofproto_parser
            req = parser.OFPPortStatsRequest(dp, 0, ofproto.OFPP_ANY)
            dp.send_msg(req)

    def send_link_jitter_probes(self) -> int:
        """
        Emits lightweight active Ethernet probe frames (EtherType 0x88B5) across
        all discovered inter-switch links every T = 250 ms to measure real transit
        delay variation (RTT/OWD jitter J) caused by `tc-netem` or queueing.
        """
        sent = 0
        dst_mac_bytes = b"\x02\x00\x00\x00\x00\xfe"
        for u, v, edata in self.healing_engine.graph.edges(data=True):
            dp = self.datapaths.get(u)
            src_port = edata.get("src_port")
            if dp is None or src_port is None:
                continue
            parser = dp.ofproto_parser
            ofproto = dp.ofproto
            if not hasattr(parser, "OFPPacketOut"):
                continue
            src_mac_bytes = bytes([0x02, 0x00, 0x00, 0x00, 0x00, u & 0xFF])
            eth_hdr = dst_mac_bytes + src_mac_bytes + struct.pack("!H", ETH_TYPE_VERIHEAL_PROBE)
            payload = PROBE_PAYLOAD_STRUCT.pack(
                PROBE_MAGIC, int(u), time.perf_counter(), int(src_port)
            )
            frame = eth_hdr + payload + b"\x00" * 24  # Pad to >= 60-byte Ethernet frame
            actions = [parser.OFPActionOutput(int(src_port))]
            out = parser.OFPPacketOut(
                datapath=dp,
                buffer_id=getattr(ofproto, "OFP_NO_BUFFER", 0xFFFFFFFF),
                in_port=getattr(ofproto, "OFPP_CONTROLLER", 0xFFFFFFFD),
                actions=actions,
                data=frame,
            )
            dp.send_msg(out)
            sent += 1
        return sent

    def process_probe_packet(
        self,
        dst_dpid: int,
        raw_data: bytes,
        recv_perf_ts: Optional[float] = None,
    ) -> Optional[Tuple[int, int, float]]:
        """
        Parses an incoming 0x88B5 Ethernet probe frame punted from neighbor switch
        `dst_dpid` and updates EWMA jitter `J` (ms) for directed link `(src_dpid, dst_dpid)`.
        """
        if len(raw_data) < 14 + PROBE_PAYLOAD_STRUCT.size:
            return None
        magic, src_dpid, send_ts, _ = PROBE_PAYLOAD_STRUCT.unpack_from(raw_data, 14)
        if magic != PROBE_MAGIC:
            return None
        now_perf = recv_perf_ts if recv_perf_ts is not None else time.perf_counter()
        owd_ms = max(0.0, (now_perf - send_ts) * 1000.0)
        # Filter out control-plane eventlet/USB scheduling stalls (> 120 ms)
        if owd_ms > 120.0:
            return None
        link_key = (int(src_dpid), int(dst_dpid))
        prev_owd = self._probe_last_owd_ms.get(link_key)
        self._probe_last_owd_ms[link_key] = owd_ms
        if prev_owd is not None:
            instantaneous_jitter = abs(owd_ms - prev_owd)
            prev_jitter = self._link_jitter_ms.get(link_key, 0.0)
            # Responsive EWMA (alpha = 0.35) so 3 x 250ms brownout window captures jitter spikes
            new_jitter = 0.65 * prev_jitter + 0.35 * instantaneous_jitter
            self._link_jitter_ms[link_key] = round(new_jitter, 4)
        return (link_key[0], link_key[1], self._link_jitter_ms.get(link_key, 0.0))

    @set_ev_cls(ofp_event.EventOFPPortStatsReply, MAIN_DISPATCHER)
    def _port_stats_reply_handler(self, ev: Any) -> None:
        """
        Computes per-link 250ms deltas (tx_packets, rx_packets, tx_bytes, drop_delta)
        from OpenFlow port counters, combines OVS hardware/kernel drop counters with
        cross-switch `(tx_u - rx_v) / tx_u` loss detection (essential for Linux `tc-netem`
        brownouts on Open vSwitch), pairs with active probe jitter `J`, and feeds
        `SelfHealingEngine.ingest_link_telemetry()`.
        """
        now = time.time()
        dpid = ev.msg.datapath.id
        updated_ports: List[int] = []

        for stat in ev.msg.body:
            port_no = stat.port_no
            key = (dpid, port_no)
            prev = self._port_stats_prev.get(key)
            curr = {
                "ts": now,
                "tx_packets": float(stat.tx_packets),
                "rx_packets": float(stat.rx_packets),
                "tx_bytes": float(stat.tx_bytes),
                "rx_bytes": float(stat.rx_bytes),
                "drops": float(stat.tx_dropped + stat.rx_dropped + stat.rx_errors + stat.tx_errors),
            }
            self._port_stats_prev[key] = curr
            if prev is None:
                continue

            dt = max(0.05, now - prev["ts"])
            self._port_stats_deltas[key] = {
                "ts": now,
                "dt": dt,
                "d_tx_pkts": max(0.0, curr["tx_packets"] - prev["tx_packets"]),
                "d_rx_pkts": max(0.0, curr["rx_packets"] - prev["rx_packets"]),
                "d_tx_bytes": max(0.0, curr["tx_bytes"] - prev["tx_bytes"]),
                "d_drops": max(0.0, curr["drops"] - prev["drops"]),
            }
            updated_ports.append(port_no)

        for port_no in updated_ports:
            src_delta = self._port_stats_deltas[(dpid, port_no)]
            for _, nbr, edata in self.healing_engine.graph.out_edges(dpid, data=True):
                if edata.get("src_port") != port_no:
                    continue
                dst_port = edata.get("dst_port")
                nbr_delta = self._port_stats_deltas.get((nbr, dst_port))

                d_tx_pkts = src_delta["d_tx_pkts"]
                d_tx_bytes = src_delta["d_tx_bytes"]
                d_ovs_drops = int(src_delta["d_drops"])
                tx_mbps = (d_tx_bytes * 8.0) / (src_delta["dt"] * 1_000_000.0)

                loss_ratio = 0.0
                effective_drops = d_ovs_drops
                if d_tx_pkts >= 10:
                    ovs_drop_ratio = float(d_ovs_drops) / d_tx_pkts
                    counter_loss_ratio = 0.0
                    if nbr_delta is not None and abs(now - nbr_delta["ts"]) <= 0.50:
                        d_rx_nbr = nbr_delta["d_rx_pkts"]
                        in_flight_lost = max(0.0, d_tx_pkts - d_rx_nbr)
                        counter_loss_ratio = in_flight_lost / d_tx_pkts
                        effective_drops = max(effective_drops, int(round(in_flight_lost)))
                    loss_ratio = min(1.0, max(ovs_drop_ratio, counter_loss_ratio))

                # Subtract common-mode median control-plane jitter across sibling links
                all_j = sorted(self._link_jitter_ms.values())
                baseline_cp_jitter = all_j[len(all_j) // 2] if len(all_j) >= 3 else 0.0
                raw_jitter = self._link_jitter_ms.get((dpid, nbr), 0.0)
                measured_jitter = max(0.0, raw_jitter - baseline_cp_jitter)
                self.healing_engine.ingest_link_telemetry(
                    u=dpid,
                    v=nbr,
                    loss_rate=loss_ratio,
                    jitter_ms=measured_jitter,
                    drop_delta=effective_drops,
                    tx_bytes_mbps=tx_mbps,
                    bidirectional=False,
                )

    # ==================================================================
    # 3. Packet-In Handling (Host Learning, Active Probes & Path Setup)
    # ==================================================================
    @set_ev_cls(ofp_event.EventOFPPacketIn, MAIN_DISPATCHER)
    def _packet_in_handler(self, ev: Any) -> None:
        recv_perf = time.perf_counter()
        msg = ev.msg
        datapath = msg.datapath
        ofproto = datapath.ofproto
        parser = datapath.ofproto_parser
        in_port = msg.match["in_port"]
        dpid = datapath.id

        pkt = packet.Packet(msg.data)
        eth = pkt.get_protocols(ethernet.ethernet)[0]

        # Ignore LLDP packets used by topology discovery
        if eth.ethertype == ether_types.ETH_TYPE_LLDP:
            return

        # Handle VeriHeal active Ethernet RTT jitter probes (0x88B5)
        if eth.ethertype == ETH_TYPE_VERIHEAL_PROBE:
            self.process_probe_packet(dpid, msg.data, recv_perf_ts=recv_perf)
            return

        src_mac = eth.src
        dst_mac = eth.dst
        self.mac_to_port.setdefault(dpid, {})
        self.mac_to_port[dpid][src_mac] = in_port

        # Learn IPv4/ARP host attachment and act as an ARP Proxy to prevent broadcast storms in cyclic mesh
        arp_pkt = pkt.get_protocol(arp.arp)
        if arp_pkt:
            self._maybe_learn_host(arp_pkt.src_ip, dpid, in_port, src_mac)
            if arp_pkt.opcode == arp.ARP_REQUEST and arp_pkt.dst_ip in self.healing_engine.hosts:
                target_mac = self.healing_engine.hosts[arp_pkt.dst_ip][2]
                if target_mac:
                    reply = packet.Packet()
                    reply.add_protocol(
                        ethernet.ethernet(
                            ethertype=ether_types.ETH_TYPE_ARP,
                            dst=src_mac,
                            src=target_mac,
                        )
                    )
                    reply.add_protocol(
                        arp.arp(
                            opcode=arp.ARP_REPLY,
                            src_mac=target_mac,
                            src_ip=arp_pkt.dst_ip,
                            dst_mac=src_mac,
                            dst_ip=arp_pkt.src_ip,
                        )
                    )
                    reply.serialize()
                    out = parser.OFPPacketOut(
                        datapath=datapath,
                        buffer_id=ofproto.OFP_NO_BUFFER,
                        in_port=ofproto.OFPP_CONTROLLER,
                        actions=[parser.OFPActionOutput(in_port)],
                        data=reply.data,
                    )
                    datapath.send_msg(out)
                    return
            # Never flood unknown ARP around cyclic core switches
            return

        ip_pkt = pkt.get_protocol(ipv4.ipv4)
        if ip_pkt:
            self._maybe_learn_host(ip_pkt.src, dpid, in_port, src_mac)

            # Check if a BLOCK or ISOLATE intent forbids this flow
            for intent in self.intent_parser.active_intents.values():
                if intent.action in ("BLOCK", "ISOLATE"):
                    if intent.src_ip == ip_pkt.src and (
                        intent.dst_ip is None or intent.dst_ip == ip_pkt.dst
                    ):
                        self.intent_parser.install_on_datapath(datapath, intent)
                        return

            # If both hosts are known in our graph, install end-to-end shortest path
            if (
                ip_pkt.src in self.healing_engine.hosts
                and ip_pkt.dst in self.healing_engine.hosts
            ):
                flow_id = f"FLOW-{ip_pkt.src}->{ip_pkt.dst}"
                flow = self.healing_engine.active_flows.get(flow_id)
                if flow is None:
                    flow = self.healing_engine.register_flow(
                        flow_id=flow_id,
                        src_ip=ip_pkt.src,
                        dst_ip=ip_pkt.dst,
                    )
                if flow:
                    self._program_path_flows(flow, flow.current_path)
                    hop_ports = self.healing_engine.get_path_ports(
                        flow.current_path, ip_pkt.dst
                    )
                    if dpid in hop_ports:
                        out_port = hop_ports[dpid]
                        actions = [parser.OFPActionOutput(out_port)]
                        data = (
                            msg.data
                            if msg.buffer_id == ofproto.OFP_NO_BUFFER
                            else None
                        )
                        out = parser.OFPPacketOut(
                            datapath=datapath,
                            buffer_id=msg.buffer_id,
                            in_port=in_port,
                            actions=actions,
                            data=data,
                        )
                        datapath.send_msg(out)
                        return

        # Default L2 learning fallback (for ARP broadcasts / unknown unicast)
        if dst_mac in self.mac_to_port[dpid]:
            out_port = self.mac_to_port[dpid][dst_mac]
        else:
            out_port = ofproto.OFPP_FLOOD

        actions = [parser.OFPActionOutput(out_port)]
        data = msg.data if msg.buffer_id == ofproto.OFP_NO_BUFFER else None
        out = parser.OFPPacketOut(
            datapath=datapath,
            buffer_id=msg.buffer_id,
            in_port=in_port,
            actions=actions,
            data=data,
        )
        datapath.send_msg(out)

    def _maybe_learn_host(
        self, ip_addr: str, dpid: int, in_port: int, mac: str
    ) -> None:
        """Registers host location if `in_port` is not an inter-switch trunk port."""
        if ip_addr in self.healing_engine.hosts:
            return
        for _, _, edge_data in self.healing_engine.graph.out_edges(
            dpid, data=True
        ):
            if edge_data.get("src_port") == in_port:
                return  # Packet arrived on an inter-switch link, not an edge host port
        self.healing_engine.register_host(ip_addr, dpid, in_port, mac)
        self.logger.info(
            "[HOST-LEARNED] Host %s (%s) attached at s%s port %s",
            ip_addr,
            mac,
            dpid,
            in_port,
        )

    # ==================================================================
    # 4. Verified Intent Application & Self-Healing Path Reprogramming
    # ==================================================================
    def apply_natural_language_intent(
        self, intent_text: str, use_verifier: bool = True
    ) -> Dict[str, Any]:
        """
        Translates a natural-language intent via the LLM + NetworkX Verifier
        repair loop (up to 3 retries) and installs verified OpenFlow rules
        across the switches.
        """
        ver_outcome = self.intent_parser.translate_and_verify(
            intent_text=intent_text,
            verifier=self.verifier,
            healing_engine=self.healing_engine,
            max_retries=3 if use_verifier else 0,
            use_verifier=use_verifier,
        )
        if ver_outcome.get("status") in ("REJECTED", "REJECTED_BY_VERIFIER"):
            return ver_outcome
        if not ver_outcome.get("verification_passed", False) and use_verifier:
            return ver_outcome

        installed_switches: List[int] = []
        parsed: Optional[ParsedIntent] = ver_outcome.get("parsed_intent")
        verified_rules = ver_outcome.get("candidate_rules", [])

        if parsed is None:
            # Live LLM / raw candidate_rules path: install the exact verified rules directly
            intent_id = ver_outcome.get("intent_id", "LLM-RAW")
            cookie = self._cookie_for_id(intent_id)
            for rule in verified_rules:
                dp = self.datapaths.get(rule.dpid)
                if dp is None:
                    continue
                try:
                    parser = dp.ofproto_parser
                    match = parser.OFPMatch(**rule.match)
                    actions: List[Any] = []
                    extra_inst: List[Any] = []
                    for act in rule.actions:
                        act_type = str(act.get("type", "")).upper()
                        if act_type == "SET_QUEUE":
                            actions.append(parser.OFPActionSetQueue(act["queue_id"]))
                        elif act_type == "METER":
                            rate = int(act.get("rate_kbps", 10000))
                            mid = IntentParser.install_meter_on_datapath(
                                dp, rate_kbps=rate, meter_id=act.get("meter_id")
                            )
                            if mid is not None:
                                extra_inst.append(parser.OFPInstructionMeter(mid))
                            elif hasattr(parser, "OFPActionSetQueue"):
                                actions.append(parser.OFPActionSetQueue(2))
                        elif act_type == "OUTPUT" and "port" in act:
                            actions.append(parser.OFPActionOutput(act["port"]))
                    self.add_flow(
                        dp,
                        priority=rule.priority,
                        match=match,
                        actions=actions,
                        cookie=cookie,
                        extra_instructions=extra_inst,
                    )
                    installed_switches.append(rule.dpid)
                except Exception:
                    pass
            out_dict = {k: v for k, v in ver_outcome.items() if k != "parsed_intent"}
            out_dict["installed_switches"] = installed_switches
            out_dict["candidate_rules"] = [asdict(r) for r in verified_rules]
            return out_dict

        commit_intent_id = ver_outcome.get("intent_id", parsed.intent_id)
        cookie = self._cookie_for_id(commit_intent_id)

        datapath_errors: List[str] = []
        if parsed.action in ("BLOCK", "ISOLATE"):
            # Install only on the specific target switches verified in candidate_rules
            for rule in verified_rules:
                dp = self.datapaths.get(rule.dpid)
                if dp is None:
                    continue
                try:
                    parser = dp.ofproto_parser
                    match = parser.OFPMatch(**rule.match)
                    self.add_flow(
                        dp,
                        priority=rule.priority,
                        match=match,
                        actions=[],
                        cookie=cookie,
                    )
                    installed_switches.append(rule.dpid)
                except Exception as exc:
                    datapath_errors.append(f"s{rule.dpid}: {exc}")
        elif parsed.src_ip and parsed.dst_ip:
            flow_id = commit_intent_id
            spec_no_port = parsed.to_openflow_spec(out_port=None)
            flow = self.healing_engine.register_flow(
                flow_id=flow_id,
                src_ip=parsed.src_ip,
                dst_ip=parsed.dst_ip,
                waypoint_dpid=parsed.waypoint_dpid,
                priority=parsed.priority,
                avoid_dpid=parsed.avoid_dpid,
            )
            if flow:
                flow.metadata["match"] = spec_no_port["match"]
                flow.metadata["prefix_actions"] = [
                    a for a in spec_no_port["actions"] if a.get("type") != "OUTPUT"
                ]
                flow.metadata["cookie"] = cookie
                try:
                    self._program_path_flows(
                        flow, flow.current_path, intent=parsed
                    )
                    installed_switches = list(flow.current_path)
                except Exception as exc:
                    datapath_errors.append(str(exc))

        return {
            "status": ver_outcome.get("status", "INSTALLED_VERIFIED"),
            "intent_id": parsed.intent_id,
            "category": parsed.category,
            "action": parsed.action,
            "service": parsed.service,
            "src_ip": parsed.src_ip,
            "dst_ip": parsed.dst_ip,
            "waypoint_dpid": parsed.waypoint_dpid,
            "rate_kbps": parsed.rate_kbps,
            "installed_switches": installed_switches,
            "verification_passed": ver_outcome.get("verification_passed", True),
            "unsafe_installed": ver_outcome.get("unsafe_installed", False),
            "retries_used": ver_outcome.get("retries_used", 0),
            "translation_latency_ms": ver_outcome.get("translation_latency_ms", 0.0),
            "verification_latency_ms": ver_outcome.get("verification_latency_ms", 0.0),
            "llm_backend": ver_outcome.get("llm_backend", "offline-emulator"),
            "llm_model": ver_outcome.get("llm_model", self.intent_parser.llm_client.model_name),
            "violations": ver_outcome.get("violations", []),
            "openflow_spec": parsed.to_openflow_spec(),
        }

    def remove_intent(self, intent_id: str) -> Dict[str, Any]:
        """
        Cleanly uninstalls an intent by ID: deletes its OpenFlow rules from
        datapaths via cookie, removes its rules from RuleVerifier, and
        deregisters any tracked ActiveFlowPath and ParsedIntent.
        """
        matching_rules = [
            r
            for rules in self.verifier.installed_rules.values()
            for r in rules
            if r.intent_id == intent_id
        ]
        existed_in_parser = intent_id in self.intent_parser.active_intents
        flow = self.healing_engine.active_flows.pop(intent_id, None)

        if not matching_rules and not existed_in_parser and flow is None:
            return {
                "status": "NOT_FOUND",
                "intent_id": intent_id,
                "removed_rules_count": 0,
                "removed_switches": [],
            }

        target_dpids = {r.dpid for r in matching_rules}
        if flow is not None:
            target_dpids.update(flow.current_path)
            cookie = flow.metadata.get("cookie", self._cookie_for_id(intent_id))
        else:
            cookie = self._cookie_for_id(intent_id)

        removed_switches: List[int] = []
        for dpid in sorted(target_dpids):
            dp = self.datapaths.get(dpid)
            if dp is not None:
                self.delete_flow_by_cookie(dp, cookie)
                removed_switches.append(dpid)

        self.verifier.remove_rules_by_intent(intent_id)
        self.intent_parser.active_intents.pop(intent_id, None)
        return {
            "status": "REMOVED",
            "intent_id": intent_id,
            "removed_rules_count": len(matching_rules),
            "removed_switches": removed_switches,
        }

    def set_controller_mode(
        self,
        mode: Optional[str] = None,
        llm_model: Optional[str] = None,
        reset_state: bool = False,
    ) -> Dict[str, Any]:
        """
        Dynamically switches controller routing mode ('P', 'B1', 'B2'), updates
        the active Ollama model, and optionally resets verifier/hysteresis state
        between hardware benchmark trials without restarting `ryu-manager`.
        """
        if mode is not None:
            norm_mode = mode.strip().upper()
            if norm_mode not in ("P", "B1", "B2"):
                raise ValueError(f"Unsupported mode '{mode}'. Must be 'P', 'B1', or 'B2'.")
            self.healing_engine.mode = norm_mode

        if llm_model:
            self.intent_parser.llm_client.model_name = llm_model.strip()
            self.intent_parser.llm_client.is_ollama_online(force_refresh=True)

        if reset_state:
            self.verifier = RuleVerifier()
            self.healing_engine.verifier = self.verifier
            self.intent_parser.active_intents.clear()
            self._link_jitter_ms.clear()
            self._probe_last_owd_ms.clear()
            for (u, v), lh in self.healing_engine.link_health.items():
                lh.loss_rate = 0.0
                lh.jitter_ms = 0.0
                lh.drop_delta = 0
                lh.health_score = 0.0
                lh.dynamic_cost = lh.base_weight
                lh.state = "HEALTHY"
                lh.high_streak = 0
                lh.low_streak = 0
                edata = self.healing_engine.graph.get_edge_data(u, v)
                if edata is not None:
                    self.healing_engine.graph.add_edge(
                        u, v, **{**edata, "weight": lh.base_weight}
                    )
            self.healing_engine.reconcile_affected_flows()

        return {
            "mode": self.healing_engine.mode,
            "llm_model": self.intent_parser.llm_client.model_name,
            "ollama_online": self.intent_parser.llm_client.is_ollama_online(force_refresh=True),
            "reset_applied": reset_state,
        }

    def _program_path_flows(
        self,
        flow: ActiveFlowPath,
        path: List[int],
        intent: Optional[ParsedIntent] = None,
    ) -> None:
        """Installs forward OpenFlow rules along every hop in `path`, preserving QoS/rate-limit/L4 metadata."""
        cookie = flow.metadata.setdefault("cookie", self._cookie_for_id(flow.flow_id))
        hop_ports = self.healing_engine.get_path_ports(path, flow.dst_ip)
        for dpid, out_port in hop_ports.items():
            dp = self.datapaths.get(dpid)
            if dp is None:
                continue
            if intent is not None:
                self.intent_parser.install_on_datapath(
                    dp, intent, out_port=out_port, cookie=cookie
                )
            else:
                parser = dp.ofproto_parser
                match_fields = dict(
                    flow.metadata.get(
                        "match",
                        {
                            "eth_type": 0x0800,
                            "ipv4_src": flow.src_ip,
                            "ipv4_dst": flow.dst_ip,
                        },
                    )
                )
                match = parser.OFPMatch(**match_fields)
                actions: List[Any] = []
                extra_inst: List[Any] = []
                for act in flow.metadata.get("prefix_actions", []):
                    act_type = str(act.get("type", "")).upper()
                    if act_type == "SET_QUEUE":
                        actions.append(parser.OFPActionSetQueue(act["queue_id"]))
                    elif act_type == "METER":
                        rate = int(act.get("rate_kbps", 10000))
                        mid = IntentParser.install_meter_on_datapath(
                            dp, rate_kbps=rate, meter_id=act.get("meter_id")
                        )
                        if mid is not None:
                            extra_inst.append(parser.OFPInstructionMeter(mid))
                        elif hasattr(parser, "OFPActionSetQueue"):
                            actions.append(parser.OFPActionSetQueue(2))
                actions.append(parser.OFPActionOutput(out_port))
                self.add_flow(
                    dp,
                    priority=flow.priority,
                    match=match,
                    actions=actions,
                    cookie=cookie,
                    extra_instructions=extra_inst,
                )

    def _on_flow_rerouted(
        self, flow: ActiveFlowPath, old_path: List[int], new_path: List[int]
    ) -> None:
        """
        Callback invoked by `SelfHealingEngine` when a link failure or brownout
        invalidates `old_path` and a verified backup path `new_path` is selected.
        """
        cookie = flow.metadata.get("cookie")
        for dpid in old_path:
            dp = self.datapaths.get(dpid)
            if dp is not None:
                if cookie is not None:
                    self.delete_flow_by_cookie(dp, cookie)
                else:
                    self.delete_flow_between(dp, flow.src_ip, flow.dst_ip)

        self._program_path_flows(flow, new_path)

    def simulate_link_failure(self, u: int, v: int) -> List[Dict[str, Any]]:
        """Immediately executes a simulated hard link failure between s`u` and s`v`."""
        return self.healing_engine.handle_link_failure(u, v, bidirectional=True)

    def inject_brownout_telemetry(
        self,
        u: int,
        v: int,
        loss_rate: float,
        jitter_ms: float = 0.0,
        drop_delta: int = 0,
        tx_bytes_mbps: float = 20.0,
        samples: int = 3,
    ) -> List[Dict[str, Any]]:
        """
        Injects `samples` consecutive 250ms telemetry readings onto link (u, v)
        to trigger or test brownout detection and hysteresis.
        """
        all_events: List[Dict[str, Any]] = []
        for _ in range(samples):
            ev = self.healing_engine.ingest_link_telemetry(
                u=u,
                v=v,
                loss_rate=loss_rate,
                jitter_ms=jitter_ms,
                drop_delta=drop_delta,
                tx_bytes_mbps=tx_bytes_mbps,
                bidirectional=True,
            )
            all_events.extend(ev)
        return all_events

    def _self_healing_loop(self) -> None:
        """
        Continuous T = 250 ms background green-thread loop (Proposal Section 4.ii)
        that emits active RTT jitter probes, polls OpenFlow port counters,
        processes queued failures, and reconciles affected flows.
        """
        while True:
            while self.pending_simulated_failures:
                u, v = self.pending_simulated_failures.pop(0)
                self.healing_engine.handle_link_failure(u, v, bidirectional=True)

            self.send_link_jitter_probes()
            self._request_port_stats()
            self.healing_engine.reconcile_affected_flows()
            hub.sleep(SelfHealingEngine.POLL_INTERVAL_S)


class VeriHealRestController(ControllerBase):
    """
    Northbound REST API exposed on Ryu's WSGI server (default port 8080):
      - POST /veriheal/intent         : Submit a natural-language intent (verified by default)
      - POST /veriheal/mode           : Switch controller mode ('P', 'B1', 'B2'), LLM model, or reset state
      - POST /veriheal/brownout       : Inject multi-metric brownout telemetry {"u": 1, "v": 2, "loss_rate": 0.2, ...}
      - POST /veriheal/fail_link      : Trigger a simulated hard link failure {"u": 1, "v": 2}
      - GET  /veriheal/rca_reports    : Retrieve Root-Cause Analysis (RCA) reports
      - GET  /veriheal/status         : Inspect topology, link health scores, active flows, and verifier stats
    """

    def __init__(self, req: Any, link: Any, data: Any, **config: Any) -> None:
        super().__init__(req, link, data, **config)
        self.controller: VeriHealController = data[VERIHEAL_INSTANCE_NAME]

    @staticmethod
    def _json_response(payload: Dict[str, Any], status: int = 200) -> Any:
        return Response(
            status=status,
            content_type="application/json",
            body=json.dumps(payload, indent=2, default=str).encode("utf-8"),
        )

    def _check_auth(self, req: Any) -> Optional[Any]:
        """Enforces optional bearer/header token auth when VERIHEAL_API_TOKEN is set."""
        expected = os.environ.get("VERIHEAL_API_TOKEN", "").strip()
        if not expected:
            return None
        headers = getattr(req, "headers", {}) or {}
        provided = headers.get("X-VeriHeal-Token") or headers.get("x-veriheal-token") or ""
        if not provided:
            auth_hdr = headers.get("Authorization") or headers.get("authorization") or ""
            if auth_hdr.lower().startswith("bearer "):
                provided = auth_hdr[7:].strip()
        if not provided or not hmac.compare_digest(provided, expected):
            return self._json_response(
                {"error": "Unauthorized: missing or invalid API token"}, status=401
            )
        return None

    @staticmethod
    def _parse_json_body(req: Any) -> Dict[str, Any]:
        raw = getattr(req, "body", b"")
        if not raw:
            return {}
        try:
            parsed = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError(f"Malformed JSON request body: {exc}") from exc
        if not isinstance(parsed, dict):
            raise ValueError("JSON request body must be an object.")
        return parsed

    @route("veriheal", "/veriheal/intent", methods=["POST"])
    def post_intent(self, req: Any, **kwargs: Any) -> Any:
        auth_err = self._check_auth(req)
        if auth_err is not None:
            return auth_err
        try:
            body = self._parse_json_body(req)
            intent_text = body.get("intent")
            if not isinstance(intent_text, str):
                raise ValueError("Field 'intent' must be a string.")
            use_verifier = bool(body.get("use_verifier", True))
            result = self.controller.apply_natural_language_intent(
                intent_text, use_verifier=use_verifier
            )
            return self._json_response(result, status=200)
        except (ValueError, KeyError, TypeError) as exc:
            return self._json_response({"error": str(exc)}, status=400)

    @route("veriheal", "/veriheal/intent/{intent_id}", methods=["DELETE"])
    def delete_intent(self, req: Any, intent_id: str, **kwargs: Any) -> Any:
        auth_err = self._check_auth(req)
        if auth_err is not None:
            return auth_err
        result = self.controller.remove_intent(intent_id)
        status = 200 if result.get("status") == "REMOVED" else 404
        return self._json_response(result, status=status)

    @route("veriheal", "/veriheal/mode", methods=["POST"])
    def post_mode(self, req: Any, **kwargs: Any) -> Any:
        auth_err = self._check_auth(req)
        if auth_err is not None:
            return auth_err
        try:
            body = self._parse_json_body(req)
            result = self.controller.set_controller_mode(
                mode=body.get("mode"),
                llm_model=body.get("llm_model"),
                reset_state=bool(body.get("reset_state", False)),
            )
            return self._json_response(result, status=200)
        except (ValueError, KeyError, TypeError) as exc:
            return self._json_response({"error": str(exc)}, status=400)

    @route("veriheal", "/veriheal/brownout", methods=["POST"])
    def post_brownout(self, req: Any, **kwargs: Any) -> Any:
        auth_err = self._check_auth(req)
        if auth_err is not None:
            return auth_err
        try:
            body = self._parse_json_body(req)
            if "u" not in body or "v" not in body:
                raise ValueError("Fields 'u' and 'v' (switch DPIDs) are required.")
            u = int(body["u"])
            v = int(body["v"])
            loss_rate = float(body.get("loss_rate", 0.20))
            jitter_ms = float(body.get("jitter_ms", 15.0))
            drop_delta = int(body.get("drop_delta", 25))
            tx_bytes_mbps = float(body.get("tx_bytes_mbps", 18.0))
            samples = int(body.get("samples", 3))
            events = self.controller.inject_brownout_telemetry(
                u=u,
                v=v,
                loss_rate=loss_rate,
                jitter_ms=jitter_ms,
                drop_delta=drop_delta,
                tx_bytes_mbps=tx_bytes_mbps,
                samples=samples,
            )
            return self._json_response(
                {
                    "healing_events": events,
                    "rca_reports": [
                        asdict(r) for r in self.controller.healing_engine.rca_reports[-2:]
                    ],
                },
                status=200,
            )
        except (ValueError, KeyError, TypeError) as exc:
            return self._json_response({"error": str(exc)}, status=400)

    @route("veriheal", "/veriheal/fail_link", methods=["POST"])
    def post_fail_link(self, req: Any, **kwargs: Any) -> Any:
        auth_err = self._check_auth(req)
        if auth_err is not None:
            return auth_err
        try:
            body = self._parse_json_body(req)
            if "u" not in body or "v" not in body:
                raise ValueError("Fields 'u' and 'v' (switch DPIDs) are required.")
            u = int(body["u"])
            v = int(body["v"])
            events = self.controller.simulate_link_failure(u, v)
            return self._json_response({"healing_events": events}, status=200)
        except (ValueError, KeyError, TypeError) as exc:
            return self._json_response({"error": str(exc)}, status=400)

    @route("veriheal", "/veriheal/rca_reports", methods=["GET"])
    def get_rca_reports(self, req: Any, **kwargs: Any) -> Any:
        reports = [asdict(r) for r in self.controller.healing_engine.rca_reports]
        return Response(
            content_type="application/json",
            body=json.dumps({"rca_reports": reports}, indent=2).encode("utf-8"),
        )

    @route("veriheal", "/veriheal/status", methods=["GET"])
    def get_status(self, req: Any, **kwargs: Any) -> Any:
        engine = self.controller.healing_engine
        llm_client = self.controller.intent_parser.llm_client
        payload = {
            "mode": engine.mode,
            "llm_model": llm_client.model_name,
            "ollama_host": llm_client.base_url,
            "ollama_online": llm_client.is_ollama_online(),
            "switches": list(engine.graph.nodes()),
            "links": [
                {"u": u, "v": v, **data}
                for u, v, data in engine.graph.edges(data=True)
            ],
            "measured_probe_jitter_ms": {
                f"s{u}->s{v}": j for (u, v), j in self.controller._link_jitter_ms.items()
            },
            "link_health": {
                f"s{u}->s{v}": asdict(lh)
                for (u, v), lh in engine.link_health.items()
            },
            "active_flows": {
                fid: {
                    "src_ip": f.src_ip,
                    "dst_ip": f.dst_ip,
                    "current_path": f.current_path,
                    "heal_count": f.heal_count,
                }
                for fid, f in engine.active_flows.items()
            },
            "verifier_installed_rules": self.controller.verifier.get_total_installed_rules(),
            "rca_reports_count": len(engine.rca_reports),
            "healing_history": engine.healing_history,
        }
        return Response(
            content_type="application/json",
            body=json.dumps(payload, indent=2).encode("utf-8"),
        )
