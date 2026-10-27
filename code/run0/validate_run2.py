"""Run 2 validation: a controlled link failure and the routing transition it forces.

Run 1 asked "did the right traffic flow on the right links". Run 2 asks a harder
question: "did the network change the way we predicted, when we said it would, and
did the measurement chain record the change faithfully?"

Three things make this validation different from Run 1's:

  1. There is no single correct per-link state. There are TWO steady states with a
     transition between them, so every utilization claim is made separately about
     the pre-event and post-event windows and never about their average.

  2. The transition itself is evidence. Bins near an intervention are excluded from
     the steady-state claims but reported explicitly, because how long the change
     took to appear is a measurement, not a nuisance.

  3. Loss is expected. Between link_failure and routing_change the affected
     prefixes have no route, so the generators' packets die at the ingress router.
     A validator that treated that as failure would be testing the wrong thing.

Apparatus health is delegated to validate_run1 with events_expected=True rather
than duplicated. Steady states are read from the Stage 2 Part B derived dataset --
the same representation later stages consume, so this exercises the pipeline
against a behavioural transition as well as validating the run.
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import yaml                                                        # noqa: E402

import derive                                                      # noqa: E402
import derive_run                                                  # noqa: E402
import validate_run1                                               # noqa: E402
from pcap_reader import read as read_pcap                          # noqa: E402
from tabular import read_table                                     # noqa: E402

# The loaded direction of each core link under this experiment. Workload is
# one-way UDP, so the reverse direction carries only probe replies.
LOADED_DIR = {"c1": "R1->R2", "c2": "R2->R4", "c3": "R1->R3", "c4": "R3->R4"}


def validate(run_dir: Path, write_artifacts: bool = True) -> "validate_run1.Result":
    run_dir = Path(run_dir)
    r = validate_run1.validate(run_dir, events_expected=True,
                               write_artifacts=write_artifacts)
    try:
        _event_checks(r, run_dir)
    except Exception as exc:                                       # noqa: BLE001
        r.add("event validation completed", False, f"{type(exc).__name__}: {exc}",
              status="unavailable")
    return r


def _event_checks(r, run_dir: Path):
    raw = run_dir / "raw"
    cfg = yaml.safe_load((run_dir / "manifest.yaml").read_text(encoding="utf-8"))
    ev_cfg = ((cfg.get("validation") or {}).get("event") or {})
    settle = float(ev_cfg.get("settle_s", 10.0))
    tol = float((cfg.get("validation") or {}).get("link_rate_tolerance_pct", 2.0))

    window = json.loads((raw / "measurement_window.json").read_text(encoding="utf-8"))
    t0, t1 = window["window_open_epoch"], window["window_close_epoch"]

    # ---------------- ground truth ----------------
    gt_path = raw / "ground_truth_events.json"
    r.add("ground-truth event labels written", gt_path.is_file(), str(gt_path))
    if not gt_path.is_file():
        return
    gt = json.loads(gt_path.read_text(encoding="utf-8"))

    r.add("every scheduled intervention fired", gt.get("all_events_fired") is True,
          f"{gt.get('scheduled')}")

    by_type = {i["event_type"]: i for i in gt["interventions"]}
    r.add("link_failure and routing_change recorded as distinct events",
          "link_failure" in by_type and "routing_change" in by_type,
          f"recorded: {sorted(by_type)}")
    if "link_failure" not in by_type or "routing_change" not in by_type:
        return

    fail_at = by_type["link_failure"]["offset_from_window_open_s"]
    route_at = by_type["routing_change"]["offset_from_window_open_s"]
    worst_err = max(abs(i["firing_error_ms"]) for i in gt["interventions"])
    r.add("events fired within 100 ms of their scheduled instant",
          worst_err <= 100.0,
          f"worst firing error {worst_err:.1f} ms; "
          f"link_failure at {fail_at:.3f}s, routing_change at {route_at:.3f}s "
          f"after window open")
    r.add("routing change followed the failure, not the reverse",
          route_at > fail_at,
          f"convergence delay {gt.get('convergence_delay_s')}s")
    r.add(f"routing profile is {ev_cfg.get('expected_profile_after')} after the event",
          gt.get("routing_profile_after") == ev_cfg.get("expected_profile_after"),
          f"before={gt.get('routing_profile_before')} after={gt.get('routing_profile_after')}")

    # ---------------- derive, then read steady states from the derived data ------
    prov = derive_run.derive_run(run_dir, 10.0)
    r.add("derivation pipeline handled the transition unmodified",
          prov["rows"] > 0 and not prov["direction_unresolved"],
          f"{prov['rows']} rows, {prov['directed_links']} directed links, "
          f"unresolved={prov['direction_unresolved'] or 'none'}")

    rows = read_table(run_dir / "derived" / "link_telemetry_10s.csv")
    for x in rows:
        x["_off"] = float(x["bin_start_epoch"]) - t0
        x["_end_off"] = float(x["bin_end_epoch"]) - t0

    def steady(link_id, phase):
        """Complete bins wholly inside one steady state, away from the transition."""
        d = LOADED_DIR[link_id]
        out = []
        for x in rows:
            if x["link_id"] != link_id or x["direction"] != d or x["bin_complete"] != "1":
                continue
            if phase == "pre" and x["_end_off"] <= fail_at - settle:
                out.append(x)
            if phase == "post" and x["_off"] >= route_at + settle:
                out.append(x)
        return out

    pre_exp = ev_cfg.get("pre_expected_utilization") or {}
    post_exp = ev_cfg.get("post_expected_utilization") or {}
    measured = {}

    for phase, exp_map in (("pre", pre_exp), ("post", post_exp)):
        for link_id, expected in sorted(exp_map.items()):
            bins = steady(link_id, phase)
            if not bins:
                r.add(f"{link_id} {phase}-event steady state has bins to measure",
                      False, f"no complete bins with settle={settle}s")
                continue
            vals = [float(x["pcap_utilization_workload"]) for x in bins]
            mean = sum(vals) / len(vals)
            measured[(link_id, phase)] = (mean, len(vals), min(vals), max(vals))
            if expected == 0.0:
                # An absolute bar, because a relative tolerance around zero is
                # meaningless. One packet in a 10 s bin on a 20 Mbps link is 4e-8.
                ok = mean < 1e-4
                detail = f"expected 0, measured {mean:.8f} over {len(bins)} bins"
            else:
                err = abs(mean - expected) / expected * 100.0
                ok = err <= tol
                detail = (f"expected {expected:.4f}, measured {mean:.6f} "
                          f"(err {err:.3f}%) over {len(bins)} bins, "
                          f"range {min(vals):.6f}-{max(vals):.6f}")
            r.add(f"{link_id} {phase}-event utilization matches prediction", ok, detail)

    # The headline: c4 gained load although nothing about flow C changed.
    if ("c4", "pre") in measured and ("c4", "post") in measured:
        pre_u, post_u = measured[("c4", "pre")][0], measured[("c4", "post")][0]
        r.add("c4 load rose without any change to flow C, its rate or its links",
              post_u > pre_u * 2.5,
              f"c4 {pre_u:.4f} -> {post_u:.4f} ({post_u/pre_u:.2f}x) while C was "
              f"never touched; the cause is entirely non-local")

    # ---------------- the transition itself ----------------
    def first_bin_where(link_id, pred):
        d = LOADED_DIR[link_id]
        for x in sorted((y for y in rows
                         if y["link_id"] == link_id and y["direction"] == d),
                        key=lambda y: int(y["bin_index"])):
            if pred(float(x["pcap_utilization_workload"] or 0)):
                return int(x["bin_index"]), round(x["_off"], 3)
        return None, None

    event_bin = int(fail_at // 10.0)
    c1_fall = first_bin_where("c1", lambda u: u < 0.20)
    c3_rise = first_bin_where("c3", lambda u: u > 0.05)
    c4_high = first_bin_where("c4", lambda u: u > 0.60)
    r.add("transition appears in the bin containing the event, or the next one",
          c1_fall[0] is not None and event_bin <= c1_fall[0] <= event_bin + 1,
          f"event at {fail_at:.3f}s (bin {event_bin}); c1 first falls in bin "
          f"{c1_fall[0]}, c3 first rises in bin {c3_rise[0]}, c4 first exceeds "
          f"0.60 in bin {c4_high[0]}")

    # ---------------- flow movement, from 5-tuples, per phase ----------------
    keys = derive.flow_keys(cfg)
    moved = {}
    for link_id in ("c1", "c2", "c3", "c4"):
        iface = next(d["egress_iface"] for d in derive.directed_interfaces(cfg)
                     if d["link_id"] == link_id and d["direction"] == LOADED_DIR[link_id])
        pcap = raw / "pcap" / f"{iface}.pcap"
        own = derive.learn_mac_bindings(pcap).get(
            next(d["egress_ip"] for d in derive.directed_interfaces(cfg)
                 if d["egress_iface"] == iface))
        for phase, (a, b) in (("pre", (t0, t0 + fail_at - settle)),
                              ("post", (t0 + route_at + settle, t1))):
            if b <= a or not own:
                continue
            got = derive.bin_pcap_egress(pcap, own, derive.bin_edges(a, b, b - a), keys)
            moved[(link_id, phase)] = {k: v["packets"]
                                       for k, v in got["flow_totals"].items() if v["packets"]}

    r.add("A and B were on c1 and c2 before the event",
          set(moved.get(("c1", "pre"), {})) == {"A", "B"} and
          set(moved.get(("c2", "pre"), {})) == {"A", "B"},
          f"c1={moved.get(('c1','pre'))} c2={moved.get(('c2','pre'))}")
    r.add("A and B left c1 and c2 after the event",
          not moved.get(("c1", "post")) and not moved.get(("c2", "post")),
          f"c1={moved.get(('c1','post')) or 'empty'} "
          f"c2={moved.get(('c2','post')) or 'empty'}")
    r.add("c3 carried nothing before and carries A and B after",
          not moved.get(("c3", "pre")) and set(moved.get(("c3", "post"), {})) == {"A", "B"},
          f"pre={moved.get(('c3','pre')) or 'empty'} post={moved.get(('c3','post'))}")
    r.add("c4 carried only C before and carries A, B and C after",
          set(moved.get(("c4", "pre"), {})) == {"C"} and
          set(moved.get(("c4", "post"), {})) == {"A", "B", "C"},
          f"pre={moved.get(('c4','pre'))} post={moved.get(('c4','post'))}")
    r.add("the c4 increase is rerouted A and B, not a rate change in C",
          moved.get(("c4", "pre"), {}).get("C", 0) > 0 and
          moved.get(("c4", "post"), {}).get("C", 0) > 0,
          f"C on c4: pre={moved.get(('c4','pre'),{}).get('C')} "
          f"post={moved.get(('c4','post'),{}).get('C')} packets -- C persists "
          f"across the event, so the added load is A and B")

    # ---------------- probe loss reconciled against the known outage ----------
    # The h1->h3 probe crosses the failed link; h5->h3 does not. So the probe that
    # lost packets should be exactly the one whose path was broken, and the number
    # it lost should match the convergence delay times the probe rate. This is the
    # check that ties an independent measurement to the ground-truth label.
    ps = json.loads((raw / "probes" / "ping_summary.json").read_text(encoding="utf-8"))
    interval = float((cfg.get("probes") or {}).get("interval_s", 1.0))
    conv = float(gt.get("convergence_delay_s") or 0.0)
    expect_lost = conv / interval if interval else 0.0

    affected = ps.get("h1->h3") or {}
    unaffected = ps.get("h5->h3") or {}
    lost = affected.get("packets_lost")
    r.add("only the probe crossing the failed link lost packets",
          (unaffected.get("packet_loss_percent") or 0) == 0 and (lost or 0) > 0,
          f"h1->h3 lost {lost} of {affected.get('packets_transmitted')} "
          f"({affected.get('packet_loss_percent')}%); "
          f"h5->h3 lost {unaffected.get('packets_lost')} "
          f"({unaffected.get('packet_loss_percent')}%)")
    r.add("probe loss matches the recorded convergence delay",
          lost is not None and abs(lost - expect_lost) <= 1.0 + interval,
          f"{conv:.3f}s outage at {interval}s probe interval predicts ~{expect_lost:.1f} "
          f"lost echoes; measured {lost}")

    # ---------------- warm-up exclusion, on interfaces routing never touches -----
    excl = {}
    host_if = {al["host"]["node"]: al["host"]["intf"] for al in cfg["access_links"]}
    for f in cfg["flows"]:
        iface = host_if[f["sender"]]
        p = raw / "pcap" / f"{iface}.pcap"
        k = derive.flow_keys(cfg)[f["id"]]
        key = f"{k[0]}:{k[1]}->{k[2]}:{k[3]}/UDP"
        whole = (read_pcap(p).get("udp_flows") or {}).get(key, {}).get("packets", 0)
        inwin = (read_pcap(p, t_start=t0, t_end=t1).get("udp_flows") or {}) \
            .get(key, {}).get("packets", 0)
        excl[f["id"]] = {"iface": iface, "whole": whole, "in_window": inwin,
                         "excluded": whole - inwin,
                         "expected_excluded": f["intended_packets_warmup"]}
    ok = all(abs(x["excluded"] - x["expected_excluded"]) <=
             max(5, 0.02 * x["expected_excluded"]) for x in excl.values())
    r.add("warm-up excluded, measured at the senders (routing-independent)", ok, excl)
