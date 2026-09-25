"""Active RTT probing with ping.

NOTE: raw/probes/ existed as an empty directory since Run 0 -- the directory was
created but no collector was ever written. This module fills that gap. It is needed
now because verifying TCLink's configured delay requires an independent latency
measurement; counters and pcap byte totals say nothing about delay.

Probe rate is deliberately low (1 Hz). A probe adds traffic to the link being
measured, so the measurement perturbs the thing measured; at 1 Hz and ~98 wire bytes
per echo that is ~784 bps against a 20 Mbps link, i.e. negligible but non-zero.
"""

import re
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

PROBE_COLUMNS = ["t_run_s", "t_wall_utc", "src_host", "dst_ip", "icmp_seq", "ttl", "rtt_ms"]

# e.g. "64 bytes from 10.0.0.2: icmp_seq=1 ttl=64 time=40.2 ms"
_LINE = re.compile(r"icmp_seq=(\d+)\s+ttl=(\d+)\s+time=([\d.]+)\s*ms")
# e.g. "rtt min/avg/max/mdev = 40.123/40.456/40.789/0.123 ms"
_SUMMARY = re.compile(r"=\s*([\d.]+)/([\d.]+)/([\d.]+)/([\d.]+)\s*ms")
_LOSS = re.compile(r"(\d+)%\s+packet loss")


class PingProbe:
    """Runs `ping` inside the sender's namespace for the duration of the run."""

    def __init__(self, src_node, dst_ip, count, interval_s, log_path: Path, t0_monotonic: float):
        self.src_node = src_node
        self.dst_ip = dst_ip
        self.count = int(count)
        self.interval_s = float(interval_s)
        self.log_path = Path(log_path)
        self._t0 = t0_monotonic
        self.proc = None
        self._fh = None
        self.t_start_run_s = None

    def start(self):
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self._fh = self.log_path.open("wb")
        cmd = ["ping", "-n", "-c", str(self.count), "-i", str(self.interval_s), self.dst_ip]
        self.proc = self.src_node.popen(cmd, stdout=self._fh, stderr=subprocess.STDOUT)
        self.t_start_run_s = round(time.monotonic() - self._t0, 6)
        return " ".join(cmd)

    def stop(self, grace=5.0):
        if self.proc is None:
            return {"state": "never_started"}
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=grace)
                state = "terminated"
            except subprocess.TimeoutExpired:
                self.proc.kill()
                state = "killed"
        else:
            state = "exited"
        if self._fh and not self._fh.closed:
            self._fh.close()
        return {"state": state, "returncode": self.proc.returncode}

    def parse(self) -> tuple:
        """Return (rows, summary). Rows are per-echo; summary is ping's own stats."""
        try:
            text = self.log_path.read_text(encoding="utf-8", errors="replace")
        except Exception as exc:                                # noqa: BLE001
            return [], {"status": "unavailable", "reason": str(exc)}

        rows = []
        wall0 = datetime.now(timezone.utc)
        for m in _LINE.finditer(text):
            seq, ttl, rtt = int(m.group(1)), int(m.group(2)), float(m.group(3))
            # ping does not timestamp each echo; reconstruct from seq and interval.
            t_run = round(self.t_start_run_s + (seq - 1) * self.interval_s, 6)
            rows.append({
                "t_run_s": t_run,
                "t_wall_utc": wall0.isoformat(),
                "src_host": self.src_node.name,
                "dst_ip": self.dst_ip,
                "icmp_seq": seq,
                "ttl": ttl,
                "rtt_ms": rtt,
            })

        summary = {"status": "ok", "samples": len(rows)}
        sm = _SUMMARY.search(text)
        if sm:
            summary.update({
                "rtt_min_ms": float(sm.group(1)),
                "rtt_avg_ms": float(sm.group(2)),
                "rtt_max_ms": float(sm.group(3)),
                "rtt_mdev_ms": float(sm.group(4)),
            })
        else:
            summary["status"] = "partial"
            summary["reason"] = "ping summary line not found"
            if rows:
                vals = [r["rtt_ms"] for r in rows]
                summary.update({
                    "rtt_min_ms": min(vals),
                    "rtt_avg_ms": round(sum(vals) / len(vals), 3),
                    "rtt_max_ms": max(vals),
                })
        lm = _LOSS.search(text)
        summary["packet_loss_percent"] = int(lm.group(1)) if lm else None
        return rows, summary
