"""CBR UDP traffic orchestration and the offered-load record.

The offered-load record is the generator's INTENDED demand, written independently of
anything measured. It is the only ground truth about demand as opposed to outcome --
and for a calibration run it is what every measured artifact gets compared against.
"""

import json
import subprocess
import time
from pathlib import Path

OFFERED_LOAD_COLUMNS = [
    "t_start_s", "t_end_s", "phase", "in_measurement_window",
    "flow_id", "src_host", "dst_host", "src_ip", "src_port", "dst_ip", "dst_port",
    "protocol", "payload_bytes", "wire_bytes_per_packet",
    "intended_pps", "intended_packets", "intended_payload_bps", "intended_wire_bps",
]


class TrafficRunner:
    def __init__(self, cfg, nodes, code_dir: Path, work_dir: Path, log_dir: Path):
        self.cfg = cfg
        self.nodes = nodes
        self.code_dir = Path(code_dir)
        self.work_dir = Path(work_dir)
        self.log_dir = Path(log_dir)
        self.work_dir.mkdir(parents=True, exist_ok=True)
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self.flows = cfg.get("flows") or []
        self.sender_procs = {}        # flow id -> Popen
        self.sink_procs = {}          # flow id -> Popen
        self._logs = []
        # Kept so single-flow callers and existing artifact paths behave as before.
        self.sender_stats_path = self.work_dir / "sender_stats.json"
        self.sink_stats_path = self.work_dir / "sink_stats.json"

    def _stats_path(self, flow_id, which):
        if len(self.flows) == 1:
            return self.sender_stats_path if which == "sender" else self.sink_stats_path
        return self.work_dir / f"{which}_stats_{flow_id}.json"

    def build_offered_load_rows(self) -> list:
        """One row per 1 s interval of intended demand, covering warm-up AND measurement.

        Warm-up intervals are recorded rather than omitted: the generator really did
        offer that load, and a record that silently starts at the measurement window
        would misrepresent what the network was doing. The `phase` and
        `in_measurement_window` columns say which rows are valid experiment data.
        """
        warm = int(self.cfg["run"].get("warmup_s", 0))
        dur = int(self.cfg["run"]["duration_s"])
        rows = []
        for f in self.flows:
            wire = f["wire_bytes_per_packet"]
            pps = f["packets_per_second"]
            src_ip = self._host_ip(f["sender"])
            dst_ip = self._host_ip(f["receiver"])
            for sec in range(warm + dur):
                in_window = sec >= warm
                rows.append({
                    "t_start_s": sec,
                    "t_end_s": sec + 1,
                    "phase": "measurement" if in_window else "warmup",
                    "in_measurement_window": in_window,
                    "flow_id": f["id"],
                    "src_host": f["sender"],
                    "dst_host": f["receiver"],
                    "src_ip": src_ip,
                    "src_port": f.get("source_port", 0),
                    "dst_ip": dst_ip,
                    "dst_port": f["dst_port"],
                    "protocol": "UDP",
                    "payload_bytes": f["payload_bytes"],
                    "wire_bytes_per_packet": wire,
                    "intended_pps": pps,
                    "intended_packets": pps,
                    "intended_payload_bps": f["payload_bytes"] * pps * 8,
                    "intended_wire_bps": wire * pps * 8,
                })
        return rows

    def _open_log(self, name):
        fh = (self.log_dir / name).open("wb")
        self._logs.append(fh)
        return fh

    def start_sink(self, duration_s: float):
        """One sink per flow. Two flows may share a receiver (A and C both end at h3),
        so each binds its own destination port and gets its own process."""
        cmds = {}
        for f in self.flows:
            recv = self.nodes[f["receiver"]]
            cmd = [
                "python3", str(self.code_dir / "udp_sink.py"),
                "--port", str(f["dst_port"]),
                "--duration-s", str(duration_s),
                "--stats-out", str(self._stats_path(f["id"], "sink")),
            ]
            log = self._open_log(f"udp_sink_{f['id']}.log")
            self.sink_procs[f["id"]] = recv.popen(cmd, stdout=log, stderr=subprocess.STDOUT)
            cmds[f["id"]] = cmd
        return cmds

    def start_sender(self, duration_s: float):
        cmds = {}
        for f in self.flows:
            send = self.nodes[f["sender"]]
            dst_ip = self._host_ip(f["receiver"])
            cmd = [
                "python3", str(self.code_dir / "udp_sender.py"),
                "--dst-ip", dst_ip,
                "--dst-port", str(f["dst_port"]),
                # Fixed source port -> stable 5-tuple across runs (0 = ephemeral).
                "--src-port", str(f.get("source_port", 0)),
                "--payload-bytes", str(f["payload_bytes"]),
                "--pps", str(f["packets_per_second"]),
                "--duration-s", str(duration_s),
                "--seed", str(self.cfg["run"]["seed"]),
                "--flow-id", f["id"],
                "--stats-out", str(self._stats_path(f["id"], "sender")),
            ]
            log = self._open_log(f"udp_sender_{f['id']}.log")
            self.sender_procs[f["id"]] = send.popen(cmd, stdout=log, stderr=subprocess.STDOUT)
            cmds[f["id"]] = cmd
        return cmds

    def _host_ip(self, host_name):
        """Prefer the address declared for the host's access link; a multi-interface
        node's `.IP()` is whichever interface Mininet happens to consider first."""
        for al in (self.cfg.get("access_links") or []):
            if al["host"]["node"] == host_name:
                return al["host"]["ip"].split("/")[0]
        return self.nodes[host_name].IP()

    def sender_alive(self) -> bool:
        """True only while EVERY sender is alive: one dying mid-run invalidates the
        link-accounting arithmetic, so it must abort the run rather than skew it."""
        return bool(self.sender_procs) and all(
            p.poll() is None for p in self.sender_procs.values())

    def dead_senders(self) -> list:
        return [fid for fid, p in self.sender_procs.items() if p.poll() is not None]

    def stop_all(self, grace=5.0):
        result = {}
        for kind, procs in (("sender", self.sender_procs), ("sink", self.sink_procs)):
            for fid, proc in procs.items():
                key = f"{kind}:{fid}"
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
        def _load(path, label):
            try:
                return json.loads(Path(path).read_text(encoding="utf-8"))
            except Exception as exc:                            # noqa: BLE001
                return {"status": "unavailable", "reason": f"{label}: {exc}"}
        out = {"per_flow": {}}
        for f in self.flows:
            out["per_flow"][f["id"]] = {
                "sender": _load(self._stats_path(f["id"], "sender"), f"sender {f['id']}"),
                "sink": _load(self._stats_path(f["id"], "sink"), f"sink {f['id']}"),
            }
        if len(self.flows) == 1:                  # legacy shape for Run 0 validation
            only = self.flows[0]["id"]
            out["sender"] = out["per_flow"][only]["sender"]
            out["sink"] = out["per_flow"][only]["sink"]
        return out
