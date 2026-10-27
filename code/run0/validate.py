"""Run 0 validation: a plumbing test, not a research-grade rejection gate.

Every check answers "did the machinery work?", never "is the data good?". Thresholds
are deliberately loose. Run 1 is where real rejection criteria live.

Validation reads the ARTIFACTS on disk, never the in-memory state of the run, and
never trusts a process exit code -- we observed Mininet exiting 0 after throwing.
"""

import json
import re
import subprocess
from datetime import datetime
from pathlib import Path

import yaml

import gates
from pcap_reader import iter_packets, read as read_pcap
from tabular import read_table


class Result:
    def __init__(self):
        self.checks = []

    def add(self, name, ok, detail="", status=None):
        # status is "pass", "fail" or "unavailable". Unavailable is never ok: a check
        # that could not be evaluated has not been passed.
        status = status or ("pass" if ok else "fail")
        ok = bool(ok) and status == "pass"
        self.checks.append({"name": name, "ok": ok, "status": status, "detail": str(detail)})
        return ok

    @property
    def passed(self):
        return bool(self.checks) and all(c["ok"] for c in self.checks)

    def counts(self):
        n = {"pass": 0, "fail": 0, "unavailable": 0}
        for c in self.checks:
            n[c.get("status", "pass" if c["ok"] else "fail")] += 1
        return n

    def render(self):
        width = max(len(c["name"]) for c in self.checks) + 2
        lines = ["", "=" * 72, "RUN 0 VALIDATION", "=" * 72]
        for c in self.checks:
            mark = {"pass": "PASS", "fail": "FAIL", "unavailable": "UNAV"}[c["status"]]
            lines.append(f"  [{mark}] {c['name']:<{width}} {c['detail']}")
        lines.append("=" * 72)
        n = self.counts()
        lines.append(f"{len(self.checks)} checks: {n['pass']} pass, {n['fail']} fail, "
                     f"{n['unavailable']} unavailable")
        lines.append(f"RUN 0: {'PASS' if self.passed else 'FAIL'}")
        if not self.passed:
            lines.append("")
            lines.append("Reasons:")
            for c in self.checks:
                if not c["ok"]:
                    lines.append(f"  - {c['name']}: {c['detail']}")
        lines.append("=" * 72)
        return "\n".join(lines)


def _epoch(iso: str) -> float:
    """ISO-8601 wall timestamp -> epoch seconds, to align counters with pcap times."""
    return datetime.fromisoformat(iso).timestamp()


def _tc_number(blob: str, pattern: str):
    """Extract a numeric tc field. tc prints 'delay 10.0ms' and 'rate 20Mbit', so the
    value must be compared numerically rather than by string match."""
    m = re.search(pattern, blob, re.IGNORECASE)
    return float(m.group(1)) if m else None


def _shell(cmd):
    try:
        p = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=20)
        return (p.stdout or "").strip()
    except Exception as exc:                                    # noqa: BLE001
        return f"<error: {exc}>"


def validate(run_dir: Path) -> Result:
    r = Result()
    gates.run_guarded(r, _validate, Path(run_dir))
    return r


def _validate(r: Result, run_dir: Path):
    # ---------- artifacts exist ----------
    r.add("run directory exists", run_dir.is_dir(), str(run_dir))
    man_path = run_dir / "manifest.yaml"
    r.add("manifest.yaml exists", man_path.is_file(), str(man_path))
    r.add("manifest.sha256 exists", (run_dir / "manifest.sha256").is_file())
    r.add("env.json exists", (run_dir / "env.json").is_file())

    if not man_path.is_file():
        return
    gates.manifest_integrity(r, run_dir)
    manifest = yaml.safe_load(man_path.read_text(encoding="utf-8"))
    traffic = manifest.get("traffic", {})
    link = manifest.get("link") or {}
    raw = run_dir / "raw"

    # ---------- measurement window ----------
    # Everything that compares pcap against counters uses this interval on both sides.
    win_open = win_close = None
    wpath = raw / "measurement_window.json"
    if wpath.is_file():
        w = json.loads(wpath.read_text(encoding="utf-8"))
        win_open, win_close = w.get("window_open_epoch"), w.get("window_close_epoch")
        r.add("measurement window recorded",
              win_open is not None and win_close is not None and win_close > win_open,
              f"open={win_open} close={win_close} "
              f"span={round(win_close - win_open, 3) if (win_open and win_close) else None}s")

    # ---------- events ----------
    ev_path = raw / "events.jsonl"
    if r.add("events.jsonl exists", ev_path.is_file(), str(ev_path)):
        events = [json.loads(ln) for ln in ev_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
        types = [e["event"] for e in events]
        r.add("events: run_start present", "run_start" in types, f"events={types}")
        r.add("events: run_end present", "run_end" in types)
        t_runs = [e["t_run_s"] for e in events]
        r.add("events: t_run_s monotonic", t_runs == sorted(t_runs), f"{t_runs}")

    # ---------- capture ----------
    stats_path = raw / "capture_stats.json"
    pcap_dir = raw / "pcap"
    if r.add("capture_stats.json exists", stats_path.is_file()):
        cap_stats = json.loads(stats_path.read_text(encoding="utf-8"))
        # Any tcpdump that had already exited before teardown stopped it is an early
        # exit, whatever its exit code: one whose interface vanished exits 0.
        early = {c["iface"]: c.get("exit_status") for c in cap_stats
                 if c.get("stop_method") == "already-exited"}
        r.add("tcpdump: none terminated unexpectedly", not early,
              f"exited before teardown (iface: exit code): {early}" if early
              else "all ran to SIGTERM")
        gates.capture_drops(r, cap_stats,
                            float((manifest.get("validation") or {})
                                  .get("max_capture_drop_pct", 0.1)))

    pcaps = sorted(pcap_dir.glob("*.pcap")) if pcap_dir.is_dir() else []
    r.add("pcap files exist", len(pcaps) > 0, f"{len(pcaps)} file(s): {[p.name for p in pcaps]}")
    r.add("pcap files non-zero", all(p.stat().st_size > 0 for p in pcaps),
          {p.name: p.stat().st_size for p in pcaps})
    gates.captures_complete(r, pcaps)

    # ---------- traffic actually happened, and is visible as h1 -> h2 UDP ----------
    expect_port = traffic.get("dst_port")
    per_iface = {}
    for p in pcaps:
        # Window-restricted so byte totals cover the same interval as the counters.
        per_iface[p.stem] = read_pcap(p, t_start=win_open, t_end=win_close)
    r.add("pcap parse ok", all(i.get("ok") for i in per_iface.values()),
          {k: v.get("reason", "ok") for k, v in per_iface.items()})

    total_pkts = {k: v.get("packets", 0) for k, v in per_iface.items()}
    r.add("traffic occurred (packets captured)", any(v > 0 for v in total_pkts.values()), total_pkts)

    flow_hits = {}
    for iface, info in per_iface.items():
        hits = {k: v for k, v in (info.get("udp_flows") or {}).items()
                if expect_port is not None and f":{expect_port}/UDP" in k}
        flow_hits[iface] = {k: v["packets"] for k, v in hits.items()}
    ifaces_with_flow = [k for k, v in flow_hits.items() if v]
    r.add(f"h1->h2 UDP flow visible (dst port {expect_port})",
          len(ifaces_with_flow) > 0, flow_hits)
    r.add("flow visible on all 4 interfaces", len(ifaces_with_flow) == len(pcaps),
          f"visible on {len(ifaces_with_flow)}/{len(pcaps)}")

    # ---------- deterministic source port ----------
    want_sport = traffic.get("source_port", 0)
    if want_sport:
        seen = {}
        for iface, info in per_iface.items():
            ports = set()
            for key in (info.get("udp_flows") or {}):
                # key format "src:sport->dst:dport/UDP"
                m = re.match(r"^[\d.]+:(\d+)->[\d.]+:(\d+)/UDP$", key)
                if m and int(m.group(2)) == expect_port:
                    ports.add(int(m.group(1)))
            seen[iface] = sorted(ports)
        ok = bool(seen) and all(v == [want_sport] for v in seen.values())
        r.add(f"source port is the configured {want_sport} on every interface", ok,
              f"observed src ports {seen} (evidence read from the PCAP 5-tuple)")

    # ---------- warm-up packets excluded from the measurement window ----------
    # Checked from actual packet TIMESTAMPS, not inferred from configuration: count
    # the flow over the whole capture and again inside the window, and confirm the
    # difference matches the warm-up load that was genuinely generated.
    warm_s = (manifest.get("run") or {}).get("warmup_s", 0)
    if warm_s and win_open is not None and expect_port:
        def _flow_pkts(info):
            return sum(v["packets"] for k, v in (info.get("udp_flows") or {}).items()
                       if f":{expect_port}/UDP" in k)
        excl = {}
        for p in pcaps:
            whole = read_pcap(p)                       # no window -> entire capture
            windowed = per_iface[p.stem]               # window-restricted
            excl[p.stem] = {"whole_capture": _flow_pkts(whole),
                            "in_window": _flow_pkts(windowed)}
            excl[p.stem]["excluded"] = excl[p.stem]["whole_capture"] - excl[p.stem]["in_window"]
        pps = traffic.get("packets_per_second", 0)
        expected_excluded = int(pps * warm_s)
        # +/-2% covers the sub-second edges of the warm-up boundary.
        ok = bool(excl) and all(
            abs(v["excluded"] - expected_excluded) <= max(2, 0.02 * expected_excluded)
            for v in excl.values())
        r.add(f"warm-up packets excluded from measurement window "
              f"(~{expected_excluded} expected)", ok, excl)
        in_win = {k: v["in_window"] for k, v in excl.items()}
        want_in = traffic.get("intended_packets_total")
        r.add("measurement window contains the intended packet count",
              all(abs(v - want_in) <= max(2, 0.02 * want_in) for v in in_win.values()),
              f"intended {want_in} in-window; observed {in_win}")

    # Monotonicity is checked by MAGNITUDE, not by a zero-inversion rule. The purpose
    # of this check is to catch clock steps and capture corruption, which show up as
    # milliseconds. Two packets timestamped by different CPUs within the same
    # microsecond can invert by ~1 us in the capture ring; that is the resolution
    # limit of the pcap format, not a fault, and netem with fixed delay never
    # reorders. Threshold: 1 ms.
    inv = {k: {"count": v.get("non_monotonic_count"), "max_us": v.get("max_inversion_us")}
           for k, v in per_iface.items()}
    worst_inv_us = max((v["max_us"] or 0) for v in inv.values()) if inv else 0
    r.add("pcap timestamp inversions below 1 ms (clock-step check)",
          worst_inv_us < 1000.0,
          f"worst inversion {worst_inv_us} us :: {inv}")

    # Every packet of the flow, on every interface, must be exactly the predicted wire
    # size. The previous form -- any interface's largest frame equals it -- passed as
    # long as one interface carried one such frame.
    expected_wire = traffic.get("wire_bytes_per_packet")
    flow_sizes = {}
    for p in pcaps:
        seen = {}
        for _ts, orig, frame in iter_packets(p):
            if len(frame) >= 38 and frame[12:14] == b"\x08\x00" and frame[23] == 17:
                ihl = (frame[14] & 0x0F) * 4
                if len(frame) >= 14 + ihl + 4 and \
                        int.from_bytes(frame[14 + ihl + 2:14 + ihl + 4], "big") == expect_port:
                    seen[orig] = seen.get(orig, 0) + 1
        flow_sizes[p.stem] = seen
    r.add("flow packets are exactly the expected wire size on every interface",
          bool(flow_sizes) and expected_wire is not None
          and all(s and set(s) == {expected_wire} for s in flow_sizes.values()),
          f"expected {expected_wire}; observed orig_len histogram per interface {flow_sizes}")

    # ---------- counters ----------
    cpath = raw / "counters_100ms" / "iface_counters_100ms.csv"
    if r.add("counter file exists", cpath.is_file(), str(cpath)):
        rows = read_table(cpath)
        min_samples = manifest.get("validation", {}).get("min_counter_samples", 10)
        r.add("counters contain samples", len(rows) >= min_samples,
              f"{len(rows)} rows (min {min_samples})")
        ts = [float(x["t_run_s"]) for x in rows]
        r.add("counter timestamps monotonic", ts == sorted(ts),
              "non-decreasing" if ts == sorted(ts) else "OUT OF ORDER")
        by_iface = {}
        for row in rows:
            by_iface.setdefault(row["iface"], []).append(row)
        grew = {}
        for iface, rws in by_iface.items():
            first, last = rws[0], rws[-1]
            grew[iface] = {
                "rx_bytes_delta": int(last["rx_bytes"]) - int(first["rx_bytes"]),
                "tx_bytes_delta": int(last["tx_bytes"]) - int(first["tx_bytes"]),
            }
        any_growth = {k: (v["rx_bytes_delta"] > 0 or v["tx_bytes_delta"] > 0) for k, v in grew.items()}
        r.add("counters increased on every interface", all(any_growth.values()), grew)

        # ---------- PCAP vs counters, over the COMMON measurement window ----------
        # pcap sees both directions on an interface, so the counter side must be
        # rx_delta + tx_delta. Comparing a bidirectional capture against one direction
        # is simply the wrong comparison and produces a spurious error.
        # The pcap window is aligned to the ACTUAL counter sample timestamps, not to
        # the nominal window bounds. A counter sample lands up to one sampling
        # interval after window_open, so the nominal window has a lead-in sliver that
        # the counter delta cannot cover -- any packet there appears in the pcap and
        # in no counter difference. Aligning both sides to the same two sample instants
        # removes the mismatch by construction instead of tolerating it.
        if win_open is not None and win_close is not None:
            agree = {}
            for iface in per_iface:
                rws = [x for x in by_iface.get(iface, [])
                       if win_open <= _epoch(x["t_wall_utc"]) <= win_close]
                if len(rws) < 2:
                    agree[iface] = {"status": "insufficient_samples"}
                    continue
                a, b = _epoch(rws[0]["t_wall_utc"]), _epoch(rws[-1]["t_wall_utc"])
                info = read_pcap(pcap_dir / f"{iface}.pcap", t_start=a, t_end=b)
                if not info.get("ok"):
                    agree[iface] = {"status": "pcap_unreadable"}
                    continue
                delta = ((int(rws[-1]["rx_bytes"]) - int(rws[0]["rx_bytes"])) +
                         (int(rws[-1]["tx_bytes"]) - int(rws[0]["tx_bytes"])))
                pcap_b = info["total_orig_bytes"]
                diff = pcap_b - delta
                agree[iface] = {
                    "pcap_orig_bytes": pcap_b, "counter_rx_plus_tx": delta,
                    "diff_bytes": diff,
                    "diff_pct": round(100.0 * diff / delta, 5) if delta else None,
                }
            checked = {k: v for k, v in agree.items() if "diff_pct" in v}
            worst = max((abs(v["diff_pct"]) for v in checked.values()), default=None)
            # 0.5% is the Stage-1 rejection threshold for PCAP/counter disagreement.
            r.add("PCAP vs counters agree within window (<=0.5%)",
                  bool(checked) and worst is not None and worst <= 0.5,
                  f"worst |diff|={worst}% :: {agree}")
            exact = [k for k, v in checked.items() if v["diff_bytes"] == 0]
            r.add("PCAP vs counters byte-exact on all interfaces",
                  len(exact) == len(checked) and bool(checked),
                  f"exact on {len(exact)}/{len(checked)}: {exact}")

        # ---------- utilization, using EXPLICIT capacity metadata ----------
        cap_bps = link.get("capacity_bps")
        if cap_bps:
            util = {}
            spans = []
            for iface, rws_all in by_iface.items():
                rws = [x for x in rws_all
                       if win_open is None or win_open <= _epoch(x["t_wall_utc"]) <= win_close]
                if len(rws) < 2:
                    continue
                span = _epoch(rws[-1]["t_wall_utc"]) - _epoch(rws[0]["t_wall_utc"])
                if span <= 0:
                    continue
                spans.append(span)
                for direction in ("rx_bytes", "tx_bytes"):
                    d = int(rws[-1][direction]) - int(rws[0][direction])
                    util[f"{iface}/{direction[:2]}"] = {
                        "bytes": d,
                        "rate_bps": round(d * 8 / span, 1),
                        "utilization": round((d * 8 / span) / cap_bps, 6),
                    }
            carrying = {k: v for k, v in util.items() if v["utilization"] > 0.01}
            expected_u = link.get("expected_utilization")
            r.add("capacity_bps recorded as explicit metadata", bool(cap_bps), f"{cap_bps} bps")
            if expected_u and carrying and spans:
                # The theoretical figure assumes traffic fills the whole interval, but
                # the measurement window deliberately brackets the traffic (sink bind
                # + quiet period), so it contains idle edges. Comparing raw would
                # always under-read. Scale the expectation by duty cycle instead, which
                # turns a loose +/-10% sanity check into a tight one.
                span = sum(spans) / len(spans)
                duty = float(manifest["run"]["duration_s"]) / span
                expected_u_window = expected_u * duty
                obs = [v["utilization"] for v in carrying.values()]
                ok = all(abs(u - expected_u_window) / expected_u_window <= 0.03 for u in obs)
                r.add("utilization matches expectation scaled to window (+/-3%)", ok,
                      f"theoretical over {manifest['run']['duration_s']}s traffic = "
                      f"{expected_u:.4f}; over the {span:.3f}s measurement window = "
                      f"{expected_u_window:.4f}; observed "
                      f"{ {k: round(v['utilization'], 4) for k, v in carrying.items()} }")
            r.add("utilization computed on flow-carrying directions", bool(carrying),
                  f"{ {k: round(v['rate_bps']) for k, v in carrying.items()} } bps")

    # ---------- TCLink shaping actually installed ----------
    if str(link.get("type", "default")).lower() == "tclink":
        tcpath = raw / "tc_config.json"
        if r.add("tc_config.json exists", tcpath.is_file()):
            tc = json.loads(tcpath.read_text(encoding="utf-8"))
            want_rate_mbit = link.get("bandwidth_mbps")
            want_delay_ms = link.get("delay_ms")
            htb_ok, netem_ok = {}, {}
            for iface, snap in tc.items():
                blob = snap.get("qdisc", "") + " " + snap.get("class", "")
                rate = _tc_number(blob, r"rate\s+([\d.]+)\s*mbit")
                delay = _tc_number(blob, r"delay\s+([\d.]+)\s*ms")
                htb_ok[iface] = {"htb_present": "htb" in blob.lower(),
                                 "rate_mbit": rate,
                                 "ok": "htb" in blob.lower() and rate == float(want_rate_mbit)}
                netem_ok[iface] = {"netem_present": "netem" in blob.lower(),
                                   "delay_ms": delay,
                                   "ok": "netem" in blob.lower() and delay == float(want_delay_ms)}
            r.add(f"HTB rate {want_rate_mbit}Mbit installed on all interfaces",
                  all(v["ok"] for v in htb_ok.values()),
                  {k: v["rate_mbit"] for k, v in htb_ok.items()})
            r.add(f"netem delay {want_delay_ms}ms installed on all interfaces",
                  all(v["ok"] for v in netem_ok.values()),
                  {k: v["delay_ms"] for k, v in netem_ok.items()})

    # ---------- RTT consistent with configured delay ----------
    ppath = raw / "probes" / "ping_summary.json"
    if str(link.get("type", "default")).lower() == "tclink":
        if r.add("ping probe summary exists", ppath.is_file(), str(ppath)):
            ps = json.loads(ppath.read_text(encoding="utf-8"))
            avg = ps.get("rtt_avg_ms")
            exp_rtt = link.get("expected_rtt_ms")
            r.add("ping probe collected samples", (ps.get("samples") or 0) > 0,
                  f"{ps.get('samples')} samples, loss={ps.get('packet_loss_percent')}%")
            if avg is not None and exp_rtt:
                # RTT >= configured floor always (queuing/processing only add delay);
                # allow +20% headroom above the floor.
                ok = exp_rtt * 0.95 <= avg <= exp_rtt * 1.20
                r.add("RTT consistent with configured delay", ok,
                      f"expected ~{exp_rtt}ms (4 x {link.get('delay_ms')}ms: two shaped "
                      f"egress hops each way), measured avg={avg}ms "
                      f"min={ps.get('rtt_min_ms')} max={ps.get('rtt_max_ms')}")

    # ---------- host resource validity ----------
    # Stage 2 A.5 #4: sustained > 70 % or any sample > 90 % invalidates.
    gates.host_cpu(r, raw, win_open, win_close)

    # ---------- offered load ----------
    opath = raw / "offered_load.csv"
    if r.add("offered_load record exists", opath.is_file(), str(opath)):
        orows = read_table(opath)
        r.add("offered_load has rows", len(orows) > 0, f"{len(orows)} rows")

    gpath = raw / "generator_stats.json"
    if r.add("generator_stats.json exists", gpath.is_file()):
        g = json.loads(gpath.read_text(encoding="utf-8"))
        sent = (g.get("sender") or {}).get("actual_packets_sent")
        recvd = (g.get("sink") or {}).get("packets_received")
        r.add("sender reported packets sent", isinstance(sent, int) and sent > 0, f"sent={sent}")
        r.add("sink reported packets received", isinstance(recvd, int) and recvd > 0, f"received={recvd}")
        # An unshaped, uncongested single link loses nothing; any gap is a fault.
        r.add("sink received every packet the sender sent",
              isinstance(sent, int) and sent == recvd, f"sent={sent} received={recvd}")

    # ---------- no residual Mininet state ----------
    # The bracket trick ([m]ininet) stops pgrep matching the `sh -c` wrapper that is
    # running this very command -- its own cmdline would otherwise contain the pattern.
    gates.residual_state(r, "[-_.[:alnum:]]+-eth[0-9]+")


if __name__ == "__main__":
    import sys
    res = validate(Path(sys.argv[1]))
    print(res.render())
    sys.exit(0 if res.passed else 1)
