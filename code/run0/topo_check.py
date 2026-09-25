#!/usr/bin/env python3
"""Diamond-plus topology validation. Builds the topology, verifies it, tears it down.

No traffic experiment: a handful of pings and route lookups only. The point is to
understand and verify the network BEFORE putting an experimental workload on it.

Link configuration is read back from the kernel with `tc`, never trusted from YAML,
and the forwarding path is reconstructed by walking `ip route get` rather than assumed
from the routing config.

Requires root (Mininet creates namespaces and veths):
    wsl -d Ubuntu -u root -- python3 topo_check.py --config configs/diamond_plus.yaml
"""

import argparse
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import env_record
import manifest as manifest_mod
from events import EventLog
from topology_diamond import DiamondPlusNet
from validate import Result

CODE_DIR = Path(__file__).resolve().parent
REPO_DIR = CODE_DIR.parent.parent


def _tc_number(blob: str, pattern: str):
    m = re.search(pattern, blob, re.IGNORECASE)
    return float(m.group(1)) if m else None


def validate_topology(cfg, net, mapping, tc_snap, conn, traces) -> Result:
    r = Result()
    v = cfg.get("validation") or {}

    # ---------------- node and link counts ----------------
    counts = net.count_links()
    r.add("router count", counts["routers"] == v["expected_routers"],
          f"{counts['routers']} (expected {v['expected_routers']}): {sorted(net.routers)}")
    r.add("host count", counts["hosts"] == v["expected_hosts"],
          f"{counts['hosts']} (expected {v['expected_hosts']}): {sorted(net.hosts)}")
    r.add("core link count", counts["core_links"] == v["expected_core_links"],
          f"{counts['core_links']} (expected {v['expected_core_links']}): {sorted(net.core_links)}")
    r.add("access link count", counts["access_links"] == v["expected_access_links"],
          f"{counts['access_links']} (expected {v['expected_access_links']}): {sorted(net.access_links)}")
    r.add("no switch present", net.switch is None,
          "routers forward directly; LinuxBridge is not used in this topology")

    # ---------------- interfaces exist with the names we assigned ----------------
    expected_ifaces = []
    for cl in cfg["core_links"]:
        expected_ifaces += [cl["a"]["intf"], cl["b"]["intf"]]
    for al in cfg["access_links"]:
        expected_ifaces += [al["host"]["intf"], al["router"]["intf"]]
    missing = net.verify_expected_interfaces(mapping, expected_ifaces)
    r.add("all configured interfaces exist in the kernel", not missing,
          f"{len(expected_ifaces)} expected, missing={missing}")

    # ---------------- addressing matches config ----------------
    by_intf = {}
    for link in mapping["links"]:
        for ep in (link["endpoint_a"], link["endpoint_b"]):
            by_intf[ep["intf"]] = ep
    addr_mismatch = {}
    for cl in cfg["core_links"]:
        for side in ("a", "b"):
            want = cl[side]["ip"].split("/")[0]
            got = (by_intf.get(cl[side]["intf"]) or {}).get("ip")
            if got != want:
                addr_mismatch[cl[side]["intf"]] = {"want": want, "got": got}
    for al in cfg["access_links"]:
        for side in ("host", "router"):
            want = al[side]["ip"].split("/")[0]
            got = (by_intf.get(al[side]["intf"]) or {}).get("ip")
            if got != want:
                addr_mismatch[al[side]["intf"]] = {"want": want, "got": got}
    r.add("every interface carries its configured address", not addr_mismatch,
          addr_mismatch or "all addresses match the addressing table")

    # ---------------- tc read back from the kernel ----------------
    tc_results = {}
    for cl in cfg["core_links"]:
        want_bw, want_delay = float(cl["bandwidth_mbps"]), float(cl["delay_ms"])
        for side in ("a", "b"):
            iface = cl[side]["intf"]
            snap = tc_snap.get(iface, {})
            blob = (snap.get("qdisc", "") or "") + " " + (snap.get("class", "") or "")
            got_bw = _tc_number(blob, r"rate\s+([\d.]+)\s*mbit")
            got_delay = _tc_number(blob, r"delay\s+([\d.]+)\s*ms")
            tc_results[f"{cl['id']}/{iface}"] = {
                "want_mbit": want_bw, "got_mbit": got_bw,
                "want_delay_ms": want_delay, "got_delay_ms": got_delay,
                "ok": got_bw == want_bw and got_delay == want_delay,
            }
    r.add("kernel tc matches configured capacity and delay on all 12 core interfaces",
          all(x["ok"] for x in tc_results.values()),
          {k: f"{x['got_mbit']}Mbit/{x['got_delay_ms']}ms" for k, x in tc_results.items()})

    bottleneck = [k for k, x in tc_results.items() if k.startswith("c4/")]
    r.add("c4 is the 10 Mbps bottleneck",
          all(tc_results[k]["got_mbit"] == 10.0 for k in bottleneck),
          {k: tc_results[k]["got_mbit"] for k in bottleneck})

    # ---------------- ip forwarding ----------------
    fwd = {n: net.routers[n].cmd("sysctl -n net.ipv4.ip_forward").strip()
           for n in net.routers}
    r.add("ip_forward enabled on all routers", all(x == "1" for x in fwd.values()), fwd)

    # ---------------- connectivity ----------------
    failed = [f"{x['src']}->{x['dst']}" for x in conn["results"] if not x["ok"]]
    r.add(f"connectivity: {len(conn['results'])} directed host pairs, 0% loss",
          conn["ok"], f"failed: {failed}" if failed else
          f"all {len(conn['results'])} directed pairs reachable")

    # ---------------- forwarding path ----------------
    want_path = v.get("expected_path_h1_to_h3")
    got_path = traces.get("h1->h3", {}).get("path")
    r.add(f"h1->h3 forwarding path is {'->'.join(want_path)}",
          got_path == want_path, f"observed {'->'.join(map(str, got_path or []))}")

    # ---------------- alternate routes are configured (not installed) ----------------
    profiles = cfg["routing"]["profiles"]
    r.add("three routing profiles configured (primary + two alternates)",
          set(profiles) == {"primary_r2", "alt_r3", "alt_r5"},
          {k: profiles[k]["description"] for k in profiles})
    r.add("exactly one profile active (no ECMP ambiguity)",
          net.active_profile in profiles,
          f"active={net.active_profile}; the others exist as config only")
    return r


def main():
    ap = argparse.ArgumentParser(description="Diamond-plus topology validation")
    ap.add_argument("--config", required=True)
    ap.add_argument("--cli", action="store_true",
                    help="drop into the Mininet CLI after validation for manual inspection")
    ap.add_argument("--profile",
                    help="override routing.active_profile (primary_r2 | alt_r3 | alt_r5). "
                         "Brings the topology up on an alternate path so it can be "
                         "verified to work, not merely to exist in config.")
    args = ap.parse_args()

    if os.geteuid() != 0:
        print("ERROR: requires root (Mininet creates namespaces and veth pairs).")
        return 2

    cfg = manifest_mod.load_and_resolve(Path(args.config))
    if args.profile:
        if args.profile not in cfg["routing"]["profiles"]:
            print(f"ERROR: unknown profile {args.profile!r}; "
                  f"available: {sorted(cfg['routing']['profiles'])}")
            return 2
        cfg["routing"]["active_profile"] = args.profile
        cfg["run"]["id_prefix"] = f"{cfg['run']['id_prefix']}_{args.profile}"
        cfg["run"]["id"] = f"{cfg['run']['id']}_{args.profile}"
        # The expected path assertion is profile-specific.
        prof_path = cfg["routing"]["profiles"][args.profile]["path"]
        cfg["validation"]["expected_path_h1_to_h3"] = ["h1"] + prof_path + ["h3"]
    run_dir = Path(cfg["output"]["root"]) / cfg["run"]["id"]
    raw = run_dir / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    print(f"[topo] run dir: {run_dir}")

    env_record.write(env_record.collect(REPO_DIR), run_dir)
    t0 = time.monotonic()
    events = EventLog(raw / "events.jsonl", t0)
    events.emit("run_start", kind="topology_validation",
                topology=cfg["topology"]["name"], version=cfg["topology"]["version"])

    net = None
    result = None
    try:
        print("[topo] building Diamond-plus: 5 routers, 5 hosts, 6 core + 5 access links")
        net = DiamondPlusNet(cfg).build()
        events.emit("topology_up", active_profile=net.active_profile)
        print(f"[topo] routing profile active: {net.active_profile}")

        mapping = net.discover_interfaces()
        cfg["discovered"]["interfaces"] = mapping
        (raw / "topology_map.json").write_text(json.dumps(mapping, indent=2), encoding="utf-8")

        tc_snap = net.tc_config_snapshot(mapping["monitored_interfaces"])
        cfg["discovered"]["tc_config"] = tc_snap
        (raw / "tc_config.json").write_text(json.dumps(tc_snap, indent=2), encoding="utf-8")

        rt = net.routing_tables()
        (raw / "routing_tables.json").write_text(json.dumps(rt, indent=2), encoding="utf-8")

        print("[topo] pinging configured host pairs (both directions)...")
        conn = net.connectivity_check()
        (raw / "connectivity.json").write_text(json.dumps(conn, indent=2), encoding="utf-8")
        events.emit("connectivity_checked", ok=conn["ok"], pairs=len(conn["results"]))

        host_ip = {al["host"]["node"]: al["host"]["ip"].split("/")[0]
                   for al in cfg["access_links"]}
        traces = {}
        for src, dst in (("h1", "h3"), ("h1", "h4"), ("h2", "h3"),
                         ("h5", "h3"), ("h5", "h1"), ("h3", "h1")):
            traces[f"{src}->{dst}"] = net.trace_path(src, host_ip[dst])
        (raw / "path_traces.json").write_text(json.dumps(traces, indent=2), encoding="utf-8")

        print("\n[topo] forwarding paths (walked via `ip route get`):")
        for k, tr in traces.items():
            print(f"   {k:10} {' -> '.join(map(str, tr['path']))}")

        result = validate_topology(cfg, net, mapping, tc_snap, conn, traces)

        if args.cli:
            from mininet.cli import CLI
            print("\n[topo] entering Mininet CLI -- try: nodes / net / links / dump / "
                  "h1 ping -c 5 h3 / R1 ip route / exit\n")
            CLI(net.net)

    except Exception as exc:                                    # noqa: BLE001
        import traceback
        print(f"[topo] ERROR: {exc}")
        traceback.print_exc()
        (raw / "error.log").write_text(traceback.format_exc(), encoding="utf-8")
    finally:
        events.emit("run_end")
        cfg["run"]["utc_end"] = datetime.now(timezone.utc).isoformat()
        _, digest = manifest_mod.write(cfg, run_dir)
        (run_dir / "README.md").write_text(
            f"# {cfg['run']['id']}\n\nDiamond-plus TOPOLOGY VALIDATION -- no workload, "
            f"no events, no degradation.\n\n5 routers (Linux namespaces, static routes), "
            f"5 hosts, 6 core links, 5 access links.\nActive routing profile: "
            f"{cfg['routing']['active_profile']}.\n\nmanifest.sha256 = {digest}\n",
            encoding="utf-8")
        if net is not None:
            try:
                net.stop()
                print("[topo] Mininet stopped")
            except Exception as exc:                            # noqa: BLE001
                print(f"[topo] WARNING: net.stop() raised: {exc}")
        import subprocess
        p = subprocess.run(["mn", "-c"], capture_output=True, text=True, timeout=60)
        print(f"[topo] mn -c completed (rc={p.returncode})")

    if result is None:
        print("TOPOLOGY: FAIL (exception before validation)")
        return 1
    text = result.render().replace("RUN 0 VALIDATION", "DIAMOND-PLUS TOPOLOGY VALIDATION") \
                          .replace("RUN 0:", "TOPOLOGY:")
    print(text)
    (run_dir / "validation.txt").write_text(text, encoding="utf-8")
    (run_dir / "validation.json").write_text(json.dumps(result.checks, indent=2),
                                             encoding="utf-8")
    return 0 if result.passed else 1


if __name__ == "__main__":
    sys.exit(main())
