"""Validation for the Part B derivation pipeline.

Two sections, both using the project's existing Result convention rather than a test
framework the repository does not have:

  1. UNIT CHECKS on synthetic data whose answer is known by construction -- a pcap
     written by this file, with chosen lengths and chosen timestamps. These fail
     loudly if binning, byte accounting, rate or utilization is wrong, without any
     dependence on a 300 MB artifact.

  2. KNOWN-ANSWER CHECKS against Run 1, comparing the independently derived result
     with (a) theory, (b) the existing validator's link_attribution.json, and
     (c) the kernel counters.

Usage:
    python3 code/run0/validate_derived.py --run experiments/runs/<run_id> [--delta 10]
"""

import argparse
import json
import struct
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import yaml                                                        # noqa: E402

import derive                                                      # noqa: E402
from tabular import read_table                                     # noqa: E402
from validate import Result                                        # noqa: E402

OWN = bytes.fromhex("aaaaaaaaaa01")
PEER = bytes.fromhex("bbbbbbbbbb02")
OWN_MAC = "aa:aa:aa:aa:aa:01"


# --------------------------------------------------------------- synthetic fixture

def _frame(src: bytes, sp: int, dp: int) -> bytes:
    """Minimal Ethernet/IPv4/UDP frame, 42 bytes -- enough for 5-tuple extraction."""
    eth = PEER + src + struct.pack(">H", 0x0800)
    ip = bytes([0x45, 0, 0, 0, 0, 0, 0, 0, 64, 17, 0, 0]) + \
        bytes([10, 0, 1, 1]) + bytes([10, 0, 3, 1])
    udp = struct.pack(">HHHH", sp, dp, 8, 0)
    return eth + ip + udp


def _write_pcap(path: Path, records: list):
    """records: (ts_epoch, orig_len, frame_bytes). orig_len is set INDEPENDENTLY of
    len(frame) on purpose -- that is exactly the snaplen-truncation case, and byte
    accounting must follow orig_len."""
    with path.open("wb") as fh:
        fh.write(struct.pack("<IHHiIII", 0xA1B2C3D4, 2, 4, 0, 0, 96, 1))
        for ts, orig, frame in records:
            sec = int(ts)
            usec = int(round((ts - sec) * 1e6))
            fh.write(struct.pack("<IIII", sec, usec, len(frame), orig))
            fh.write(frame)


def unit_checks(r: Result):
    t0 = 1_000_000.0
    delta = 10.0

    # ---------------- bin edges ----------------
    edges = derive.bin_edges(t0, t0 + 25.0, delta)
    r.add("bin_edges: 25 s / 10 s -> 3 bins, last one partial",
          len(edges) == 3 and edges[-1]["duration_s"] == 5.0,
          f"durations={[e['duration_s'] for e in edges]}")
    r.add("bin_edges: bins are contiguous and non-overlapping",
          all(edges[i]["bin_end"] == edges[i + 1]["bin_start"] for i in range(len(edges) - 1)),
          "end[i] == start[i+1]")

    # ---------------- rate and utilization ----------------
    r.add("rate: 1042 B over 10 s = 833.6 bps",
          derive.rate_bps(1042, 10.0) == 833.6, f"{derive.rate_bps(1042, 10.0)}")
    r.add("rate: 781500 B/s over 10 s = 6.252 Mbps",
          abs(derive.rate_bps(7_815_000, 10.0) - 6_252_000.0) < 1e-6,
          f"{derive.rate_bps(7_815_000, 10.0)}")
    r.add("utilization: 6.252 Mbps / 20 Mbps = 0.3126",
          abs(derive.utilization(6_252_000.0, 20_000_000) - 0.3126) < 1e-12,
          f"{derive.utilization(6_252_000.0, 20_000_000)}")
    r.add("utilization: 3.126 Mbps / 10 Mbps = 0.3126 (capacity actually used)",
          abs(derive.utilization(3_126_000.0, 10_000_000) - 0.3126) < 1e-12,
          "a hardcoded 20 Mbps would give 0.1563")
    r.add("rate: undefined stays None, never 0",
          derive.rate_bps(None, 10.0) is None and derive.rate_bps(100, 0) is None,
          "None distinguishes 'no measurement' from 'measured zero'")

    # ---------------- byte accounting and binning ----------------
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "synthetic.pcap"
        _write_pcap(p, [
            (t0 + 1.0, 1042, _frame(OWN, 5101, 5001)),    # bin 0, egress, workload
            (t0 + 2.0, 1042, _frame(OWN, 5101, 5001)),    # bin 0, egress, workload
            (t0 + 3.0, 1042, _frame(PEER, 5101, 5001)),   # bin 0, INGRESS -> excluded
            (t0 + 4.0, 98, _frame(OWN, 9999, 9999)),      # bin 0, egress, non-workload
            (t0 + 11.0, 1042, _frame(OWN, 5101, 5001)),   # bin 1
            # bin 2 (t0+20 .. t0+30) deliberately left with no packets at all
        ])
        keys = {"A": ("10.0.1.1", 5101, "10.0.3.1", 5001)}
        edges3 = derive.bin_edges(t0, t0 + 30.0, delta)
        got = derive.bin_pcap_egress(p, OWN_MAC, edges3, keys)
        b = got["bins"]

        r.add("bytes: orig_len is used, not captured length",
              b[0]["pcap_bytes_total"] == 1042 + 1042 + 98,
              f"bin0 total={b[0]['pcap_bytes_total']} (frames are 42 B on disk)")
        r.add("direction: ingress frames excluded by source MAC",
              b[0]["pcap_packets_total"] == 3,
              "4 frames in bin 0, one of them ingress")
        r.add("workload separated from control traffic",
              b[0]["pcap_bytes_workload"] == 2084 and b[0]["pcap_packets_workload"] == 2,
              f"workload={b[0]['pcap_bytes_workload']} of total={b[0]['pcap_bytes_total']}")
        r.add("binning: timestamps land in the correct bin",
              b[1]["pcap_packets_total"] == 1 and b[1]["pcap_bytes_total"] == 1042,
              "t0+11 s -> bin 1")
        r.add("empty bin is an explicit measured zero, not a gap",
              b[2]["pcap_packets_total"] == 0 and b[2]["pcap_bytes_total"] == 0 and
              derive.rate_bps(b[2]["pcap_bytes_total"], b[2]["duration_s"]) == 0.0,
              "no packets -> 0 bytes -> rate 0.0; the bin still exists as a row")

    # ---------------- capacity comes from config ----------------
    cfg = {"core_links": [{"id": "c4",
                           "a": {"node": "R3", "intf": "R3-c4", "ip": "10.100.4.1/30"},
                           "b": {"node": "R4", "intf": "R4-c4", "ip": "10.100.4.2/30"},
                           "bandwidth_mbps": 10, "role": "bottleneck"}]}
    dirs = derive.directed_interfaces(cfg)
    r.add("capacity is read from configuration",
          all(d["capacity_bps"] == 10_000_000 for d in dirs),
          f"{[d['capacity_bps'] for d in dirs]}")
    r.add("direction: one core link yields two directed records",
          len(dirs) == 2 and {d["direction"] for d in dirs} == {"R3->R4", "R4->R3"},
          f"{[d['direction'] for d in dirs]}")
    r.add("direction: each direction is measured at its own egress interface",
          {d["direction"]: d["egress_iface"] for d in dirs} ==
          {"R3->R4": "R3-c4", "R4->R3": "R4-c4"},
          "egress interface, not the peer's")


# --------------------------------------------------------------- run 1 known answer

def run1_checks(r: Result, run_dir: Path, delta: float):
    run_dir = Path(run_dir)
    cfg = yaml.safe_load((run_dir / "manifest.yaml").read_text(encoding="utf-8"))
    table = run_dir / "derived" / f"link_telemetry_{int(delta)}s.csv"
    r.add("derived table exists", table.is_file(), str(table))
    if not table.is_file():
        return
    rows = read_table(table)
    prov = json.loads((run_dir / "derived" / "derivation.json").read_text(encoding="utf-8"))

    unres = {u["iface"] for u in prov.get("direction_unresolved", [])}
    link_id_cfg = ((cfg.get("probes") or {}).get("link_identification") or {})
    swept = bool(link_id_cfg.get("enabled")) and bool(cfg.get("core_links"))

    if swept:
        # The warm-up sweep guarantees ARP on both ends of every core link, so an
        # unresolved direction is now a real failure rather than a known limitation.
        r.add("every directed core link resolved its direction from ARP",
              not unres,
              "all 12 resolved via the warm-up link-identification sweep" if not unres
              else f"UNRESOLVED despite the sweep: {sorted(unres)}")
        lid = run_dir / "raw" / "link_identification.json"
        if lid.is_file():
            sweep = json.loads(lid.read_text(encoding="utf-8"))
            r.add("warm-up link-identification sweep resolved every peer MAC",
                  sweep["ok"] == sweep["swept"] and not sweep["failed"],
                  f"{sweep['ok']}/{sweep['swept']} directed links; "
                  f"failed={[x['iface'] for x in sweep['failed']]}")
    else:
        # Pre-sweep artifacts: ARP was incidental, so only the links that actually
        # carried traffic can be resolved. Recorded, not silently tolerated.
        loaded = {lid for lid, e in cfg["link_expectations"].items() if e["flows"]}
        loaded_ifaces = {d["egress_iface"] for d in derive.directed_interfaces(cfg)
                         if d["link_id"] in loaded}
        r.add("direction resolved from ARP on every LOADED interface",
              not (loaded_ifaces & unres),
              f"unresolved on {sorted(unres)} (silent links, no ARP in capture; "
              f"this run predates the warm-up sweep)" if unres else "all resolved")
        r.add("unresolved directions are reported, not guessed",
              all(u["arp_ips_seen"] == [] for u in prov.get("direction_unresolved", [])),
              f"{len(unres)} interfaces carry no ARP at all; PCAP columns left empty")
    r.add("every configured directed link is present",
          len({x["direction"] + x["link_id"] for x in rows}) == prov["directed_links"],
          f"{prov['directed_links']} directed links")

    # ---------------- schema invariants ----------------
    bad = [x for x in rows if x["pcap_bytes_total"] not in ("", None)
           and int(x["pcap_bytes_total"]) < int(x["pcap_bytes_workload"])]
    r.add("workload bytes never exceed total bytes on any row",
          not bad, f"{len(bad)} violations" if bad else
          "control traffic is additive on top of workload, never netted out")

    per_dir = {}
    for x in rows:
        per_dir.setdefault((x["link_id"], x["direction"]), []).append(x)
    # AT MOST one incomplete bin, and if there is one it is the last. The earlier
    # form asserted EXACTLY one and would have failed a window that happened to be an
    # exact multiple of the aggregation interval -- correct data rejected for being
    # tidy. Still no weaker about what matters: an incomplete bin anywhere other than
    # the end, or more than one, remains a failure.
    def _flags(vs):
        return [int(v["bin_complete"])
                for v in sorted(vs, key=lambda y: int(y["bin_index"]))]

    partial_ok = all(f[:-1] == [1] * (len(f) - 1) and f[-1] in (0, 1)
                     for f in (_flags(vs) for vs in per_dir.values()))
    n_partial = sorted({sum(1 for x in _flags(vs) if not x) for vs in per_dir.values()})
    r.add("at most one incomplete bin per direction, and only as the last bin",
          partial_ok,
          f"{len(next(iter(per_dir.values())))} bins per direction, "
          f"{n_partial} incomplete per direction")

    link_exp = cfg["link_expectations"]
    tol = float((cfg.get("validation") or {}).get("link_rate_tolerance_pct", 2.0))

    # Aggregate the independently derived bins back to whole-window totals.
    def _i(v):
        """Empty means 'not measured' -- an unresolved direction, not a zero."""
        return None if v in ("", None) else int(v)

    agg = {}
    for x in rows:
        k = (x["link_id"], x["direction"])
        a = agg.setdefault(k, {"pcap_b": 0, "pcap_w": 0, "cnt_b": 0, "span": 0.0,
                               "cap": int(x["capacity_bps"]), "pkts": 0,
                               "pcap_measured": False})
        for src, dst in (("pcap_bytes_total", "pcap_b"), ("pcap_bytes_workload", "pcap_w"),
                         ("pcap_packets_workload", "pkts"), ("counter_bytes", "cnt_b")):
            v = _i(x[src])
            if v is not None:
                a[dst] += v
                if src.startswith("pcap"):
                    a["pcap_measured"] = True
        a["span"] += float(x["delta_s"])

    loaded = {"c1": "R1->R2", "c2": "R2->R4", "c4": "R3->R4"}
    for link_id, direction in loaded.items():
        a = agg[(link_id, direction)]
        exp_bps = link_exp[link_id]["intended_wire_bps"]
        cap = a["cap"]
        meas_bps = a["pcap_w"] * 8.0 / a["span"]
        err = abs(meas_bps - exp_bps) / exp_bps * 100.0
        util = meas_bps / cap

        # Two comparisons, because they answer different questions.
        #
        # NOMINAL theory assumes traffic fills the whole window. It does not: the
        # window spans ~303 s and contains 300 s of generated traffic, so ~1% of
        # the deficit is duty cycle, not measurement error. Reporting only this
        # number would overstate the error tenfold.
        #
        # SCALED theory divides out that duty cycle and is what isolates actual
        # measurement error. Neither figure is a correction applied to the data --
        # the measured bytes are untouched; only the expectation changes.
        exp_scaled = exp_bps * (cfg["run"]["duration_s"] / a["span"])
        err_scaled = abs(meas_bps - exp_scaled) / exp_scaled * 100.0

        r.add(f"{link_id} {direction}: workload rate within {tol}% of theory",
              err <= tol,
              f"nominal {exp_bps/1e6:.4f} Mbps, derived {meas_bps/1e6:.4f} Mbps, "
              f"err {err:.3f}%; utilization {util:.4f} vs {exp_bps/cap:.4f} nominal")
        r.add(f"{link_id} {direction}: within {tol}% of duty-cycle-scaled theory",
              err_scaled <= tol,
              f"scaled {exp_scaled/1e6:.4f} Mbps ({cfg['run']['duration_s']}s traffic "
              f"in a {a['span']:.1f}s window), err {err_scaled:.3f}%")

        # PCAP vs counters, same interface, same direction, same window.
        d = abs(a["pcap_b"] - a["cnt_b"])
        pct = 100.0 * d / a["pcap_b"] if a["pcap_b"] else 0.0
        r.add(f"{link_id} {direction}: PCAP vs kernel counters within 0.5%",
              pct <= 0.5,
              f"pcap {a['pcap_b']} B, counters {a['cnt_b']} B, diff {d} B ({pct:.6f}%)")

    # Reverse directions must carry no workload: that is what proves the direction
    # rule works rather than merely producing two copies of the same number.
    for link_id, fwd in loaded.items():
        rev = "->".join(reversed(fwd.split("->")))
        a = agg[(link_id, rev)]
        r.add(f"{link_id} {rev}: reverse direction carries zero workload",
              a["pcap_w"] == 0,
              f"{a['pcap_w']} workload bytes, {a['pcap_b']} bytes total (probe replies)")

    # Unloaded links. PCAP direction is unresolvable there (no ARP), so this is
    # asserted from the kernel counters instead -- stated rather than glossed over.
    # The bar is a flow's worth of traffic: the smallest flow moves ~117 MB in-window,
    # so anything under 1 MB cannot be a calibration flow hiding on the wrong link.
    smallest_flow_bytes = min(f["intended_wire_bytes_total"] for f in cfg["flows"])
    bar = smallest_flow_bytes * 0.01
    for link_id in ("c3", "c5", "c6"):
        tot = sum(v["cnt_b"] for (lid, _), v in agg.items() if lid == link_id)
        r.add(f"{link_id} carries no calibration workload (counter-derived)",
              tot < bar,
              f"{tot} B across both directions, vs {bar:.0f} B bar "
              f"(1% of the smallest flow's {smallest_flow_bytes} B)")

    # Flow attribution, derived independently from 5-tuples.
    fa = read_table(run_dir / "derived" / "flow_attribution.csv")
    got = {}
    for x in fa:
        got.setdefault((x["link_id"], x["direction"]), {})[x["flow_id"]] = int(x["packets"])
    r.add("c1 R1->R2 carries exactly flows A and B",
          set(got.get(("c1", "R1->R2"), {})) == {"A", "B"},
          f"{got.get(('c1', 'R1->R2'))}")
    r.add("c2 R2->R4 carries exactly flows A and B",
          set(got.get(("c2", "R2->R4"), {})) == {"A", "B"},
          f"{got.get(('c2', 'R2->R4'))}")
    r.add("c4 R3->R4 carries exactly flow C",
          set(got.get(("c4", "R3->R4"), {})) == {"C"},
          f"{got.get(('c4', 'R3->R4'))}")

    # ---------------- reconciliation with the existing validator ----------------
    #
    # The two pipelines use DIFFERENT measurement windows, both defensible:
    #   - this one uses the declared window in measurement_window.json;
    #   - validate_run1.py narrows it to [first, last] in-window COUNTER SAMPLE,
    #     which is the Run 0-TC fix for comparing pcap bytes against counter deltas.
    # They differ by up to one 100 ms sampling interval at each edge, which at
    # 750 pps is up to ~150 packets. Rather than widening a tolerance to absorb
    # that, the check below re-derives over the validator's exact window: if the
    # independent code then reproduces the validator's number, the window
    # definition is proven to be the entire difference.
    la_path = run_dir / "link_attribution.json"
    if la_path.is_file():
        la = json.loads(la_path.read_text(encoding="utf-8"))
        _reconcile(r, run_dir, cfg, la, agg, loaded)


def _counter_aligned_window(counters, iface, t0, t1):
    """The window validate_run1.py actually uses: first and last counter sample
    timestamps that fall inside the declared window, for THIS interface."""
    ts = sorted(datetime_ts(x["t_wall_utc"]) for x in counters if x["iface"] == iface)
    inside = [t for t in ts if t0 <= t <= t1]
    return (inside[0], inside[-1]) if len(inside) >= 2 else (None, None)


def datetime_ts(iso):
    from datetime import datetime
    return datetime.fromisoformat(iso).timestamp()


def _reconcile(r, run_dir, cfg, la, agg, loaded):
    raw = run_dir / "raw"
    counters = read_table(raw / "counters_100ms" / "iface_counters_100ms.csv")
    window = json.loads((raw / "measurement_window.json").read_text(encoding="utf-8"))
    t0, t1 = window["window_open_epoch"], window["window_close_epoch"]
    keys = derive.flow_keys(cfg)
    measured = la.get("measured") or {}

    worst_direct, worst_aligned = 0.0, 0.0
    d_detail, a_detail = [], []

    for link_id, direction in loaded.items():
        prev = measured.get(link_id)
        if not prev:
            continue
        iface = prev["iface"]
        prev_b = float(prev["workload_wire_bytes"])

        # (a) declared-window figure, straight from the derived dataset
        mine = float(agg[(link_id, direction)]["pcap_w"])
        pct = 100.0 * abs(mine - prev_b) / prev_b
        worst_direct = max(worst_direct, pct)
        d_detail.append(f"{link_id} {pct:.4f}%")

        # (b) same code, validator's window
        a, b = _counter_aligned_window(counters, iface, t0, t1)
        edges = derive.bin_edges(a, b, b - a)
        pcap = raw / "pcap" / f"{iface}.pcap"
        own = derive.learn_mac_bindings(pcap).get(
            next(d["egress_ip"] for d in derive.directed_interfaces(cfg)
                 if d["egress_iface"] == iface))
        got = derive.bin_pcap_egress(pcap, own, edges, keys)
        mine_a = float(sum(x["pcap_bytes_workload"] for x in got["bins"]))
        pct_a = 100.0 * abs(mine_a - prev_b) / prev_b
        worst_aligned = max(worst_aligned, pct_a)
        a_detail.append(f"{link_id}: {mine_a:.0f} vs {prev_b:.0f} ({pct_a:.4f}%)")

    r.add("difference vs existing validator is confined to the window definition",
          worst_direct <= 0.5,
          f"declared-window vs validator: worst {worst_direct:.4f}% ({', '.join(d_detail)})")
    r.add("re-deriving over the validator's own window reproduces its bytes exactly",
          worst_aligned == 0.0,
          "; ".join(a_detail))


def main():
    ap = argparse.ArgumentParser(description="Validate the derivation pipeline.")
    ap.add_argument("--run", help="run directory for known-answer checks")
    ap.add_argument("--delta", type=float, default=10.0)
    ap.add_argument("--unit-only", action="store_true")
    a = ap.parse_args()

    r = Result()
    unit_checks(r)
    if a.run and not a.unit_only:
        run1_checks(r, Path(a.run), a.delta)

    out = r.render().replace("RUN 0 VALIDATION", "DERIVATION (STAGE 2 PART B) VALIDATION")
    out = out.replace("RUN 0:", "DERIVATION:")
    print(out)
    return 0 if r.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
