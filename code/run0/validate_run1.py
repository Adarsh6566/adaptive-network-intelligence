"""Run 1 validation: per-link attribution on the Diamond-plus topology.

The question Run 1 answers is not "did traffic flow" but "did the RIGHT traffic flow
on the RIGHT links, in the amounts arithmetic predicted". So every per-link figure is
derived from captured packets, classified by 5-tuple, and compared against an
expectation declared in configuration BEFORE the run.

Intended workload traffic is separated from probe/ARP/control traffic throughout.
Folding ICMP into a link's "measured rate" would quietly inflate it.
"""

import json
import re
from pathlib import Path

import yaml

from pcap_reader import read as read_pcap
from tabular import read_table
from validate import Result, _epoch, _shell

_FLOWKEY = re.compile(r"^([\d.]+):(\d+)->([\d.]+):(\d+)/UDP$")


def _host_ips(cfg):
    return {al["host"]["node"]: al["host"]["ip"].split("/")[0]
            for al in cfg["access_links"]}


def _flow_key(cfg, f):
    ips = _host_ips(cfg)
    return f"{ips[f['sender']]}:{f['source_port']}->{ips[f['receiver']]}:{f['dst_port']}/UDP"


def validate(run_dir: Path, events_expected: bool = False) -> Result:
    """Validate a Diamond-plus run.

    events_expected=True is for runs with scheduled interventions. It does not
    weaken any threshold; it disables four checks whose PREMISE stops holding once
    the network is deliberately changed mid-run, each of which validate_run2 then
    replaces with an event-aware equivalent:

      1. per-link attribution -- link_expectations is a single static map, and for
         an event run it describes only the pre-event state;
      2. "every sink received every packet sent" -- a link failure blackholes
         traffic until routing converges, so loss is the expected outcome;
      3. warm-up exclusion -- it measures on the flow's expected core link, and for
         A and B that link is the one taken down;
      4. probe 0% loss -- the h1->h3 probe traverses the failed link.

    Default False, so Run 1 and every existing artifact validate exactly as before.
    """
    run_dir = Path(run_dir)
    r = Result()
    raw = run_dir / "raw"

    man_path = run_dir / "manifest.yaml"
    r.add("manifest.yaml exists", man_path.is_file())
    r.add("env.json exists", (run_dir / "env.json").is_file())
    if not man_path.is_file():
        return r
    cfg = yaml.safe_load(man_path.read_text(encoding="utf-8"))
    flows = cfg["flows"]
    link_exp = cfg["link_expectations"]
    v = cfg.get("validation") or {}
    tol_rate = float(v.get("link_rate_tolerance_pct", 2.0))
    tol_pkt = float(v.get("flow_packet_tolerance_pct", 2.0))

    # ---------------- measurement window ----------------
    w = json.loads((raw / "measurement_window.json").read_text(encoding="utf-8"))
    win_open, win_close = w["window_open_epoch"], w["window_close_epoch"]
    r.add("measurement window recorded",
          win_open and win_close and win_close > win_open,
          f"span={w['window_duration_s']}s, warm-up {w['warmup_s_configured']}s excluded")

    # ---------------- events ----------------
    ev = [json.loads(l) for l in (raw / "events.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    types = [e["event"] for e in ev]
    r.add("event sequence complete",
          all(x in types for x in ("run_start", "warm_up_start", "warm_up_end",
                                   "measurement_window_open", "measurement_window_close",
                                   "run_end")),
          f"{types}")

    # ---------------- capture health ----------------
    cap_stats = json.loads((raw / "capture_stats.json").read_text(encoding="utf-8"))
    drops = {c["iface"]: (c.get("stats") or {}).get("packets_dropped_by_kernel")
             for c in cap_stats}
    caught = {c["iface"]: (c.get("stats") or {}).get("packets_captured") or 0
              for c in cap_stats}
    max_drop_pct = 0.0
    for iface, d in drops.items():
        tot = (d or 0) + caught.get(iface, 0)
        if tot:
            max_drop_pct = max(max_drop_pct, 100.0 * (d or 0) / tot)
    r.add(f"capture drop rate <= {v.get('max_capture_drop_pct', 0.1)}%",
          max_drop_pct <= float(v.get("max_capture_drop_pct", 0.1)),
          f"worst {max_drop_pct:.4f}%; per-iface drops {drops}")
    early = [c["iface"] for c in cap_stats if c.get("stop_method") == "already-exited"]
    r.add("no tcpdump exited early", not early, early or "all ran to SIGTERM")
    r.add(f"pcap present on all {len(cap_stats)} interfaces",
          all(Path(c["pcap"]).is_file() and c["pcap_bytes"] for c in cap_stats),
          f"{len(cap_stats)} captures")

    # ---------------- link identification (warm-up ARP sweep) ----------------
    # Checked here so a failed sweep is caught at run time rather than surfacing
    # much later as an underivable direction. Guarded on the file so that artifacts
    # produced before the sweep existed still validate.
    lid_path = raw / "link_identification.json"
    if lid_path.is_file():
        lid = json.loads(lid_path.read_text(encoding="utf-8"))
        r.add("warm-up link identification resolved every directed core link",
              lid["ok"] == lid["swept"] and not lid["failed"],
              f"{lid['ok']}/{lid['swept']} resolved a peer MAC"
              + (f"; failed {[x['iface'] for x in lid['failed']]}" if lid["failed"] else ""))
        # The sweep must not consume the warm-up. A sequential version once took
        # 12.5 s of a 5 s warm-up, delaying the measurement window and putting every
        # per-link rate ~50% low. The budget is now a validated property, not a hope.
        budget = 0.5 * float(lid.get("warmup_s") or 0)
        r.add("link identification fits inside the warm-up budget",
              lid.get("elapsed_s") is not None and lid["elapsed_s"] <= budget,
              f"took {lid.get('elapsed_s')}s of a {lid.get('warmup_s')}s warm-up "
              f"(budget {budget:.1f}s)")

    # ---------------- generator health ----------------
    gen = json.loads((raw / "generator_stats.json").read_text(encoding="utf-8"))
    per_flow = gen["per_flow"]
    sent = {k: v_["sender"].get("actual_packets_sent") for k, v_ in per_flow.items()}
    recvd = {k: v_["sink"].get("packets_received") for k, v_ in per_flow.items()}
    errs = {k: v_["sender"].get("send_errors") for k, v_ in per_flow.items()}
    r.add("all flows started and sent packets",
          len(per_flow) == len(flows) and all((s or 0) > 0 for s in sent.values()),
          f"sent={sent}")
    r.add("no sender errors", all((e or 0) == 0 for e in errs.values()), f"{errs}")
    if events_expected:
        # A link failure blackholes traffic until routing converges, so loss is the
        # expected outcome, not a fault. It is bounded here and characterised
        # precisely against the recorded convergence delay in validate_run2.
        lost = {k: (sent[k] or 0) - (recvd[k] or 0) for k in sent}
        cap = int(((cfg.get("validation") or {}).get("event") or {})
                  .get("max_expected_outage_packets", 3000))
        r.add(f"packet loss confined to the intervention (<= {cap} per flow)",
              all(0 <= x <= cap for x in lost.values()),
              f"lost={lost} of sent={sent}; an outage is expected between "
              f"link_failure and routing_change")
    else:
        r.add("every sink received every packet sent",
              all(sent[k] == recvd[k] for k in sent), f"sent={sent} received={recvd}")
    ach = {k: v_["sender"].get("achieved_pps") for k, v_ in per_flow.items()}
    want_pps = {f["id"]: f["packets_per_second"] for f in flows}
    r.add("achieved packet rates match intent",
          all(abs(ach[k] - want_pps[k]) / want_pps[k] <= 0.01 for k in ach),
          f"intended={want_pps} achieved={ach}")

    # ---------------- deterministic source ports ----------------
    ports = {k: v_["sender"].get("src_port_actual") for k, v_ in per_flow.items()}
    want_ports = {f["id"]: f["source_port"] for f in flows}
    r.add("deterministic source ports bound as configured",
          ports == want_ports, f"configured={want_ports} bound={ports}")
    r.add("source ports are distinct across flows",
          len(set(ports.values())) == len(ports), f"{ports}")

    # ---------------- per-link attribution (the point of Run 1) ----------------
    pcap_dir = raw / "pcap"
    keys = {f["id"]: _flow_key(cfg, f) for f in flows}
    span = None
    counters = read_table(raw / "counters_100ms" / "iface_counters_100ms.csv")

    # ---------------- realtime vs monotonic across the window ----------------
    #
    # The window's endpoints are CLOCK_REALTIME because pcap timestamps are; its
    # duration is governed by CLOCK_MONOTONIC because the phase waits are. If
    # realtime steps -- host suspend, NTP correction -- the two stop describing the
    # same interval and every bin boundary derived from the window becomes fiction.
    #
    # This is not hypothetical. A Run 2 attempt recorded a 10,016 s window holding
    # 303 s of traffic after the host slept mid-run, and every check in this file
    # passed: "window recorded" only asks close > open, and "counters monotonic"
    # tests t_run_s, which is monotonic by construction and therefore blind to it.
    #
    # Detected two independent ways so that artifacts written before the window
    # JSON carried a monotonic twin are still checkable.
    skew = w.get("clock_skew_s")
    step_detail = []
    by_if_seq = {}
    for row in counters:
        by_if_seq.setdefault(row["iface"], []).append(row)
    probe_if = next(iter(by_if_seq), None)
    if probe_if:
        seq = by_if_seq[probe_if]
        prev = None
        for row in seq:
            wall = _epoch(row["t_wall_utc"])
            mono = float(row["t_run_s"])
            if prev is not None:
                dw, dm = wall - prev[0], mono - prev[1]
                if abs(dw - dm) > 1.0:
                    step_detail.append(f"t_run={mono:.3f}s: realtime +{dw:.1f}s "
                                       f"while monotonic +{dm:.3f}s")
            prev = (wall, mono)
    r.add("realtime and monotonic clocks agree across the run",
          (skew is None or abs(skew) <= 1.0) and not step_detail,
          f"window skew={skew}s; " + ("no steps detected" if not step_detail
                                      else f"STEPS: {step_detail[:3]} -- realtime "
                                           f"stepped during the run, so pcap and "
                                           f"counter timestamps are not a consistent "
                                           f"time base. This run is not repairable."))
    by_iface = {}
    for row in counters:
        by_iface.setdefault(row["iface"], []).append(row)

    link_measured = {}
    # Skipped for event runs: whole-window per-link totals average across a
    # deliberate transition and describe neither state. validate_run2 measures the
    # pre-event and post-event steady states separately instead.
    for cl in ([] if events_expected else cfg["core_links"]):
        iface = cl["a"]["intf"]
        rws = [x for x in by_iface.get(iface, [])
               if win_open <= _epoch(x["t_wall_utc"]) <= win_close]
        if len(rws) < 2:
            continue
        a, b = _epoch(rws[0]["t_wall_utc"]), _epoch(rws[-1]["t_wall_utc"])
        span = b - a
        info = read_pcap(pcap_dir / f"{iface}.pcap", t_start=a, t_end=b)
        udp = info.get("udp_flows") or {}
        present, wl_pkts, wl_bytes = [], 0, 0
        for fid, key in keys.items():
            e = udp.get(key)
            if e and e["packets"] > 0:
                present.append(fid)
                wl_pkts += e["packets"]
                wl_bytes += e["orig_bytes"]
        link_measured[cl["id"]] = {
            "iface": iface,
            "capacity_bps": int(float(cl["bandwidth_mbps"]) * 1_000_000),
            "flows_present": sorted(present),
            "workload_packets": wl_pkts,
            "workload_wire_bytes": wl_bytes,
            "workload_rate_bps": round(wl_bytes * 8 / span, 1) if span else None,
            "other_packets": info["packets"] - wl_pkts,
            "other_wire_bytes": info["total_orig_bytes"] - wl_bytes,
            "per_flow": {fid: udp.get(k, {"packets": 0, "orig_bytes": 0})
                         for fid, k in keys.items()},
        }

    # composition: which flows appear on which link
    if not events_expected:
        want_comp = {lid: sorted(e["flows"]) for lid, e in link_exp.items()}
        got_comp = {lid: m["flows_present"] for lid, m in link_measured.items()}
        r.add("per-link flow composition matches the declared expectation",
              got_comp == want_comp,
              f"expected {want_comp}; measured {got_comp}")

        for lid in ("c1", "c2", "c4"):
            m, e = link_measured.get(lid), link_exp.get(lid)
            if not m or not e:
                continue
            exp_rate = e["intended_wire_bps"] * (cfg["run"]["duration_s"] / span)
            err = abs(m["workload_rate_bps"] - exp_rate) / exp_rate * 100
            exp_pkts = e["intended_packets_total"]
            perr = abs(m["workload_packets"] - exp_pkts) / exp_pkts * 100
            r.add(f"{lid} = {'+'.join(e['flows'])}: rate within {tol_rate}% of theory",
                  err <= tol_rate,
                  f"expected {exp_rate/1e6:.4f} Mbps (scaled to {span:.1f}s window), "
                  f"measured {m['workload_rate_bps']/1e6:.4f} Mbps, err {err:.3f}%; "
                  f"utilization {m['workload_rate_bps']/m['capacity_bps']:.4f} "
                  f"vs {e['expected_utilization']:.4f} nominal")
            r.add(f"{lid} packet count within {tol_pkt}% of theory",
                  perr <= tol_pkt,
                  f"expected {exp_pkts}, measured {m['workload_packets']}, err {perr:.3f}%")

        quiet_links = [lid for lid in ("c3", "c5", "c6") if lid in link_measured]
        quiet_ok = all(not link_measured[lid]["flows_present"] for lid in quiet_links)
        r.add("c3/c5/c6 carry no calibration workload", quiet_ok,
              {lid: {"workload_flows": link_measured[lid]["flows_present"],
                     "other_packets": link_measured[lid]["other_packets"]}
               for lid in quiet_links})

        r.add("c4 capacity is 10 Mbps",
              link_measured.get("c4", {}).get("capacity_bps") == 10_000_000,
              f"{link_measured.get('c4', {}).get('capacity_bps')} bps")

    # ---------------- PCAP vs counters over the common window ----------------
    agree = {}
    for cl in cfg["core_links"]:
        for side in ("a", "b"):
            iface = cl[side]["intf"]
            rws = [x for x in by_iface.get(iface, [])
                   if win_open <= _epoch(x["t_wall_utc"]) <= win_close]
            if len(rws) < 2:
                continue
            a, b = _epoch(rws[0]["t_wall_utc"]), _epoch(rws[-1]["t_wall_utc"])
            info = read_pcap(pcap_dir / f"{iface}.pcap", t_start=a, t_end=b)
            delta = ((int(rws[-1]["rx_bytes"]) - int(rws[0]["rx_bytes"])) +
                     (int(rws[-1]["tx_bytes"]) - int(rws[0]["tx_bytes"])))
            agree[iface] = {"diff_bytes": info["total_orig_bytes"] - delta,
                            "pcap_bytes": info["total_orig_bytes"],
                            "counter_bytes": delta}
    # Two INDEPENDENT observers sample the same moving quantity: the kernel counter
    # increment and the libpcap timestamp for a packet are not atomic with respect to
    # each other. At 750 pps a packet crosses c1 every 1.33 ms, so at any instant 0-2
    # packets sit between "counted" and "captured". Measured directly: the cumulative
    # difference oscillates 0 / -1042 / -2084 throughout a run and returns to exactly
    # 0 over the whole capture, with zero drops and zero errors. Whether a window
    # boundary happens to land on a moment of zero skew is luck.
    #
    # So the gate is the project's existing Stage-1 rule (<=0.5%) plus a bound on the
    # skew in PACKETS. Byte-exactness is reported as an observed statistic; requiring
    # it would over-specify beyond what non-atomic observers can guarantee.
    worst_pct = max((abs(d["diff_bytes"]) / d["counter_bytes"] * 100
                     for d in agree.values() if d["counter_bytes"]), default=0.0)
    wire = flows[0]["wire_bytes_per_packet"]
    worst_pkts = max((abs(d["diff_bytes"]) for d in agree.values()), default=0) / wire
    exact = sum(1 for d in agree.values() if d["diff_bytes"] == 0)
    r.add("PCAP vs counters agree within 0.5% on all core interfaces",
          worst_pct <= 0.5,
          f"worst {worst_pct:.5f}%; byte-exact on {exact}/{len(agree)}; "
          f"non-zero: { {k: d['diff_bytes'] for k, d in agree.items() if d['diff_bytes']} }")
    r.add("PCAP/counter skew bounded at <=3 packets per interface",
          worst_pkts <= 3.0,
          f"worst skew {worst_pkts:.2f} packets ({wire} B each) -- "
          f"sub-sampling-interval observer skew, self-correcting to 0 over the run")

    # ---------------- warm-up exclusion ----------------
    excl = {}
    for f in flows:
        iface = None
        for cl in cfg["core_links"]:
            if cl["id"] in (f.get("expected_core_links") or []):
                iface = cl["a"]["intf"]
                break
        if not iface:
            continue
        whole = read_pcap(pcap_dir / f"{iface}.pcap")
        inwin = read_pcap(pcap_dir / f"{iface}.pcap", t_start=win_open, t_end=win_close)
        k = keys[f["id"]]
        wp = (whole.get("udp_flows") or {}).get(k, {}).get("packets", 0)
        ip_ = (inwin.get("udp_flows") or {}).get(k, {}).get("packets", 0)
        excl[f["id"]] = {"whole_capture": wp, "in_window": ip_, "excluded": wp - ip_,
                         "expected_excluded": f["intended_packets_warmup"]}
    if not events_expected:
        ok = all(abs(x["excluded"] - x["expected_excluded"]) <=
                 max(5, 0.02 * x["expected_excluded"]) for x in excl.values())
        r.add("warm-up packets excluded from the measurement window", ok, excl)
    else:
        # This measures on the flow's expected core link, and for A and B that is
        # the link taken down -- so post-event packets are absent from it for a
        # reason that has nothing to do with warm-up. validate_run2 repeats the
        # check on the SENDER's access interface, which routing never touches.
        r.add("warm-up exclusion deferred to the event validator", True,
              "measured on access interfaces there, since c1 is removed mid-run")

    # ---------------- counter cadence ----------------
    ts = sorted({float(x["t_run_s"]) for x in counters})
    gaps = [b - a for a, b in zip(ts, ts[1:])]
    want_int = float(cfg["telemetry"]["counter_interval_s"])
    r.add("counter sampling cadence healthy",
          bool(gaps) and max(gaps) < want_int * 3,
          f"{len(ts)} samples/iface, min={min(gaps):.4f}s "
          f"median={sorted(gaps)[len(gaps)//2]:.4f}s max={max(gaps):.4f}s")
    r.add("counter timestamps monotonic",
          [float(x["t_run_s"]) for x in counters] ==
          sorted(float(x["t_run_s"]) for x in counters), "non-decreasing")
    resets = [iface for iface, rws in by_iface.items()
              if any(int(rws[i + 1]["tx_bytes"]) < int(rws[i]["tx_bytes"])
                     for i in range(len(rws) - 1))]
    r.add("no counter resets or wraps", not resets, resets or "all monotonic")

    # ---------------- probes ----------------
    ps = json.loads((raw / "probes" / "ping_summary.json").read_text(encoding="utf-8"))
    ps_detail = {k: f"n={x.get('samples')} min={x.get('rtt_min_ms')} "
                    f"avg={x.get('rtt_avg_ms')} loss={x.get('packet_loss_percent')}%"
                 for k, x in ps.items()}
    if events_expected:
        # The h1->h3 probe crosses the failed link, so it loses echoes during the
        # outage. What must still hold is that probing kept working: samples were
        # collected and the loss is partial, not total.
        r.add("probes kept collecting through the intervention",
              all((x.get("samples") or 0) > 0 and
                  (x.get("packet_loss_percent") or 0) < 100 for x in ps.values()),
              ps_detail)
    else:
        r.add("probes collected samples with 0% loss",
              all((x.get("samples") or 0) > 0 and x.get("packet_loss_percent") == 0
                  for x in ps.values()), ps_detail)

    # ---------------- resources ----------------
    hs = json.loads((raw / "host_metrics" / "host_metrics_summary.json").read_text(encoding="utf-8"))
    r.add(f"host CPU below {v.get('max_cpu_percent', 90.0)}% peak",
          (hs.get("cpu_percent_max") or 0) < float(v.get("max_cpu_percent", 90.0)),
          f"mean={hs.get('cpu_percent_mean')}% max={hs.get('cpu_percent_max')}% "
          f"mem_max={hs.get('mem_used_percent_max')}%")

    residue = {
        "netns": _shell("ip netns list 2>/dev/null | wc -l"),
        "mn_veths": _shell("ip -o link show 2>/dev/null | grep -cE '(R[0-9]|h[0-9])-' || true"),
        "mn_procs": _shell("pgrep -c -f '[m]ininet:' 2>/dev/null || true"),
        "tcpdump": _shell("pgrep -c -x tcpdump 2>/dev/null || true"),
    }
    r.add("no residual Mininet state after cleanup",
          all((x or "0").strip() in ("0", "") for x in residue.values()), residue)

    (run_dir / "link_attribution.json").write_text(
        json.dumps({"window_span_s": span, "expected": link_exp,
                    "measured": link_measured}, indent=2), encoding="utf-8")
    return r
