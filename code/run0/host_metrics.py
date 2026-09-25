"""Host CPU / memory sampler.

NOTE: raw/host_metrics/ existed as an empty directory since Run 0 -- created but never
written. This module fills that gap.

Why it matters for THIS project specifically (docs/stage1/01-testbed-concepts.md):
every Mininet host, switch, traffic generator and tcpdump shares the host's CPUs. If
the machine saturates, a descheduled generator looks like a traffic dip and a starved
tcpdump silently drops packets -- artifacts that mimic both a behaviour change and an
observability change, with no label. Recording CPU per sample turns an invisible
confound into a filterable column.

CPU is derived from /proc/stat jiffie deltas between consecutive samples. The raw
cumulative fields are kept as well, so the derivation can be redone later.
"""

import threading
import time
from datetime import datetime, timezone
from pathlib import Path

HOST_METRIC_COLUMNS = [
    "t_run_s", "t_wall_utc", "sample_index",
    "cpu_percent", "cpu_user_pct", "cpu_system_pct", "cpu_iowait_pct",
    "cpu_total_jiffies", "cpu_idle_jiffies",
    "mem_total_kb", "mem_available_kb", "mem_used_percent",
    "loadavg_1m",
]

_STAT_FIELDS = ["user", "nice", "system", "idle", "iowait", "irq",
                "softirq", "steal", "guest", "guest_nice"]


def _read_cpu():
    with open("/proc/stat", "r", encoding="utf-8") as fh:
        line = fh.readline()
    vals = [int(v) for v in line.split()[1:]]
    d = dict(zip(_STAT_FIELDS, vals + [0] * (len(_STAT_FIELDS) - len(vals))))
    # guest time is already counted inside user/nice, so exclude it from the total
    total = sum(d[k] for k in ("user", "nice", "system", "idle", "iowait",
                               "irq", "softirq", "steal"))
    return d, total


def _read_mem():
    total = avail = None
    with open("/proc/meminfo", "r", encoding="utf-8") as fh:
        for line in fh:
            if line.startswith("MemTotal:"):
                total = int(line.split()[1])
            elif line.startswith("MemAvailable:"):
                avail = int(line.split()[1])
            if total is not None and avail is not None:
                break
    return total, avail


def _read_loadavg():
    try:
        with open("/proc/loadavg", "r", encoding="utf-8") as fh:
            return float(fh.readline().split()[0])
    except Exception:                                           # noqa: BLE001
        return None


class HostMetricsSampler(threading.Thread):
    def __init__(self, interval_s: float, t0_monotonic: float):
        super().__init__(daemon=True)
        self.interval = float(interval_s)
        self._t0 = t0_monotonic
        self._stop = threading.Event()
        self.rows = []
        self.errors = []

    def run(self):
        idx = 0
        prev_d, prev_total = _read_cpu()
        next_at = time.monotonic()
        while not self._stop.is_set():
            next_at += self.interval
            self._stop.wait(max(0.0, next_at - time.monotonic()))
            if self._stop.is_set():
                break
            try:
                d, total = _read_cpu()
                mem_total, mem_avail = _read_mem()
                dt_total = total - prev_total
                if dt_total > 0:
                    busy = dt_total - (d["idle"] - prev_d["idle"])
                    cpu_pct = round(100.0 * busy / dt_total, 3)
                    user_pct = round(100.0 * (d["user"] - prev_d["user"]) / dt_total, 3)
                    sys_pct = round(100.0 * (d["system"] - prev_d["system"]) / dt_total, 3)
                    io_pct = round(100.0 * (d["iowait"] - prev_d["iowait"]) / dt_total, 3)
                else:
                    cpu_pct = user_pct = sys_pct = io_pct = 0.0
                self.rows.append({
                    "t_run_s": round(time.monotonic() - self._t0, 6),
                    "t_wall_utc": datetime.now(timezone.utc).isoformat(),
                    "sample_index": idx,
                    "cpu_percent": cpu_pct,
                    "cpu_user_pct": user_pct,
                    "cpu_system_pct": sys_pct,
                    "cpu_iowait_pct": io_pct,
                    "cpu_total_jiffies": total,
                    "cpu_idle_jiffies": d["idle"],
                    "mem_total_kb": mem_total,
                    "mem_available_kb": mem_avail,
                    "mem_used_percent": round(100.0 * (mem_total - mem_avail) / mem_total, 3)
                    if mem_total else None,
                    "loadavg_1m": _read_loadavg(),
                })
                prev_d, prev_total = d, total
                idx += 1
            except Exception as exc:                            # noqa: BLE001
                self.errors.append({"sample_index": idx, "error": str(exc)})

    def stop(self, timeout=5.0):
        self._stop.set()
        self.join(timeout=timeout)
        return not self.is_alive()

    def summary(self) -> dict:
        if not self.rows:
            return {"status": "unavailable", "reason": "no samples collected"}
        cpu = [r["cpu_percent"] for r in self.rows]
        mem = [r["mem_used_percent"] for r in self.rows if r["mem_used_percent"] is not None]
        return {
            "status": "ok",
            "samples": len(self.rows),
            "cpu_percent_min": min(cpu),
            "cpu_percent_mean": round(sum(cpu) / len(cpu), 3),
            "cpu_percent_max": max(cpu),
            "mem_used_percent_max": max(mem) if mem else None,
        }
