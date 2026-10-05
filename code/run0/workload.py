"""Layered workload orchestration (Stage 3 Part A).

Presents the same interface as TrafficRunner -- build_offered_load_rows, start_sink,
start_sender, sender_alive, dead_senders, stop_all, read_stats -- so run0.py selects
between them from config and the frozen Stage 2 path is not touched.

TrafficRunner is NOT extended because the two have genuinely different contracts.
TrafficRunner's demand is one constant per flow for the whole run, and its correctness
argument rests on that: intended bytes are pps x wire x duration, checkable by hand.
A layered workload's demand is a per-second schedule over eight UDP streams plus
thousands of TCP transfers, and bolting that onto the CBR runner would make the
Stage 2 calibration path depend on code it does not need.

PROCESS MODEL. One process per UDP stream, one TCP server per listening port, one
short-TCP client per source host, one process per long-TCP flow. On the pilot config
that is 8 + 8 + 3 + 4 = 23 processes across 5 namespaces. Each is a dumb replayer of a
schedule computed before the run, so the generating process lives in one place
(workload_schedule.py) and nothing decides anything at run time.
"""

import json
import subprocess
from pathlib import Path

import workload_schedule as wsched

OFFERED_LOAD_COLUMNS = [
    "t_start_s", "t_end_s", "phase", "in_measurement_window",
    "layer", "stream_id", "src_host", "dst_host", "src_ip", "dst_ip",
    "src_port", "dst_port", "protocol", "payload_bytes", "wire_bytes_per_packet",
    "intended_pps", "intended_packets", "intended_wire_bps",
]


class WorkloadRunner:
    # The runner carries its own column set. The offered-load table has a different
    # shape from the CBR one -- it is per stream per step and names the layer -- and
    # the writer must take the columns from whichever runner produced the rows.
    offered_load_columns = OFFERED_LOAD_COLUMNS

    def __init__(self, cfg, nodes, code_dir: Path, work_dir: Path, log_dir: Path):
        self.cfg = cfg
        self.nodes = nodes
        self.code_dir = Path(code_dir)
        self.work_dir = Path(work_dir)
        self.log_dir = Path(log_dir)
        self.work_dir.mkdir(parents=True, exist_ok=True)
        self.log_dir.mkdir(parents=True, exist_ok=True)

        self.sched = wsched.build(cfg)
        self.udp_procs = {}
        self.tcp_server_procs = {}
        self.tcp_client_procs = {}
        self._logs = []
        self.flows = []            # kept empty: this runner has no CBR "flows"

    # ------------------------------------------------------------------ schedule
    def write_schedule(self, out_dir: Path) -> dict:
        """Persist the schedule and its intended-demand summary.

        Written before traffic starts. This file, not any measurement, is the record
        of what the workload was asked to do.
        """
        out_dir = Path(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "workload_schedule.json").write_text(
            json.dumps(self.sched), encoding="utf-8")
        summary = wsched.summarise(self.sched)
        (out_dir / "workload_intended.json").write_text(
            json.dumps(summary, indent=2), encoding="utf-8")
        return summary

    def build_offered_load_rows(self) -> list:
        """One row per UDP stream per step. TCP is excluded on purpose: its offered
        load is a request, not a guarantee, so putting it in the same table as
        open-loop UDP demand would conflate two different kinds of quantity. TCP
        intent lives in the schedule file instead."""
        warm = int(self.cfg["run"].get("warmup_s", 0))
        step = float((self.cfg.get("workload") or {}).get("step_s", 1.0))
        rows = []
        for s in self.sched.get("udp_streams", []):
            wire = s["payload_bytes"] + 8 + 20 + 14
            for i, pps in enumerate(s["pps_by_step"]):
                rows.append({
                    "t_start_s": round(i * step, 3),
                    "t_end_s": round((i + 1) * step, 3),
                    "phase": "measurement" if i >= warm else "warmup",
                    "in_measurement_window": i >= warm,
                    "layer": s["layer"], "stream_id": s["id"],
                    "src_host": s["src"], "dst_host": s["dst"],
                    "src_ip": s["src_ip"], "dst_ip": s["dst_ip"],
                    "src_port": s["src_port"], "dst_port": s["dst_port"],
                    "protocol": "UDP",
                    "payload_bytes": s["payload_bytes"],
                    "wire_bytes_per_packet": wire,
                    "intended_pps": round(pps, 4),
                    "intended_packets": int(round(pps * step)),
                    "intended_wire_bps": round(pps * wire * 8, 1),
                })
        return rows

    # ------------------------------------------------------------------ helpers
    def _host_ip(self, host_name):
        """Same contract as TrafficRunner._host_ip, and needed for the same reason:
        run0.py's probe setup asks the runner to resolve a host name, and a
        multi-interface node's .IP() returns whichever interface Mininet happens to
        consider first. The access-link declaration is the authoritative address."""
        for al in (self.cfg.get("access_links") or []):
            if al["host"]["node"] == host_name:
                return al["host"]["ip"].split("/")[0]
        return self.nodes[host_name].IP()

    def _open_log(self, name):
        fh = (self.log_dir / name).open("wb")
        self._logs.append(fh)
        return fh

    def _spec_path(self, name):
        return self.work_dir / f"schedule_{name}.json"

    def _stats_path(self, name):
        return self.work_dir / f"stats_{name}.json"

    # ------------------------------------------------------------------ sinks
    def start_sink(self, duration_s: float):
        """UDP sinks are not started. The UDP layers are open-loop and their delivery
        is measured from the capture, not from an application counter; a sink per
        stream would add 8 processes that tell us nothing the PCAP does not.

        TCP servers ARE started here, because without a listener a TCP connection
        does not exist at all.
        """
        cmds = {}
        for host, port in self._server_endpoints():
            name = f"tcpsrv_{host}_{port}"
            cmd = ["python3", str(self.code_dir / "tcp_server.py"),
                   "--port", str(port),
                   "--duration-s", str(duration_s + 15.0),
                   "--stats-out", str(self._stats_path(name))]
            log = self._open_log(f"{name}.log")
            self.tcp_server_procs[name] = self.nodes[host].popen(
                cmd, stdout=log, stderr=subprocess.STDOUT)
            cmds[name] = cmd
        return cmds

    def _server_endpoints(self):
        """(host, port) listeners needed. Derived from the schedule so a config change
        cannot leave a transfer aimed at a port nobody is listening on."""
        eps = set()
        for t in self.sched.get("tcp_short", []):
            eps.add((t["dst"], t["server_port"]))
        for f in self.sched.get("tcp_long", []):
            eps.add((f["dst"], f["server_port"]))
        return sorted(eps)

    # ------------------------------------------------------------------ senders
    def start_sender(self, duration_s: float):
        cmds = {}

        for s in self.sched.get("udp_streams", []):
            spec = {"payload_bytes": s["payload_bytes"],
                    "step_s": self.sched["meta"]["step_s"],
                    "pps_by_step": s["pps_by_step"],
                    "dst_ip": s["dst_ip"], "dst_port": s["dst_port"],
                    "src_port": s["src_port"], "layer": s["layer"]}
            self._spec_path(s["id"]).write_text(json.dumps(spec), encoding="utf-8")
            cmd = ["python3", str(self.code_dir / "workload_udp.py"),
                   "--schedule", str(self._spec_path(s["id"])),
                   "--stream-id", s["id"], "--seed", str(s["seed"]),
                   "--stats-out", str(self._stats_path(s["id"]))]
            log = self._open_log(f"udp_{s['id']}.log")
            self.udp_procs[s["id"]] = self.nodes[s["src"]].popen(
                cmd, stdout=log, stderr=subprocess.STDOUT)
            cmds[s["id"]] = cmd

        # Short TCP: one client per source host, carrying that host's transfers.
        by_src = {}
        for t in self.sched.get("tcp_short", []):
            by_src.setdefault(t["src"], []).append(t)
        for src, items in sorted(by_src.items()):
            name = f"short_{src}"
            spec = {"dst_ip_by_port": {str(t["server_port"]): t["dst_ip"] for t in items},
                    "transfers": [{"index": t["index"], "t_start_s": t["t_start_s"],
                                   "bytes": t["bytes"],
                                   "server_port": t["server_port"]} for t in items]}
            self._spec_path(name).write_text(json.dumps(spec), encoding="utf-8")
            cmd = ["python3", str(self.code_dir / "tcp_client.py"),
                   "--schedule", str(self._spec_path(name)), "--mode", "short",
                   "--client-id", name, "--stats-out", str(self._stats_path(name))]
            log = self._open_log(f"{name}.log")
            self.tcp_client_procs[name] = self.nodes[src].popen(
                cmd, stdout=log, stderr=subprocess.STDOUT)
            cmds[name] = cmd

        for f in self.sched.get("tcp_long", []):
            name = f["id"]
            # start_delay_s is the schedule's own t_start_s, handed to the client to
            # SLEEP. duration_s is what remains after it, so the flows start staggered
            # and all stop together at traffic end. Previously only the duration was
            # reduced, so they started together and stopped staggered -- which left the
            # final bins of the measurement window missing 15-22 s of long-flow load.
            spec = {"dst_ip": f["dst_ip"], "server_port": f["server_port"],
                    "target_bps": f["target_bps"],
                    "start_delay_s": f["t_start_s"],
                    "duration_s": max(1.0, duration_s - f["t_start_s"])}
            self._spec_path(name).write_text(json.dumps(spec), encoding="utf-8")
            cmd = ["python3", str(self.code_dir / "tcp_client.py"),
                   "--schedule", str(self._spec_path(name)), "--mode", "long",
                   "--client-id", name, "--stats-out", str(self._stats_path(name))]
            log = self._open_log(f"{name}.log")
            self.tcp_client_procs[name] = self.nodes[f["src"]].popen(
                cmd, stdout=log, stderr=subprocess.STDOUT)
            cmds[name] = cmd

        return cmds

    # ------------------------------------------------------------------ liveness
    def sender_alive(self) -> bool:
        """True while every UDP stream is alive.

        UDP streams only. A short-TCP client legitimately exits when its last
        scheduled transfer completes, and a long flow can be killed by the network;
        treating either as fatal would abort runs that are behaving correctly. The
        UDP layers, being open-loop and schedule-bound, must run to the end -- if one
        dies the offered-load record no longer describes what happened.
        """
        return bool(self.udp_procs) and all(
            p.poll() is None for p in self.udp_procs.values())

    def dead_senders(self) -> list:
        return [k for k, p in self.udp_procs.items() if p.poll() is not None]

    def stop_all(self, grace=8.0):
        result = {}
        groups = (("udp", self.udp_procs), ("tcp_client", self.tcp_client_procs),
                  ("tcp_server", self.tcp_server_procs))
        for kind, procs in groups:
            for name, proc in procs.items():
                key = f"{kind}:{name}"
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=grace)
                        result[key] = {"state": "terminated", "returncode": proc.returncode}
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        result[key] = {"state": "killed", "returncode": proc.returncode}
                else:
                    result[key] = {"state": "exited", "returncode": proc.returncode}
        for fh in self._logs:
            if not fh.closed:
                fh.close()
        return result

    def read_stats(self) -> dict:
        def _load(name):
            try:
                return json.loads(self._stats_path(name).read_text(encoding="utf-8"))
            except Exception as exc:                            # noqa: BLE001
                return {"status": "unavailable", "reason": str(exc)}

        out = {"udp_streams": {}, "tcp_short": {}, "tcp_long": {}, "tcp_servers": {}}
        for s in self.sched.get("udp_streams", []):
            out["udp_streams"][s["id"]] = _load(s["id"])
        for name in sorted(self.tcp_client_procs):
            key = "tcp_long" if name.startswith("long") else "tcp_short"
            out[key][name] = _load(name)
        for name in sorted(self.tcp_server_procs):
            out["tcp_servers"][name] = _load(name)

        # per_step_sent is large (one int per second per stream); kept out of the
        # summary and written separately so generator_stats.json stays readable.
        #
        # Every stream is kept, including ones whose stats file is missing. The
        # previous version built a dict of only the streams that HAD per_step_sent and
        # then replaced the whole mapping with it, so a stream that died before writing
        # its stats disappeared from generator_stats.json instead of appearing there as
        # unavailable -- deleting exactly the evidence that something went wrong.
        trimmed = {}
        for sid, st in out["udp_streams"].items():
            if isinstance(st, dict) and "per_step_sent" in st:
                trimmed[sid] = {k: v for k, v in st.items() if k != "per_step_sent"}
                (self.work_dir / f"per_step_{sid}.json").write_text(
                    json.dumps(st["per_step_sent"]), encoding="utf-8")
            else:
                trimmed[sid] = st
        out["udp_streams"] = trimmed
        out["per_flow"] = {}       # shape compatibility with existing validators
        return out
