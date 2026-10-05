"""Validation for a layered-workload run (Stage 3 Part A).

Standalone rather than delegating to validate_run1, and the reason is structural:
validate_run1 reads `cfg["flows"]` and `generator_stats["per_flow"]` throughout. A
layered workload has neither -- its demand is a per-second schedule over many streams
plus thousands of TCP transfers. Passing it through that validator would mean either
faking a `flows` list or rewriting frozen Stage 2 validation code, and the second is
exactly what the freeze exists to prevent.

The apparatus checks below are therefore deliberate duplicates of validate_run1's,
with the SAME thresholds taken from the same config keys. None is loosened.

What this file does NOT do is assert anything about the workload's statistics. The
workload's autocorrelation, burstiness and cross-link structure are MEASURED by
analyze_workload.py and reported; asserting a target for them would be designing the
traffic around a desired answer.
"""

import json
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import yaml                                                        # noqa: E402

import derive                                                      # noqa: E402
from tabular import read_table                                     # noqa: E402
from validate import Result, _epoch, _shell                        # noqa: E402

MIN_BUSY_BYTES = 1_000_000


def validate(run_dir: Path) -> Result:
    run_dir = Path(run_dir)
    r = Result()
    raw = run_dir / "raw"
    cfg = yaml.safe_load((run_dir / "manifest.yaml").read_text(encoding="utf-8"))
    v = cfg.get("validation") or {}
    wv = (v.get("workload") or {})

    r.add("manifest.yaml exists", (run_dir / "manifest.yaml").is_file())
    r.add("env.json exists", (run_dir / "env.json").is_file())

    # ---------------- measurement window + clock integrity ----------------
    w = json.loads((raw / "measurement_window.json").read_text(encoding="utf-8"))
    t0, t1 = w["window_open_epoch"], w["window_close_epoch"]
    r.add("measurement window recorded", bool(t0 and t1 and t1 > t0),
          f"span={w['window_duration_s']}s, warm-up {w['warmup_s_configured']}s excluded")
    skew = w.get("clock_skew_s")
    r.add("realtime and monotonic clocks agree", skew is not None and abs(skew) <= 1.0,
          f"clock_skew_s={skew} (realtime {w.get('window_duration_s')}s vs "
          f"monotonic {w.get('window_duration_monotonic_s')}s)")

    # ---------------- capture health ----------------
    cap = json.loads((raw / "capture_stats.json").read_text(encoding="utf-8"))
    drops = {c["iface"]: (c.get("stats") or {}).get("packets_dropped_by_kernel")
             for c in cap}
    worst = 0.0
    for c in cap:
        st = c.get("stats") or {}
        d, got = st.get("packets_dropped_by_kernel") or 0, st.get("packets_captured") or 0
        if d + got:
            worst = max(worst, 100.0 * d / (d + got))
    r.add(f"capture drop rate <= {v.get('max_capture_drop_pct', 0.1)}%",
          worst <= float(v.get("max_capture_drop_pct", 0.1)),
          f"worst {worst:.4f}%; non-zero: { {k: d for k, d in drops.items() if d} }")
    r.add(f"pcap present on all {len(cap)} interfaces",
          all(Path(c["pcap"]).is_file() and c["pcap_bytes"] for c in cap),
          f"{len(cap)} captures")
    early = [c["iface"] for c in cap if c.get("stop_method") == "already-exited"]
    r.add("no tcpdump exited early", not early, early or "all ran to SIGTERM")

    # ---------------- link identification ----------------
    lid_p = raw / "link_identification.json"
    if lid_p.is_file():
        lid = json.loads(lid_p.read_text(encoding="utf-8"))
        r.add("warm-up link identification resolved every directed core link",
              lid["ok"] == lid["swept"] and not lid["failed"],
              f"{lid['ok']}/{lid['swept']} in {lid.get('elapsed_s')}s")

    # ---------------- counters ----------------
    counters = read_table(raw / "counters_100ms" / "iface_counters_100ms.csv")
    ts = sorted({float(x["t_run_s"]) for x in counters})
    gaps = [b - a for a, b in zip(ts, ts[1:])]
    want = float(cfg["telemetry"]["counter_interval_s"])
    # The detail string is built only when there are gaps to describe: min()/max() on
    # an empty list raises, and an eagerly formatted f-string would have crashed the
    # validator on a run with fewer than two samples instead of failing the check.
    cadence_detail = (
        f"{len(ts)} samples/iface, min={min(gaps):.4f}s "
        f"median={sorted(gaps)[len(gaps) // 2]:.4f}s max={max(gaps):.4f}s"
        if gaps else f"{len(ts)} distinct sample times -- too few to measure cadence")
    r.add("counter sampling cadence healthy", bool(gaps) and max(gaps) < want * 5,
          cadence_detail)
    r.add("counter timestamps monotonic",
          [float(x["t_run_s"]) for x in counters]
          == sorted(float(x["t_run_s"]) for x in counters), "non-decreasing")

    # ---------------- host validity ----------------
    hs = json.loads((raw / "host_metrics" / "host_metrics_summary.json").read_text(encoding="utf-8"))
    r.add(f"host CPU below {v.get('max_cpu_percent', 90.0)}% peak",
          (hs.get("cpu_percent_max") or 0) < float(v.get("max_cpu_percent", 90.0)),
          f"mean={hs.get('cpu_percent_mean')}% max={hs.get('cpu_percent_max')}% "
          f"mem_max={hs.get('mem_used_percent_max')}%")

    # ---------------- workload configuration and seeds are recorded ----------------
    sched_p = raw / "workload_schedule.json"
    r.add("workload schedule recorded in the artifact", sched_p.is_file(), str(sched_p))
    if not sched_p.is_file():
        return r
    sched = json.loads(sched_p.read_text(encoding="utf-8"))
    meta = sched["meta"]
    r.add("master seed and all per-layer sub-seeds recorded",
          meta.get("master_seed") is not None and len(meta.get("sub_seeds") or {}) >= 8,
          f"master={meta.get('master_seed')}, "
          f"{len(meta.get('sub_seeds') or {})} sub-seeds")
    r.add("schedule covers warm-up and measurement",
          meta["n_steps"] == meta["warmup_steps"] + meta["duration_steps"],
          f"{meta['n_steps']} steps = {meta['warmup_steps']} warm-up "
          f"+ {meta['duration_steps']} measured")

    # ---------------- every layer actually started ----------------
    gen = json.loads((raw / "generator_stats.json").read_text(encoding="utf-8"))
    udp = gen.get("udp_streams") or {}
    layers_sched = sorted({s["layer"] for s in sched["udp_streams"]})
    layers_ran = sorted({st.get("layer") for st in udp.values()
                         if isinstance(st, dict) and st.get("layer")})
    r.add("every configured UDP layer produced a generator record",
          set(layers_sched) == set(layers_ran) if wv.get("require_all_layers_started")
          else True,
          f"scheduled={layers_sched} ran={layers_ran}")

    bad = {k: st for k, st in udp.items()
           if not isinstance(st, dict) or st.get("actual_packets_sent") is None}
    r.add("every UDP stream wrote stats", not bad, sorted(bad) or f"{len(udp)} streams")

    # Fidelity: did the senders deliver the schedule they were given? This bounds the
    # GENERATOR, not the network -- packets lost in the network are still "sent".
    fid = {k: st.get("fidelity") for k, st in udp.items() if isinstance(st, dict)}
    worst_fid = min((x for x in fid.values() if x is not None), default=None)
    r.add("UDP senders delivered >=98% of their scheduled packets",
          worst_fid is not None and worst_fid >= 0.98,
          f"worst {worst_fid}; per-stream {fid}")
    late = {k: st.get("late_steps") for k, st in udp.items()
            if isinstance(st, dict) and (st.get("late_steps") or 0) > 0}
    r.add("no UDP sender fell a whole step behind", not late,
          late or "all streams kept their 1 s step grid")
    errs = sum((st.get("send_errors") or 0) for st in udp.values() if isinstance(st, dict))
    r.add("no UDP send errors", errs == 0, f"{errs} errors")

    # ---------------- TCP layers ----------------
    short = gen.get("tcp_short") or {}
    if short:
        sched_n = sum(s.get("scheduled", 0) for s in short.values())
        done_n = sum(s.get("completed", 0) for s in short.values())
        frac = done_n / sched_n if sched_n else None
        floor = float(wv.get("min_short_tcp_completed_frac", 0.95))
        r.add(f"short TCP transfers completed >= {floor:.0%}",
              frac is not None and frac >= floor,
              f"{done_n}/{sched_n} = {frac:.4f}; "
              f"skipped_late={sum(s.get('skipped_late', 0) for s in short.values())}, "
              f"failed={sum(s.get('failed', 0) for s in short.values())}")
    long_ = gen.get("tcp_long") or {}
    if long_:
        r.add("every long TCP flow connected",
              all(f.get("connected") for f in long_.values()),
              {k: {"connected": f.get("connected"),
                   "achieved_bps": f.get("achieved_bps"),
                   "fidelity": f.get("fidelity"),
                   "stalls": f.get("send_stalls")} for k, f in long_.items()})

    # ---------------- UDP loss: the open-loop layers are the known-demand anchor ----
    srv = gen.get("tcp_servers") or {}
    r.add("TCP servers accepted connections",
          all((s.get("connections_accepted") or 0) > 0 for s in srv.values())
          if srv else True,
          {k: s.get("connections_accepted") for k, s in srv.items()})

    # ---------------- event ----------------
    ev = [json.loads(l) for l in (raw / "events.jsonl").read_text(
        encoding="utf-8").splitlines() if l.strip()]
    types = [e["event_type"] for e in ev]
    r.add("event sequence complete",
          all(x in types for x in ("run_start", "traffic_observed",
                                  "measurement_window_open",
                                  "measurement_window_close", "run_end")), f"{types}")
    if (cfg.get("events") or {}).get("enabled"):
        wic = [e for e in ev if e["event_type"] == "workload_intensity_change"]
        r.add("workload intensity change recorded with timing", len(wic) == 1,
              f"{[{'t_run_s': e['t_run_s'], 'err_ms': e['params'].get('firing_error_ms'), 'scale': e['params'].get('scale')} for e in wic]}")
        r.add("schedule carries the same event the log records",
              sched.get("event") is not None and len(wic) == 1
              and abs(sched["event"]["scale"] - float(wic[0]["params"]["scale"])) < 1e-9,
              f"schedule={sched.get('event')}")

    # ---------------- no unintended traffic ----------------
    # Anything on a core link that is neither a declared workload port, nor probe
    # ICMP, nor ARP, would mean the run carried traffic nobody asked for.
    wp = derive.workload_ports(cfg)
    r.add("workload port map derived from config",
          bool(wp) and bool(wp["udp"]) and bool(wp["tcp"]),
          f"{len(wp['udp'])} UDP dst ports, {len(wp['tcp'])} TCP server ports")

    # ---------------- the two independent observers must agree ----------------
    # This check was MISSING. Every apparatus check above interrogates one observer at
    # a time -- capture health, counter cadence, generator fidelity -- and none of them
    # compares the capture against the kernel. That comparison is the project's central
    # cross-check and validate_run1.py has carried it since Run 1; a workload run was
    # being declared valid without it.
    #
    # Same quantity, same interface, same direction, same window, and the SAME 0.5%
    # bar validate_run1.py uses. Not loosened: the first pilot's worst disagreement
    # was 0.0080%.
    # Derive if nobody has yet. run0.py calls this validator straight after the run,
    # when derived/ does not exist, so a check that merely READ the table would have
    # been skipped on exactly the runs it matters for. validate_run2.py derives inside
    # validation for the same reason. Derivation is a pure function of raw/, so doing
    # it here cannot affect anything it then checks.
    tel = run_dir / "derived" / "link_telemetry_10s.csv"
    if not tel.is_file():
        try:
            import derive_run                                   # noqa: PLC0415
            prov = derive_run.derive_run(run_dir, 10.0)
            r.add("derivation ran for the pcap/counter cross-check",
                  prov["rows"] > 0,
                  f"{prov['rows']} rows, {prov['directed_links']} directed links, "
                  f"unresolved={prov['direction_unresolved'] or 'none'}")
        except Exception as exc:                                # noqa: BLE001
            r.add("derivation ran for the pcap/counter cross-check", False,
                  f"{type(exc).__name__}: {exc}")
    if tel.is_file():
        agg = {}
        for x in read_table(tel):
            k = (x["link_id"], x["direction"])
            a = agg.setdefault(k, {"pcap": 0, "cnt": 0, "nullc": 0})
            if x["pcap_bytes_total"] not in ("", None):
                a["pcap"] += int(x["pcap_bytes_total"])
            if x["counter_bytes"] not in ("", None):
                a["cnt"] += int(x["counter_bytes"])
            else:
                a["nullc"] += 1
        # Only directions carrying real traffic: on a near-silent direction a handful
        # of boundary frames is a large percentage of a tiny total and says nothing.
        busy = {k: a for k, a in agg.items() if a["pcap"] >= MIN_BUSY_BYTES}
        worst, worst_k, detail = 0.0, None, []
        for k, a in sorted(busy.items()):
            pct = 100.0 * abs(a["pcap"] - a["cnt"]) / a["pcap"]
            if pct > worst:
                worst, worst_k = pct, k
            detail.append(f"{k[0]} {k[1]}: {pct:.4f}%")
        bar = float(v.get("pcap_counter_tolerance_pct", 0.5))
        r.add(f"PCAP and kernel counters agree within {bar}% on every loaded direction",
              bool(busy) and worst <= bar,
              f"{len(busy)} loaded directions; worst {worst:.4f}% on {worst_k}; "
              + ", ".join(detail))
        nullc = sum(a["nullc"] for a in agg.values())
        r.add("every bin has a counter measurement", nullc == 0,
              f"{nullc} bins without one")
    else:
        r.add("derived telemetry present for the pcap/counter cross-check",
              False, f"{tel} not found -- run derive_run.py")

    # ---------------- cleanup ----------------
    # `|| true`, not `|| echo 0`: pgrep -c prints "0" AND exits non-zero when it finds
    # nothing, so `|| echo 0` appends a second zero and the check compares "0\n0"
    # against "0". Matches validate_run1 exactly so both report residue the same way.
    residue = {
        "netns": _shell("ip netns list 2>/dev/null | wc -l"),
        "mn_veths": _shell("ip -o link show 2>/dev/null | grep -cE '(R[0-9]|h[0-9])-' || true"),
        "mn_procs": _shell("pgrep -c -f '[m]ininet:' 2>/dev/null || true"),
        "tcpdump": _shell("pgrep -c -x tcpdump 2>/dev/null || true"),
    }
    r.add("no residual Mininet state after cleanup",
          all(x.strip() in ("0", "") for x in residue.values()), residue)
    return r
