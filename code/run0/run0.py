#!/usr/bin/env python3
"""Run 0 -- one CBR UDP flow across h1 -- s1 -- h2. A ~60 s plumbing test.

Run 0 is NOT research data. It answers one question: can the machinery create a tiny
controlled network, generate known traffic, capture it, record counters, record
offered load, record events, record the environment, and shut down cleanly?

Cleanup is unconditional. Every start is paired with a stop in a finally block, in
reverse order: traffic -> captures -> sampler -> Mininet -> mn -c.

Must run as root (Mininet needs it). In this environment: wsl -d Ubuntu -u root.
"""

import argparse
import json
import os
import signal
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import yaml

import capture as capture_mod
import counters as counters_mod
import env_record
import host_metrics as host_metrics_mod
import manifest as manifest_mod
import probes as probes_mod
import traffic as traffic_mod
from events import EventLog
from tabular import write_table
from topology import Run0Net
from validate import validate

CODE_DIR = Path(__file__).resolve().parent
REPO_DIR = CODE_DIR.parent.parent

EXPECTED_INTERFACES = ["h1-eth0", "h2-eth0", "s1-eth1", "s1-eth2"]


def _topology_class(cfg):
    """Pick the topology implementation from config rather than hard-coding it, so
    one runner drives both the Run 0 single-switch fixture and Diamond-plus."""
    kind = (cfg.get("topology") or {}).get("kind", "single_switch")
    if kind == "routed_static":
        from topology_diamond import DiamondPlusNet
        return DiamondPlusNet, kind
    return Run0Net, kind


def _expected_interfaces(cfg):
    """Interfaces this topology must present. Derived from the link declarations when
    they exist; otherwise the Run 0 fixture's fixed set."""
    names = []
    for cl in (cfg.get("core_links") or []):
        names += [cl["a"]["intf"], cl["b"]["intf"]]
    for al in (cfg.get("access_links") or []):
        names += [al["host"]["intf"], al["router"]["intf"]]
    return names or EXPECTED_INTERFACES


class Runner:
    def __init__(self, cfg_path: Path):
        self.cfg = manifest_mod.load_and_resolve(cfg_path)
        self.run_dir = Path(self.cfg["output"]["root"]) / self.cfg["run"]["id"]
        self.raw = self.run_dir / "raw"
        self.log_dir = self.raw / "logs"
        self.work_dir = self.raw / "work"
        self.t0 = None
        self.net = None
        self.caps = None
        self.sampler = None
        self.hostmon = None
        self.probes = []
        self.traf = None
        self.events = None
        self.interrupted = False
        # Explicit common measurement window (epoch seconds), so the pcap/counter
        # comparison covers the same interval on both sides. Run 0 lacked this and
        # showed a 110-byte mismatch purely from stop ordering.
        self.window_open_epoch = None
        self.window_close_epoch = None

    # ---------------- lifecycle ----------------

    def _install_signal_handlers(self):
        def handler(signum, _frame):
            self.interrupted = True
            print(f"\n*** signal {signum} received - shutting down cleanly ***", flush=True)
            raise KeyboardInterrupt
        signal.signal(signal.SIGINT, handler)
        signal.signal(signal.SIGTERM, handler)

    def prepare(self):
        for d in (self.run_dir, self.raw, self.raw / "pcap", self.raw / "counters_100ms",
                  self.raw / "probes", self.raw / "host_metrics", self.log_dir, self.work_dir):
            d.mkdir(parents=True, exist_ok=True)
        print(f"[run0] run dir: {self.run_dir}")

        env = env_record.collect(REPO_DIR)
        env_record.write(env, self.run_dir)
        self.cfg["software"] = {
            "kernel": env["kernel"]["value"],
            "python": env["python"]["value"],
            "mininet": env["mininet_module"]["value"],
            "tcpdump": (env["tcpdump"]["value"] or "").splitlines()[0] if env["tcpdump"]["value"] else None,
            "iproute2": env["iproute2"]["value"],
        }
        print(f"[run0] env.json written (mininet={self.cfg['software']['mininet']})")

    def build_network(self):
        cls, kind = _topology_class(self.cfg)
        name = (self.cfg.get("topology") or {}).get("name", "run0")
        print(f"[run0] building topology '{name}' (kind={kind}, {cls.__name__})")
        self.net = cls(self.cfg).build()
        mapping = self.net.discover_interfaces()

        expected = _expected_interfaces(self.cfg)
        missing = self.net.verify_expected_interfaces(mapping, expected)
        if missing:
            raise RuntimeError(
                f"interface discovery mismatch: expected {len(expected)} interfaces, "
                f"missing {missing}, found {mapping['interface_names']}"
            )
        if getattr(self.net, "active_profile", None):
            self.cfg["discovered"]["active_routing_profile"] = self.net.active_profile
            print(f"[run0] routing profile active: {self.net.active_profile}")
        self.cfg["discovered"]["interfaces"] = mapping
        self.cfg["discovered"]["host_pids"] = mapping["host_pids"]
        print(f"[run0] discovered interfaces: {mapping['interface_names']}")
        for link in mapping["links"]:
            a, b = link["endpoint_a"], link["endpoint_b"]
            print(f"[run0]   {link['link_id']}: {a['node']}:{a['intf']} <-> {b['node']}:{b['intf']}")

        conn = self.net.connectivity_check()
        self.cfg["discovered"]["connectivity_check_ok"] = conn["ok"]
        if not conn["ok"]:
            raise RuntimeError(f"connectivity check failed:\n{conn['output']}")
        print("[run0] connectivity check: h1 -> h2 OK")

        # Read back the ACTUAL qdisc/class state. Running below capacity cannot prove
        # a bandwidth cap exists; reading `rate 20Mbit` off the HTB class can.
        tc_snap = self.net.tc_config_snapshot(mapping["monitored_interfaces"])
        self.cfg["discovered"]["tc_config"] = tc_snap
        (self.raw / "tc_config.json").write_text(
            json.dumps(tc_snap, indent=2), encoding="utf-8")
        lcfg = self.cfg.get("link") or {}
        if str(lcfg.get("type", "default")).lower() == "tclink":
            print(f"[run0] TCLink: bw={lcfg.get('bandwidth_mbps')}Mbps "
                  f"delay={lcfg.get('delay_ms')}ms loss={lcfg.get('loss_percent')}% "
                  f"-> capacity_bps={lcfg.get('capacity_bps')}")
            for iface in sorted(tc_snap):
                q = (tc_snap[iface].get("qdisc") or "").replace("\n", " | ")
                print(f"[run0]   {iface}: {q[:110]}")
        return mapping

    def _wait_until(self, deadline_monotonic, duration_guard, label):
        """Wait, watching for early death of capture or generator. Shared by the
        warm-up and measurement phases so both are supervised identically."""
        last_report = 0.0
        while time.monotonic() < deadline_monotonic:
            elapsed = time.monotonic() - self.t0
            if elapsed - last_report >= 10:
                last_report = elapsed
                print(f"[run0]   [{label}] t={elapsed:5.1f}s  "
                      f"sender_alive={self.traf.sender_alive()}  "
                      f"counter_samples={len(self.sampler.rows)}")
            dead = self.caps.check_alive()
            if dead:
                raise RuntimeError(f"tcpdump died mid-run on: {dead}")
            if not self.traf.sender_alive() and elapsed < duration_guard - 1.0:
                raise RuntimeError(
                    f"traffic generator(s) {self.traf.dead_senders()} exited early at "
                    f"t={elapsed:.1f}s during {label}")
            time.sleep(0.5)

    def execute(self, mapping):
        duration = float(self.cfg["run"]["duration_s"])
        monitored = mapping["monitored_interfaces"]
        self.t0 = time.monotonic()
        self.events = EventLog(self.raw / "events.jsonl", self.t0)

        # --- captures first: tcpdump must be listening before any traffic ---
        # node_lookup(), not hosts: on Diamond-plus most monitored interfaces live in
        # ROUTER namespaces. Passing only hosts made tcpdump fall through to the root
        # namespace, where R1-c1 does not exist, and it exited 1 on 17 interfaces.
        self.caps = capture_mod.CaptureManager(
            self.cfg, self.raw / "pcap", self.log_dir, self.net.node_lookup(), self.t0)
        self.caps.start_all(monitored)
        ready = self.caps.wait_ready(timeout=10)
        if not ready["ready"]:
            raise RuntimeError(f"tcpdump did not create pcap files for: {ready['not_ready']}")
        died = self.caps.check_alive()
        if died:
            raise RuntimeError(f"tcpdump exited before traffic started on: {died}")
        print(f"[run0] capturing on {len(monitored)} interfaces (snaplen "
              f"{self.cfg['capture']['snaplen']})")

        # --- counter sampler ---
        self.sampler = counters_mod.CounterSampler(
            monitored, self.cfg["telemetry"]["counter_interval_s"], self.t0)
        self.sampler.start()
        print(f"[run0] counter sampler running at {self.cfg['telemetry']['counter_interval_s']}s")

        # --- host CPU/memory: turns an invisible confound into a filterable column ---
        self.hostmon = host_metrics_mod.HostMetricsSampler(
            self.cfg["telemetry"].get("host_metrics_interval_s", 1.0), self.t0)
        self.hostmon.start()

        warmup = float(self.cfg["run"].get("warmup_s", 0))
        traffic_dur = warmup + duration
        self.events.emit("run_start", duration_s=duration, warmup_s=warmup,
                         traffic_duration_s=traffic_dur,
                         interfaces=mapping["interface_names"])

        # --- traffic starts BEFORE the measurement window ---
        # Warm-up is not "discard the first N seconds afterwards". Traffic genuinely
        # runs for warmup + duration, and the measurement window opens only once the
        # link, ARP caches, qdisc token buckets and generator pacing have settled.
        self.traf = traffic_mod.TrafficRunner(
            self.cfg, self.net.hosts, CODE_DIR, self.work_dir, self.log_dir)
        sink_cmds = self.traf.start_sink(traffic_dur + 3.0)
        time.sleep(0.5)                                    # let the sinks bind before sending
        send_cmds = self.traf.start_sender(traffic_dur)
        self.events.emit("traffic_start",
                         sender_cmds={k: " ".join(v) for k, v in send_cmds.items()},
                         sink_cmds={k: " ".join(v) for k, v in sink_cmds.items()})
        flows = self.cfg.get("flows") or []
        print(f"[run0] traffic: {len(flows)} flow(s) for {traffic_dur:.0f}s "
              f"({warmup:.0f}s warm-up + {duration:.0f}s measured)")
        for f in flows:
            print(f"[run0]   {f['id']}: {f['sender']}:{f.get('source_port', 0)} -> "
                  f"{f['receiver']}:{f['dst_port']}  {f['packets_per_second']} pps x "
                  f"{f['payload_bytes']}B = {f['intended_wire_bps'] / 1e6:.3f} Mbps wire; "
                  f"{f['intended_packets_total']} packets expected in-window "
                  f"via {f.get('expected_core_links', [])}")

        # --- warm-up phase ---
        if warmup > 0:
            self.events.emit("warm_up_start", warmup_s=warmup)
            print(f"[run0] warm-up: {warmup:.0f}s (traffic flowing, NOT measured)")
            self._wait_until(self.t0 + 0.5 + warmup, duration_guard=traffic_dur, label="warm-up")
            self.events.emit("warm_up_end", warmup_s=warmup)
            print("[run0] warm-up complete")

        # --- measurement window opens here; both pcap and counters are live ---
        self.window_open_epoch = time.time()
        self.events.emit("measurement_window_open", epoch=self.window_open_epoch)

        # --- RTT probe: started at window open so every sample is in-window ---
        pcfg = self.cfg.get("probes") or {}
        if pcfg.get("enabled"):
            interval = float(pcfg.get("interval_s", 1.0))
            paths = pcfg.get("paths")
            if not paths and flows:
                paths = [{"src": flows[0]["sender"], "dst": flows[0]["receiver"]}]
            for p in (paths or []):
                probe = probes_mod.PingProbe(
                    src_node=self.net.hosts[p["src"]],
                    dst_ip=self.traf._host_ip(p["dst"]),
                    count=int(duration / interval) + 2,
                    interval_s=interval,
                    log_path=self.log_dir / f"ping_probe_{p['src']}_{p['dst']}.log",
                    t0_monotonic=self.t0,
                )
                pcmd = probe.start()
                probe.label = f"{p['src']}->{p['dst']}"
                self.probes.append(probe)
                self.events.emit("probe_start", path=probe.label, cmd=pcmd)
                print(f"[run0] ping probe {probe.label}: {pcmd}")

        # --- measurement phase ---
        self._wait_until(self.t0 + 0.5 + traffic_dur + 2.0,
                         duration_guard=traffic_dur, label="measurement")

        self.events.emit("traffic_stop")
        print("[run0] measurement duration elapsed")

        # --- quiet period, then close the measurement window ---
        # Traffic has stopped but capture and counters are still running. Letting the
        # link drain before closing the window means no packet can be in flight across
        # the boundary, so pcap and counters cover an identical, settled interval.
        quiet = float((self.cfg.get("measurement") or {}).get("quiet_period_s", 1.0))
        if quiet > 0:
            time.sleep(quiet)
        self.window_close_epoch = time.time()
        self.events.emit("measurement_window_close", epoch=self.window_close_epoch,
                         quiet_period_s=quiet)
        print(f"[run0] measurement window closed after {quiet}s quiet period")

    def collect_artifacts(self):
        """Stop producers and write their artifacts.

        STOP ORDER (changed from Run 0, and this is the point of the change):
            traffic -> probe -> CAPTURES -> counter sampler -> host metrics

        Run 0 stopped the counter sampler BEFORE tcpdump, so tcpdump kept capturing
        packets after the final counter read -- producing the 110-byte mismatch on
        s1-eth1. Stopping captures first means the sampler's last read happens after
        tcpdump has already closed its file, so the counter series can only ever be a
        superset of the captured interval, never a subset. Combined with the quiet
        period and the explicit window, the two now cover the same settled interval.
        """
        # traffic
        if self.traf is not None:
            proc_state = self.traf.stop_all()
            gen_stats = self.traf.read_stats()
            (self.raw / "generator_stats.json").write_text(
                json.dumps({"processes": proc_state, **gen_stats}, indent=2), encoding="utf-8")
            write_table(self.raw / "offered_load",
                        traffic_mod.OFFERED_LOAD_COLUMNS,
                        self.traf.build_offered_load_rows())
            for fid, st in (gen_stats.get("per_flow") or {}).items():
                s, k = st.get("sender", {}), st.get("sink", {})
                print(f"[run0] flow {fid}: sent {s.get('actual_packets_sent')} "
                      f"(src_port {s.get('src_port_actual')}, "
                      f"achieved {s.get('achieved_pps')} pps, "
                      f"late_ticks {s.get('late_ticks')}); "
                      f"sink received {k.get('packets_received')}")

        # probes (before captures, so their ICMP is inside the captured interval)
        if self.probes:
            all_rows, summaries = [], {}
            for probe in self.probes:
                pstate = probe.stop()
                prows, psummary = probe.parse()
                for row in prows:
                    row["path"] = probe.label
                all_rows += prows
                summaries[probe.label] = {"process": pstate, **psummary}
                print(f"[run0] ping probe {probe.label}: {psummary.get('samples')} samples, "
                      f"rtt min={psummary.get('rtt_min_ms')} avg={psummary.get('rtt_avg_ms')} "
                      f"max={psummary.get('rtt_max_ms')} ms  "
                      f"loss={psummary.get('packet_loss_percent')}%")
            write_table(self.raw / "probes" / "ping_rtt",
                        probes_mod.PROBE_COLUMNS + ["path"], all_rows)
            (self.raw / "probes" / "ping_summary.json").write_text(
                json.dumps(summaries, indent=2), encoding="utf-8")

        # CAPTURES BEFORE SAMPLER -- see docstring above
        if self.caps is not None:
            self.caps.stop_all()
            records = [c.as_record() for c in self.caps.captures]
            (self.raw / "capture_stats.json").write_text(
                json.dumps(records, indent=2), encoding="utf-8")
            for rec in records:
                st = rec["stats"]
                print(f"[run0] pcap {rec['iface']}: {rec['pcap_bytes']} bytes, "
                      f"captured={st.get('packets_captured')} "
                      f"dropped_by_kernel={st.get('packets_dropped_by_kernel')} "
                      f"exit={rec['exit_status']}")

        # sampler
        if self.sampler is not None:
            stopped = self.sampler.stop()
            path = write_table(self.raw / "counters_100ms" / "iface_counters_100ms",
                               counters_mod.COLUMNS, self.sampler.rows)
            if self.sampler.errors:
                (self.log_dir / "counter_sampler_errors.json").write_text(
                    json.dumps(self.sampler.errors, indent=2), encoding="utf-8")
            print(f"[run0] counter sampler stopped={stopped}, {len(self.sampler.rows)} rows -> {path.name}")

        # host metrics
        if self.hostmon is not None:
            hstopped = self.hostmon.stop()
            write_table(self.raw / "host_metrics" / "host_metrics",
                        host_metrics_mod.HOST_METRIC_COLUMNS, self.hostmon.rows)
            hsum = self.hostmon.summary()
            (self.raw / "host_metrics" / "host_metrics_summary.json").write_text(
                json.dumps(hsum, indent=2), encoding="utf-8")
            print(f"[run0] host metrics stopped={hstopped}, {len(self.hostmon.rows)} samples; "
                  f"cpu mean={hsum.get('cpu_percent_mean')}% max={hsum.get('cpu_percent_max')}%")

        # measurement window, recorded for the validator
        (self.raw / "measurement_window.json").write_text(json.dumps({
            "window_open_epoch": self.window_open_epoch,
            "window_close_epoch": self.window_close_epoch,
            "window_duration_s": (round(self.window_close_epoch - self.window_open_epoch, 6)
                                  if self.window_open_epoch and self.window_close_epoch else None),
            "warmup_s_configured": self.cfg["run"].get("warmup_s", 0),
            "measurement_duration_s_configured": self.cfg["run"]["duration_s"],
            "quiet_period_s": (self.cfg.get("measurement") or {}).get("quiet_period_s", 1.0),
            "note": "Traffic runs for warmup_s + duration_s. The window opens only "
                    "after warm-up, so packets generated during warm-up fall outside "
                    "it. pcap byte accounting and counter deltas are compared over "
                    "this interval only; see collect_artifacts docstring.",
        }, indent=2), encoding="utf-8")

        if self.events is not None:
            self.events.emit("run_end", interrupted=self.interrupted)

    def finalize_manifest(self):
        self.cfg["run"]["utc_end"] = datetime.now(timezone.utc).isoformat()
        _, digest = manifest_mod.write(self.cfg, self.run_dir)
        print(f"[run0] manifest.sha256 = {digest[:16]}...")
        readme = self.run_dir / "README.md"
        topo = self.cfg.get("topology") or {}
        run = self.cfg["run"]
        lines = [
            f"# {run['id']}",
            "",
            "CALIBRATION run -- not research data.",
            "",
            f"Topology: {topo.get('name', 'run0')} (kind={topo.get('kind', 'single_switch')})",
        ]
        if self.cfg.get("routers"):
            lines.append(f"{len(self.cfg['routers'])} routers, "
                         f"{len(self.cfg.get('access_links') or [])} hosts, "
                         f"{len(self.cfg.get('core_links') or [])} core links; "
                         f"routing profile {self.cfg['routing']['active_profile']}.")
        lines += [
            "",
            f"Warm-up {run.get('warmup_s', 0)} s (traffic flowing, NOT measured), then "
            f"{run['duration_s']} s measured; total traffic {run.get('traffic_duration_s')} s.",
            "",
            "Flows (expectations are for the MEASUREMENT WINDOW only):",
        ]
        for f in (self.cfg.get("flows") or []):
            lines.append(
                f"  {f['id']}: {f['sender']}:{f.get('source_port', 0)} -> "
                f"{f['receiver']}:{f['dst_port']}  {f['packets_per_second']} pps x "
                f"{f['payload_bytes']} B  = {f['intended_wire_bps']:,} bps wire; "
                f"{f['intended_packets_total']:,} packets in-window, "
                f"{f['intended_packets_warmup']:,} excluded as warm-up; "
                f"links {f.get('expected_core_links', [])}")
        for lid, e in sorted((self.cfg.get("link_expectations") or {}).items()):
            if e["flows"]:
                lines.append(f"  link {lid} = {'+'.join(e['flows'])}: "
                             f"{e['intended_wire_bps']:,} bps, "
                             f"utilization {e['expected_utilization']:.4f}")
        lines += ["", f"Started {run['utc_start']}, ended {run['utc_end']}.", ""]
        readme.write_text("\n".join(lines), encoding="utf-8")

    def teardown(self):
        if self.net is not None:
            try:
                self.net.stop()
                print("[run0] Mininet stopped")
            except Exception as exc:                            # noqa: BLE001
                print(f"[run0] WARNING: net.stop() raised: {exc}")
        try:
            p = subprocess.run(["mn", "-c"], capture_output=True, text=True, timeout=60)
            print(f"[run0] mn -c completed (rc={p.returncode})")
            (self.log_dir / "mn_cleanup.log").write_text(
                (p.stdout or "") + (p.stderr or ""), encoding="utf-8")
        except Exception as exc:                                # noqa: BLE001
            print(f"[run0] WARNING: mn -c failed: {exc}")

    def run(self):
        self._install_signal_handlers()
        self.prepare()
        try:
            mapping = self.build_network()
            self.execute(mapping)
        except KeyboardInterrupt:
            print("[run0] interrupted - collecting whatever exists")
        except Exception as exc:                                # noqa: BLE001
            print(f"[run0] ERROR: {exc}")
            import traceback
            traceback.print_exc()
            (self.log_dir / "runner_error.log").write_text(
                traceback.format_exc(), encoding="utf-8")
        finally:
            try:
                self.collect_artifacts()
            finally:
                self.finalize_manifest()
                self.teardown()
        return self.run_dir


def main():
    ap = argparse.ArgumentParser(description="Run 0 smoke test")
    ap.add_argument("--config", required=True)
    args = ap.parse_args()

    if os.geteuid() != 0:
        print("ERROR: Run 0 requires root (Mininet creates namespaces, veths and bridges).")
        print("       Use: wsl -d Ubuntu -u root -- python3 .../run0.py --config ...")
        return 2

    runner = Runner(Path(args.config))
    run_dir = runner.run()

    # Multi-link topologies need per-link attribution checks that the single-switch
    # validator has no concept of; pick the validator from the config, not by hand.
    if (runner.cfg.get("topology") or {}).get("kind") == "routed_static":
        from validate_run1 import validate as validate_fn
    else:
        validate_fn = validate
    result = validate_fn(run_dir)
    print(result.render())
    (run_dir / "validation.txt").write_text(result.render(), encoding="utf-8")
    (run_dir / "validation.json").write_text(
        json.dumps(result.checks, indent=2), encoding="utf-8")
    return 0 if result.passed else 1


if __name__ == "__main__":
    sys.exit(main())
