"""Kernel interface counter sampler (100 ms).

Reads /proc/net/dev for root-namespace interfaces and /proc/<pid>/net/dev for
interfaces inside Mininet host namespaces. Namespace interfaces do NOT appear in
root's /sys/class/net/, and going through `host.cmd()` would cost a shell round-trip
per sample; /proc/<pid>/net/dev is a plain file read. This matters beyond Run 0 --
in the Diamond-plus topology every monitored interface lives in a namespace.

Counters are CUMULATIVE since interface creation. This module records them raw.
Differencing, wrap handling and rate computation are deliberately NOT done here:
Stage 2 Part C models missed polls over the cumulative series, and a missed poll must
corrupt two intervals exactly as it does with real SNMP.

The recorded timestamp is a MEASURED instant, never a nominal k * 0.1 s. It is read
once per sampling tick, immediately before that tick's /proc reads, so every interface
in one sample_index shares it; for the second and later namespaces the true read
happens some tens of microseconds later. That is deliberate rather than overlooked --
a shared per-tick timestamp is what makes the cadence checks in validate_run1.py and
validate_workload.py meaningful (they difference the DISTINCT t_run_s values), and the
within-tick spread is three orders of magnitude below the 100 ms interval. What the
timestamp is NOT is per-interface-exact.
"""

import threading
import time
from datetime import datetime, timezone
from pathlib import Path

COLUMNS = [
    "t_run_s", "t_wall_utc", "sample_index", "iface", "node", "ns_pid",
    "rx_bytes", "rx_packets", "rx_errs", "rx_drop",
    "tx_bytes", "tx_packets", "tx_errs", "tx_drop",
]

# /proc/net/dev column order after the "iface:" prefix
_FIELDS = [
    "rx_bytes", "rx_packets", "rx_errs", "rx_drop", "rx_fifo", "rx_frame",
    "rx_compressed", "rx_multicast",
    "tx_bytes", "tx_packets", "tx_errs", "tx_drop", "tx_fifo", "tx_colls",
    "tx_carrier", "tx_compressed",
]


def _proc_path(ns_pid):
    return Path("/proc/net/dev") if ns_pid is None else Path(f"/proc/{ns_pid}/net/dev")


def _parse(text: str) -> dict:
    out = {}
    for line in text.splitlines()[2:]:          # skip two header lines
        if ":" not in line:
            continue
        name, _, rest = line.partition(":")
        vals = rest.split()
        if len(vals) < len(_FIELDS):
            continue
        out[name.strip()] = {f: int(v) for f, v in zip(_FIELDS, vals)}
    return out


class CounterSampler(threading.Thread):
    def __init__(self, monitored: list, interval_s: float, t0_monotonic: float):
        super().__init__(daemon=True)
        self.monitored = monitored
        self.interval = float(interval_s)
        self._t0 = t0_monotonic
        self._stop = threading.Event()
        self.rows = []
        self.errors = []
        # group by namespace so each /proc file is read once per tick
        self._by_ns = {}
        for m in monitored:
            self._by_ns.setdefault(m["ns_pid"], []).append(m)

    def run(self):
        idx = 0
        next_at = time.monotonic()
        while not self._stop.is_set():
            next_at += self.interval
            now_mono = time.monotonic()
            now_wall = datetime.now(timezone.utc).isoformat()
            for ns_pid, members in self._by_ns.items():
                try:
                    stats = _parse(_proc_path(ns_pid).read_text(encoding="utf-8"))
                except Exception as exc:                        # noqa: BLE001
                    # Interfaces vanish during teardown; record and keep going.
                    self.errors.append({"sample_index": idx, "ns_pid": ns_pid, "error": str(exc)})
                    continue
                for m in members:
                    s = stats.get(m["iface"])
                    if s is None:
                        continue
                    self.rows.append({
                        "t_run_s": round(now_mono - self._t0, 6),
                        "t_wall_utc": now_wall,
                        "sample_index": idx,
                        "iface": m["iface"],
                        "node": m["node"],
                        "ns_pid": "" if m["ns_pid"] is None else m["ns_pid"],
                        "rx_bytes": s["rx_bytes"], "rx_packets": s["rx_packets"],
                        "rx_errs": s["rx_errs"], "rx_drop": s["rx_drop"],
                        "tx_bytes": s["tx_bytes"], "tx_packets": s["tx_packets"],
                        "tx_errs": s["tx_errs"], "tx_drop": s["tx_drop"],
                    })
            idx += 1
            sleep_for = next_at - time.monotonic()
            if sleep_for > 0:
                self._stop.wait(sleep_for)
            else:
                next_at = time.monotonic()      # fell behind; resync rather than drift

    def stop(self, timeout=5.0):
        self._stop.set()
        self.join(timeout=timeout)
        return not self.is_alive()
