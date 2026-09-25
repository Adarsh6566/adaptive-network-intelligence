"""tcpdump capture supervision.

Interfaces inside Mininet host namespaces are captured via node.popen(), which runs
tcpdump inside that namespace. Root-namespace interfaces (the LinuxBridge switch
ports) use a plain subprocess.

tcpdump is stopped with SIGTERM, never SIGKILL: on SIGTERM it flushes its buffer and
prints capture statistics to stderr. Those statistics are the fidelity metric for the
ground truth -- "N packets dropped by kernel" is how you learn the capture is
incomplete. Killing it discards both the tail of the file and the numbers.

stderr goes to a per-interface log file rather than a pipe, so a full pipe buffer can
never deadlock the supervisor, and the raw output is preserved in the run directory.
"""

import re
import signal
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

_STAT_PATTERNS = {
    "packets_captured": re.compile(r"(\d+)\s+packets captured"),
    "packets_received_by_filter": re.compile(r"(\d+)\s+packets received by filter"),
    "packets_dropped_by_kernel": re.compile(r"(\d+)\s+packets dropped by kernel"),
}


class Capture:
    def __init__(self, iface, node_name, pcap_path, log_path, cmd, proc, started_utc, t_run_s):
        self.iface = iface
        self.node_name = node_name
        self.pcap_path = Path(pcap_path)
        self.log_path = Path(log_path)
        self.cmd = cmd
        self.proc = proc
        self.started_utc = started_utc
        self.t_start_run_s = t_run_s
        self.stopped_utc = None
        self.t_stop_run_s = None
        self.exit_status = None
        self.stats = {}
        self.stop_method = None

    def as_record(self) -> dict:
        return {
            "iface": self.iface,
            "node": self.node_name,
            "pcap": str(self.pcap_path),
            "pcap_bytes": self.pcap_path.stat().st_size if self.pcap_path.exists() else None,
            "stderr_log": str(self.log_path),
            "command": " ".join(self.cmd),
            "started_utc": self.started_utc,
            "stopped_utc": self.stopped_utc,
            "t_start_run_s": self.t_start_run_s,
            "t_stop_run_s": self.t_stop_run_s,
            "exit_status": self.exit_status,
            "stop_method": self.stop_method,
            "stats": self.stats or {
                "packets_captured": None,
                "packets_received_by_filter": None,
                "packets_dropped_by_kernel": None,
                "status": "unavailable",
                "reason": "tcpdump produced no parseable statistics",
            },
        }


class CaptureManager:
    def __init__(self, cfg, pcap_dir: Path, log_dir: Path, nodes: dict, t0_monotonic: float):
        self.cfg = cfg
        self.pcap_dir = Path(pcap_dir)
        self.log_dir = Path(log_dir)
        self.nodes = nodes                      # node name -> Mininet node (hosts only)
        self._t0 = t0_monotonic
        self.captures = []
        self.pcap_dir.mkdir(parents=True, exist_ok=True)
        self.log_dir.mkdir(parents=True, exist_ok=True)

    def start_all(self, monitored: list):
        snaplen = self.cfg["capture"]["snaplen"]
        bufkb = self.cfg["capture"]["buffer_kb"]
        for m in monitored:
            iface = m["iface"]
            pcap = self.pcap_dir / f"{iface}.pcap"
            log = self.log_dir / f"tcpdump_{iface}.log"
            cmd = [
                "tcpdump",
                "-i", iface,
                "-s", str(snaplen),      # Part A calibration snaplen; original length is preserved
                "-n",                    # no DNS lookups (they would stall and add traffic)
                "-B", str(bufkb),        # larger kernel buffer -> fewer drops
                "-U",                    # packet-buffered write, so the file grows observably
                "-w", str(pcap),
            ]
            logfh = log.open("wb")
            node = self.nodes.get(m["node"])
            if node is not None and m["ns_pid"] is not None:
                proc = node.popen(cmd, stdout=subprocess.DEVNULL, stderr=logfh)
            else:
                proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=logfh)
            self.captures.append(Capture(
                iface=iface, node_name=m["node"], pcap_path=pcap, log_path=log,
                cmd=cmd, proc=proc,
                started_utc=datetime.now(timezone.utc).isoformat(),
                t_run_s=round(time.monotonic() - self._t0, 6),
            ))
        return self.captures

    def wait_ready(self, timeout=10.0) -> dict:
        """Wait until every pcap file exists. tcpdump must be listening before traffic."""
        deadline = time.monotonic() + timeout
        pending = {c.iface for c in self.captures}
        while pending and time.monotonic() < deadline:
            for c in self.captures:
                if c.iface in pending and c.pcap_path.exists():
                    pending.discard(c.iface)
            if pending:
                time.sleep(0.1)
        return {"ready": not pending, "not_ready": sorted(pending)}

    def check_alive(self) -> list:
        """Return interfaces whose tcpdump died early. Never silently ignored."""
        return [c.iface for c in self.captures if c.proc.poll() is not None]

    def stop_all(self, grace=8.0):
        for c in self.captures:
            if c.proc.poll() is None:
                try:
                    c.proc.send_signal(signal.SIGTERM)
                    c.stop_method = "SIGTERM"
                except Exception:                              # noqa: BLE001
                    c.stop_method = "SIGTERM-failed"
            else:
                c.stop_method = "already-exited"
        deadline = time.monotonic() + grace
        for c in self.captures:
            remaining = max(0.1, deadline - time.monotonic())
            try:
                c.proc.wait(timeout=remaining)
            except subprocess.TimeoutExpired:
                c.proc.kill()
                c.stop_method = "SIGKILL-after-timeout"
                try:
                    c.proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    pass
            c.exit_status = c.proc.returncode
            c.stopped_utc = datetime.now(timezone.utc).isoformat()
            c.t_stop_run_s = round(time.monotonic() - self._t0, 6)
        time.sleep(0.3)                          # let stderr land on disk
        for c in self.captures:
            c.stats = self._parse_stats(c.log_path)
        return self.captures

    @staticmethod
    def _parse_stats(log_path: Path) -> dict:
        try:
            text = log_path.read_text(encoding="utf-8", errors="replace")
        except Exception as exc:                               # noqa: BLE001
            return {"status": "unavailable", "reason": f"cannot read {log_path}: {exc}"}
        stats, missing = {}, []
        for key, pat in _STAT_PATTERNS.items():
            m = pat.search(text)
            if m:
                stats[key] = int(m.group(1))
            else:
                stats[key] = None
                missing.append(key)
        stats["status"] = "ok" if not missing else "partial"
        if missing:
            stats["missing_fields"] = missing
        return stats
