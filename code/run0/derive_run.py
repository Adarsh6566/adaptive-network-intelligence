"""Derive directed core-link telemetry from one completed run.

    python3 code/run0/derive_run.py --run experiments/runs/<run_id> [--delta 10]

Writes <run_dir>/derived/ and never touches <run_dir>/raw/. Raw artifacts are
immutable records; derivation is a pure function of them plus a stated configuration,
so the derived directory can always be deleted and rebuilt.

Determinism: given the same raw artifact, the same manifest and the same code, the
output is identical. Everything that could make it vary -- the aggregation interval,
the measurement window, the manifest digest, the code revision -- is recorded in
derivation.json so a later reader can tell WHICH derivation produced a dataset.
"""

import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import yaml                                                        # noqa: E402

import derive                                                      # noqa: E402
from tabular import read_table, write_table                        # noqa: E402

COLUMNS = [
    "run_id", "bin_index", "bin_start_epoch", "bin_end_epoch", "delta_s",
    "bin_complete",
    "link_id", "src_node", "dst_node", "direction", "egress_iface", "role",
    "capacity_bps",
    # TOTAL is everything on the wire -- workload plus probe ICMP plus ARP. It is
    # the physical link load and it is what the kernel counter also measures, so the
    # two are directly comparable. WORKLOAD is the declared experimental flows only.
    # Both are carried because collapsing them would make it impossible to tell a
    # traffic change from a change in probing, and _total vs _workload is spelled out
    # in the column names because an unqualified "rate" here would be read as the
    # workload rate and quietly overstate it by ~0.013%.
    "pcap_bytes_total", "pcap_packets_total",
    "pcap_rate_bps_total", "pcap_utilization_total",
    "pcap_bytes_workload", "pcap_packets_workload",
    "pcap_rate_bps_workload", "pcap_utilization_workload",
    "counter_bytes", "counter_packets", "counter_span_s", "counter_samples_used",
    "counter_rate_bps", "counter_utilization",
    "mac_binding_source",
]

FLOW_COLUMNS = ["run_id", "link_id", "direction", "egress_iface", "flow_id",
                "packets", "bytes"]


def _git_rev(repo: Path) -> str:
    """Record the code revision that produced a derived dataset.

    -c safe.directory is needed because runs execute as root while the checkout is
    owned by the ordinary user, and git otherwise refuses with "dubious ownership"
    and silently leaves provenance as "unknown". It is scoped to this one invocation
    and changes nothing on disk.
    """
    try:
        p = subprocess.run(
            ["git", "-c", f"safe.directory={repo}", "-C", str(repo), "rev-parse", "HEAD"],
            capture_output=True, text=True, timeout=10)
        return (p.stdout or "").strip() or "unknown"
    except Exception:                                              # noqa: BLE001
        return "unknown"


def derive_run(run_dir: Path, delta_s: float) -> dict:
    run_dir = Path(run_dir).resolve()
    raw = run_dir / "raw"
    out_dir = run_dir / "derived"
    out_dir.mkdir(parents=True, exist_ok=True)

    cfg = yaml.safe_load((run_dir / "manifest.yaml").read_text(encoding="utf-8"))
    run_id = cfg["run"]["id"]
    window = json.loads((raw / "measurement_window.json").read_text(encoding="utf-8"))
    t0, t1 = window["window_open_epoch"], window["window_close_epoch"]

    edges = derive.bin_edges(t0, t1, delta_s)
    keys = derive.flow_keys(cfg)
    # Empty for Stage 2 configs, so those runs take the exact-5-tuple path unchanged.
    wports = derive.workload_ports(cfg)
    counters = read_table(raw / "counters_100ms" / "iface_counters_100ms.csv")

    rows, flow_rows = [], []
    unresolved, missing = [], []

    for d in derive.directed_interfaces(cfg):
        pcap = raw / "pcap" / f"{d['egress_iface']}.pcap"
        if not pcap.is_file():
            missing.append(d["egress_iface"])
            continue

        # MAC/node binding from ARP evidence in this capture.
        #
        # If ARP never named this interface's IP, the direction is NOT resolvable
        # from the capture alone and the PCAP columns are left empty. An earlier
        # version guessed by matching candidate packet counts against the kernel's
        # tx_packets; on near-silent links that produced obvious nonsense -- both
        # ends of c3 "resolved" to the same MAC -- so the guess was removed rather
        # than tuned. The counter columns are still populated for these rows, since
        # tx_bytes is directional by construction; that is precisely the value of
        # having two independent observers instead of one.
        bindings = derive.learn_mac_bindings(pcap)
        own_mac = bindings.get(d["egress_ip"])
        source = "arp" if own_mac else "unresolved"
        series = derive.counter_series(counters, d["egress_iface"], d["src_node"])
        if own_mac is None:
            unresolved.append({"iface": d["egress_iface"], "ip": d["egress_ip"],
                               "reason": "no ARP frame carried this IP as sender",
                               "arp_ips_seen": sorted(bindings)})

        binned = (derive.bin_pcap_egress(pcap, own_mac, edges, keys, wports) if own_mac
                  else {"bins": [dict(e) for e in edges], "flow_totals": {}})
        cbins = derive.bin_counters(series, edges)

        for b, c in zip(binned["bins"], cbins):
            p_rate = derive.rate_bps(b.get("pcap_bytes_total"), b["duration_s"])
            w_rate = derive.rate_bps(b.get("pcap_bytes_workload"), b["duration_s"])
            c_rate = derive.rate_bps(c["counter_bytes"], c["counter_span_s"])
            # A short final bin is a real measurement of a short interval, but it is
            # NOT comparable with the others: in Run 1 the last bin also lands after
            # traffic stops, so it reads near zero. Flagged rather than dropped --
            # dropping it would hide that the window and the traffic interval are not
            # the same thing, which is exactly what a later reader needs to know.
            rows.append({
                "run_id": run_id,
                "bin_index": b["bin_index"],
                "bin_start_epoch": round(b["bin_start"], 6),
                "bin_end_epoch": round(b["bin_end"], 6),
                "delta_s": round(b["duration_s"], 6),
                "bin_complete": int(abs(b["duration_s"] - delta_s) < 1e-9),
                "link_id": d["link_id"], "src_node": d["src_node"],
                "dst_node": d["dst_node"], "direction": d["direction"],
                "egress_iface": d["egress_iface"], "role": d["role"],
                "capacity_bps": d["capacity_bps"],
                "pcap_bytes_total": b.get("pcap_bytes_total"),
                "pcap_packets_total": b.get("pcap_packets_total"),
                "pcap_rate_bps_total": _r(p_rate),
                "pcap_utilization_total": _r(derive.utilization(p_rate, d["capacity_bps"]), 8),
                "pcap_bytes_workload": b.get("pcap_bytes_workload"),
                "pcap_packets_workload": b.get("pcap_packets_workload"),
                "pcap_rate_bps_workload": _r(w_rate),
                "pcap_utilization_workload": _r(derive.utilization(w_rate, d["capacity_bps"]), 8),
                "counter_bytes": c["counter_bytes"],
                "counter_packets": c["counter_packets"],
                "counter_span_s": c["counter_span_s"],
                "counter_samples_used": c["counter_samples_used"],
                "counter_rate_bps": _r(c_rate),
                "counter_utilization": _r(derive.utilization(c_rate, d["capacity_bps"]), 8),
                "mac_binding_source": source,
            })

        for fid, tot in sorted(binned["flow_totals"].items()):
            flow_rows.append({"run_id": run_id, "link_id": d["link_id"],
                              "direction": d["direction"],
                              "egress_iface": d["egress_iface"], "flow_id": fid,
                              "packets": tot["packets"], "bytes": tot["bytes"]})

    table = write_table(out_dir / f"link_telemetry_{_delta_tag(delta_s)}s", COLUMNS, rows)
    ftable = write_table(out_dir / "flow_attribution", FLOW_COLUMNS, flow_rows)

    prov = {
        "derived_at_utc": datetime.now(timezone.utc).isoformat(),
        "source_run_id": run_id,
        "source_run_dir": str(run_dir),
        "source_manifest_sha256": _sha_line(run_dir / "manifest.sha256"),
        "derivation": {
            "aggregation_interval_s": delta_s,
            "window_open_epoch": t0,
            "window_close_epoch": t1,
            "window_duration_s": window["window_duration_s"],
            "bins": len(edges),
            "byte_quantity": "pcap orig_len (on-wire Ethernet frame length)",
            "direction_rule": "egress only: frames whose source MAC is the capturing interface's",
            "capacity_source": "manifest core_links[].bandwidth_mbps",
            "total_vs_workload": ("_total includes probe ICMP and ARP and is what the "
                                  "kernel counter also sees; _workload is the declared "
                                  "flows only, matched on the full 5-tuple"),
            "incomplete_bins": ("bin_complete=0 marks a bin shorter than the aggregation "
                                "interval; in Run 1 the final bin also falls after traffic "
                                "stop and must not be used as a utilization sample"),
        },
        "code_version": {"git_commit": _git_rev(run_dir.parents[2]),
                         "module": "derive.py + derive_run.py"},
        "outputs": {"link_telemetry": str(table), "flow_attribution": str(ftable)},
        "directed_links": len(derive.directed_interfaces(cfg)),
        "rows": len(rows),
        "direction_unresolved": unresolved,
        "missing_pcaps": missing,
    }
    # Per-delta AND latest. derivation.json alone was overwritten by each successive
    # --delta, so a directory holding link_telemetry_10s.csv and link_telemetry_1s.csv
    # carried one provenance record describing whichever ran last; in the Stage 3 pilot
    # it claimed aggregation_interval_s = 1 while the 10 s table sat beside it
    # undescribed. derivation.json is kept because validate_derived.py and
    # validate_run2.py read that exact name.
    (out_dir / f"derivation_{_delta_tag(delta_s)}s.json").write_text(
        json.dumps(prov, indent=2), encoding="utf-8")
    (out_dir / "derivation.json").write_text(json.dumps(prov, indent=2), encoding="utf-8")
    return prov


def _delta_tag(delta_s: float) -> str:
    """Filename-safe tag for an aggregation interval.

    int(delta_s) collided: 1.0 and 1.5 both became "1", so two different derivations
    silently overwrote each other's table while each wrote its own provenance. Integer
    values keep their existing spelling so every artifact written so far still resolves.
    """
    if float(delta_s).is_integer():
        return str(int(delta_s))
    return repr(float(delta_s)).replace(".", "p")


def _sha_line(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8").split()[0]
    except Exception:                                              # noqa: BLE001
        return "unknown"


def _r(x, nd=3):
    return None if x is None else round(x, nd)


def main():
    ap = argparse.ArgumentParser(description="Derive core-link telemetry from a run.")
    ap.add_argument("--run", required=True, help="path to experiments/runs/<run_id>")
    ap.add_argument("--delta", type=float, default=10.0,
                    help="aggregation interval in seconds (default 10)")
    a = ap.parse_args()
    prov = derive_run(Path(a.run), a.delta)
    print(json.dumps(prov, indent=2))


if __name__ == "__main__":
    main()
