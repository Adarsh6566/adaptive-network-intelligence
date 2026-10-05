"""Offline derivation: raw run artifacts -> directed core-link telemetry.

    PCAP  ->  per-packet records  ->  time bins  ->  rate  ->  utilization
                                          ^
                          kernel counters -+  (independent cross-check, not the source)

INDEPENDENCE. This module re-derives every number from per-packet records. It does
not read link_attribution.json, does not call validate_run1.py, and does not reuse
pcap_reader.read()'s aggregates. It shares only the pcap record iterator, because a
second hand-written pcap parser would add a second place to be wrong about the file
format without adding any independence about the ARITHMETIC, which is what Part B is
actually testing. The arithmetic here -- binning, summation, rate, utilization -- is
written from scratch and checked three ways: against theory, against the existing
validator, and against the kernel counters.

DIRECTION. tcpdump on R1-c1 captures BOTH directions, so a raw per-interface byte
total is not a directed measurement. Each direction is therefore derived from its
EGRESS interface only: R1->R2 is measured at R1-c1, filtered to frames whose source
MAC belongs to R1-c1. That choice makes the PCAP figure line up with tx_bytes on the
same interface, so the cross-check compares like with like instead of comparing a
bidirectional total against a unidirectional counter.

MAC/node binding is LEARNED FROM THE EVIDENCE, not hard-coded: ARP frames carry
sender-IP and sender-MAC, and configuration already states that 10.100.1.1 is R1-c1.
ARP happens during setup, before the measurement window opens, so learning reads the
whole capture while accounting reads only the window.

CAPACITY is metadata read from configuration. Inferring it from observed throughput
would make utilization circular, and a later experiment will deliberately change
capacity -- so capacity_bps is carried in the output rather than folded away into a
ratio.
"""

import struct
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from pcap_reader import iter_packets

ETH_IPV4 = 0x0800
ETH_ARP = 0x0806
IPPROTO_UDP = 17
IPPROTO_TCP = 6
IPPROTO_ICMP = 1


# --------------------------------------------------------------------------- topology

def core_link_table(cfg: dict) -> list:
    """Flatten configured core links. capacity_bps comes from config, never traffic."""
    out = []
    for cl in cfg.get("core_links") or []:
        out.append({
            "link_id": cl["id"],
            "a_node": cl["a"]["node"], "a_intf": cl["a"]["intf"],
            "a_ip": cl["a"]["ip"].split("/")[0],
            "b_node": cl["b"]["node"], "b_intf": cl["b"]["intf"],
            "b_ip": cl["b"]["ip"].split("/")[0],
            "capacity_bps": int(float(cl["bandwidth_mbps"]) * 1_000_000),
            "role": cl.get("role", ""),
        })
    return out


def directed_interfaces(cfg: dict) -> list:
    """One record per DIRECTED core link -- six links become twelve directions.

    Direction a->b is observed at a's interface as egress. Keeping both directions
    explicit is a requirement, not a nicety: once a routing change or a link failure
    makes traffic asymmetric, an undirected series cannot express what happened.
    """
    out = []
    for link in core_link_table(cfg):
        for src, dst, intf, own_ip in (
            (link["a_node"], link["b_node"], link["a_intf"], link["a_ip"]),
            (link["b_node"], link["a_node"], link["b_intf"], link["b_ip"]),
        ):
            out.append({
                "link_id": link["link_id"],
                "src_node": src, "dst_node": dst,
                "direction": f"{src}->{dst}",
                "egress_iface": intf,
                "egress_ip": own_ip,
                "capacity_bps": link["capacity_bps"],
                "role": link["role"],
            })
    return out


def workload_ports(cfg: dict) -> dict:
    """Port-based workload classification for layered workloads.

    WHY THIS EXISTS. flow_keys() below identifies workload traffic by an EXACT
    5-tuple taken from `cfg["flows"]`. That is correct and sufficient for Stage 2,
    where three CBR flows bind fixed source ports and the whole workload is three
    enumerable tuples.

    It cannot work for a layered workload. Layer D opens thousands of short TCP
    connections from kernel-assigned ephemeral source ports; those tuples are not
    knowable in advance and not stable between runs. Classifying by exact tuple would
    silently push every TCP packet into "other", so `_workload` would report only the
    UDP layers while `_total` carried everything -- the two columns would stop meaning
    what their names say, which is the one thing the derivation must not do.

    So for workload runs, membership is decided by DESTINATION PORT, which is the part
    of the tuple the configuration actually controls:

        UDP dst_port in the declared stream ports        -> that stream's layer
        TCP dst_port in the declared server ports        -> forward TCP data
        TCP src_port in the declared server ports        -> reverse TCP (ACKs)
        ICMP                                              -> probe
        ARP                                               -> control

    Server ports are the server's, so direction is recoverable from which end of the
    tuple matches -- which keeps the forward and reverse legs of a TCP flow
    distinguishable without inspecting flags.
    """
    wl = cfg.get("workload") or {}
    if not wl:
        return {}
    udp_ports, tcp_ports, by_port = {}, set(), {}
    for group, key in (("background", "pairs"), ("burst", "sources"),
                       ("udp_controlled", "flows")):
        g = wl.get(group) or {}
        if not g.get("enabled"):
            continue
        for i, item in enumerate(g.get(key) or []):
            dp = int(item["dst_port"])
            udp_ports[dp] = group
            by_port[("UDP", dp)] = f"{group}[{i}]"
    st = wl.get("short_tcp") or {}
    if st.get("enabled"):
        base = int(st["server_port_base"])
        for i in range(len(st.get("pairs") or [])):
            tcp_ports.add(base + i)
            by_port[("TCP", base + i)] = f"short_tcp[{i}]"
    lt = wl.get("long_tcp") or {}
    if lt.get("enabled"):
        for i, f in enumerate(lt.get("flows") or []):
            tcp_ports.add(int(f["server_port"]))
            by_port[("TCP", int(f["server_port"]))] = f"long_tcp[{i}]"
    return {"udp": udp_ports, "tcp": tcp_ports, "label": by_port}


def classify_workload(pkt: bytes, wp: dict):
    """(label | None, kind) using the port sets from workload_ports()."""
    if len(pkt) < 14:
        return None, "short"
    et = struct.unpack(">H", pkt[12:14])[0]
    if et == ETH_ARP:
        return None, "arp"
    if et != ETH_IPV4 or len(pkt) < 34:
        return None, "non_ipv4"
    ihl = (pkt[14] & 0x0F) * 4
    proto = pkt[23]
    if proto == IPPROTO_ICMP:
        return None, "icmp"
    if _is_later_fragment(pkt):
        return None, "ip_fragment"
    if len(pkt) < 14 + ihl + 4:
        return None, "other_ip"
    sp, dp = struct.unpack(">HH", pkt[14 + ihl:14 + ihl + 4])
    if proto == IPPROTO_UDP:
        layer = wp["udp"].get(dp)
        if layer:
            return wp["label"].get(("UDP", dp)), f"udp_{layer}"
        return None, "udp_other"
    if proto == IPPROTO_TCP:
        if dp in wp["tcp"]:
            return wp["label"].get(("TCP", dp)), "tcp_forward"
        if sp in wp["tcp"]:
            return wp["label"].get(("TCP", sp)), "tcp_reverse"
        return None, "tcp_other"
    return None, "other_ip"


def flow_keys(cfg: dict) -> dict:
    """flow_id -> (src_ip, src_port, dst_ip, dst_port). Experimental traffic only.

    Built from the manifest's declared flows so that 'workload' means exactly what
    the run intended to generate, and anything else -- probe ICMP, ARP -- is counted
    separately rather than quietly inflating a link's measured rate.
    """
    host_ip = {al["host"]["node"]: al["host"]["ip"].split("/")[0]
               for al in cfg["access_links"]}
    keys = {}
    for f in cfg.get("flows") or []:
        keys[f["id"]] = (host_ip[f["sender"]], int(f["source_port"]),
                         host_ip[f["receiver"]], int(f["dst_port"]))
    return keys


# --------------------------------------------------------------------------- parsing

def _mac(raw: bytes) -> str:
    return ":".join(f"{b:02x}" for b in raw)


def learn_mac_bindings(pcap_path: Path) -> dict:
    """ip -> mac, learned from ARP sender fields in the capture.

    ARP layout after the 14-byte Ethernet header: htype/ptype/hlen/plen/oper occupy
    8 bytes, then sender-hardware-address (6) and sender-protocol-address (4). With
    snaplen 96 the whole 42-byte frame is captured, so nothing here depends on
    payload bytes surviving truncation.
    """
    bindings = {}
    for _ts, _orig, pkt in iter_packets(pcap_path):
        if len(pkt) < 42:
            continue
        if struct.unpack(">H", pkt[12:14])[0] != ETH_ARP:
            continue
        sha = _mac(pkt[22:28])
        spa = ".".join(str(b) for b in pkt[28:32])
        bindings.setdefault(spa, sha)
    return bindings


def _is_later_fragment(pkt: bytes) -> bool:
    """True for an IPv4 fragment with a non-zero offset.

    Such a packet carries no UDP or TCP header, so the two bytes at the port offset
    are payload. Both classifiers below would read them as ports and could land the
    fragment in a workload flow it has nothing to do with, or in `other`, depending on
    the payload bytes -- a misclassification whose size depends on the data.

    No run so far can fragment: the largest configured UDP payload is 1400 B against a
    1500 B MTU, and TCP segments to the MSS. This is a guard on a configuration change,
    and it returns a DISTINCT kind rather than silently folding fragments into
    `other_ip`, so the condition is visible in kind_totals if it ever occurs.
    """
    if len(pkt) < 22:
        return False
    flags_frag = struct.unpack(">H", pkt[20:22])[0]
    return (flags_frag & 0x1FFF) != 0


def _classify(pkt: bytes, keys: dict):
    """Return (flow_id | None, kind). kind is 'udp_workload' | 'udp_other' | 'icmp' | ..."""
    if len(pkt) < 14:
        return None, "short"
    ethertype = struct.unpack(">H", pkt[12:14])[0]
    if ethertype == ETH_ARP:
        return None, "arp"
    if ethertype != ETH_IPV4 or len(pkt) < 34:
        return None, "non_ipv4"
    ihl = (pkt[14] & 0x0F) * 4
    proto = pkt[23]
    src = ".".join(str(b) for b in pkt[26:30])
    dst = ".".join(str(b) for b in pkt[30:34])
    if proto == IPPROTO_ICMP:
        return None, "icmp"
    if _is_later_fragment(pkt):
        return None, "ip_fragment"
    if proto != IPPROTO_UDP or len(pkt) < 14 + ihl + 4:
        return None, "other_ip"
    sp, dp = struct.unpack(">HH", pkt[14 + ihl:14 + ihl + 4])
    tup = (src, sp, dst, dp)
    for fid, k in keys.items():
        if k == tup:
            return fid, "udp_workload"
    return None, "udp_other"


# --------------------------------------------------------------------------- binning

def bin_edges(t_start: float, t_end: float, delta_s: float) -> list:
    """Fixed-width bins over [t_start, t_end). The final bin is PARTIAL whenever the
    window is not an exact multiple of delta, and is reported with its real duration
    rather than padded -- a short bin divided by a nominal delta would understate the
    rate, which is bias rather than noise.
    """
    edges = []
    i, t = 0, t_start
    while t < t_end - 1e-9:
        nxt = min(t_start + (i + 1) * delta_s, t_end)
        edges.append({"bin_index": i, "bin_start": t, "bin_end": nxt,
                      "duration_s": nxt - t})
        i += 1
        t = nxt
    return edges


def bin_pcap_egress(pcap_path: Path, own_mac: str, edges: list, keys: dict,
                    workload_ports_map: dict = None) -> dict:
    """Aggregate EGRESS frames into bins. Returns per-bin totals plus flow attribution.

    Only frames whose source MAC is this interface's are counted, which is what makes
    the result a directed measurement rather than a link total. Byte accounting uses
    orig_len (on-wire length), never the truncated captured length.
    """
    if not edges:
        return {"bins": [], "flow_totals": {}, "kind_totals": {}}
    t0, t_end = edges[0]["bin_start"], edges[-1]["bin_end"]
    delta = edges[0]["duration_s"]
    n = len(edges)

    tot_b = [0] * n
    tot_p = [0] * n
    work_b = [0] * n
    work_p = [0] * n
    flow_totals = defaultdict(lambda: {"packets": 0, "bytes": 0})
    kind_totals = defaultdict(lambda: {"packets": 0, "bytes": 0})

    for ts, orig, pkt in iter_packets(pcap_path):
        if ts < t0 or ts >= t_end:
            continue                                  # outside the measurement window
        if len(pkt) < 12 or _mac(pkt[6:12]) != own_mac:
            continue                                  # ingress, or not from this port
        idx = int((ts - t0) // delta)
        if idx >= n:                                  # float edge case on the last bin
            idx = n - 1
        tot_b[idx] += orig
        tot_p[idx] += 1
        # Port-based for layered workloads (ephemeral TCP source ports make exact
        # 5-tuple matching impossible); exact-tuple for the Stage 2 CBR path, which
        # keeps every existing artifact's numbers byte-identical.
        if workload_ports_map:
            fid, kind = classify_workload(pkt, workload_ports_map)
        else:
            fid, kind = _classify(pkt, keys)
        k = kind_totals[kind]
        k["packets"] += 1
        k["bytes"] += orig
        if fid is not None:
            work_b[idx] += orig
            work_p[idx] += 1
            ft = flow_totals[fid]
            ft["packets"] += 1
            ft["bytes"] += orig

    bins = []
    for i, e in enumerate(edges):
        bins.append({**e,
                     "pcap_bytes_total": tot_b[i], "pcap_packets_total": tot_p[i],
                     "pcap_bytes_workload": work_b[i], "pcap_packets_workload": work_p[i]})
    return {"bins": bins,
            "flow_totals": {k: dict(v) for k, v in flow_totals.items()},
            "kind_totals": {k: dict(v) for k, v in kind_totals.items()}}


def counter_series(rows: list, iface: str, node: str = None) -> list:
    """(epoch, tx_bytes, tx_packets) for one interface, from the raw cumulative table.

    counters.py records cumulative values and explicitly refuses to difference them.
    Differencing lives here, at derivation time, which is also where a later
    missing-data experiment will have to cope with gaps in the same series.

    `node` is optional but should be passed. Interface names are unique in every
    topology used so far (R1-c1, h1-eth0, ...), so filtering on the name alone has
    always worked -- but the table carries a `node` column precisely because names
    live in separate namespaces and need not be unique. Matching on the name alone
    would interleave two namespaces' cumulative counters into one series, and
    differencing that produces arbitrary rates with nothing to flag them.
    """
    out = []
    for r in rows:
        if r["iface"] != iface:
            continue
        if node is not None and r.get("node") not in (None, "", node):
            continue
        out.append((datetime.fromisoformat(r["t_wall_utc"]).timestamp(),
                    int(r["tx_bytes"]), int(r["tx_packets"])))
    out.sort(key=lambda x: x[0])
    return out


def bin_counters(series: list, edges: list) -> list:
    """Difference cumulative tx counters across each bin boundary.

    Counter samples land wherever the sampler actually read them, never exactly on a
    bin edge, so each bin records the ACTUAL sample timestamps used and its rate is
    divided by the real elapsed time between them. Dividing by the nominal delta
    instead would introduce a load-correlated error -- the same reasoning that made
    counters.py record real read times in the first place.
    """
    if not series:
        return [{"counter_bytes": None, "counter_packets": None,
                 "counter_span_s": None, "counter_samples_used": 0} for _ in edges]

    times = [s[0] for s in series]

    def at_or_before(t):
        lo, hi = 0, len(times) - 1
        if times[0] > t:
            return None
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if times[mid] <= t:
                lo = mid
            else:
                hi = mid - 1
        return lo

    out = []
    for e in edges:
        i0, i1 = at_or_before(e["bin_start"]), at_or_before(e["bin_end"])
        if i0 is None or i1 is None or i1 <= i0:
            out.append({"counter_bytes": None, "counter_packets": None,
                        "counter_span_s": None, "counter_samples_used": 0})
            continue
        db, dp = series[i1][1] - series[i0][1], series[i1][2] - series[i0][2]
        if db < 0 or dp < 0:
            # Cumulative counters only go up. A negative delta means the interface was
            # recreated mid-run, or two namespaces' series were interleaved. Either way
            # the arithmetic below is meaningless, so the bin reports no measurement
            # instead of a negative rate, and says why.
            out.append({"counter_bytes": None, "counter_packets": None,
                        "counter_span_s": None, "counter_samples_used": 0,
                        "counter_anomaly": f"negative delta: {db} B, {dp} pkts"})
            continue
        out.append({
            "counter_bytes": db,
            "counter_packets": dp,
            "counter_span_s": round(times[i1] - times[i0], 6),
            # The boundary sample is shared with the neighbouring bin: bin k uses
            # [i0, i1] and bin k+1 uses [i1, i2], so no byte is counted twice but the
            # sample at i1 is counted in both bins' `samples_used`.
            "counter_samples_used": i1 - i0 + 1,
        })
    return out


# --------------------------------------------------------------------------- rate

def rate_bps(byte_count, duration_s):
    """bytes -> bits per second. Returns None rather than 0 when undefined, so that
    'no measurement' stays distinguishable from 'measured zero traffic'."""
    if byte_count is None or not duration_s:
        return None
    return byte_count * 8.0 / duration_s


def utilization(rate, capacity_bps):
    if rate is None or not capacity_bps:
        return None
    return rate / capacity_bps
