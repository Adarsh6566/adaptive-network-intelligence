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
from datetime import datetime, timedelta, timezone
from pathlib import Path

PROBE_COLUMNS = ["t_run_s", "t_wall_utc", "src_host", "dst_ip", "icmp_seq", "ttl", "rtt_ms"]

# e.g. "64 bytes from 10.0.0.2: icmp_seq=1 ttl=64 time=40.2 ms"
_LINE = re.compile(r"icmp_seq=(\d+)\s+ttl=(\d+)\s+time=([\d.]+)\s*ms")
# e.g. "rtt min/avg/max/mdev = 40.123/40.456/40.789/0.123 ms"
_SUMMARY = re.compile(r"=\s*([\d.]+)/([\d.]+)/([\d.]+)/([\d.]+)\s*ms")
# ping reports FRACTIONAL loss: "3.22581% packet loss". The original pattern was
# (\d+)% , which matched only the digits touching the '%' and turned 3.22581% into
# 22581%. It was wrong from Run 0-TC onwards and never showed, because every run
# until the first controlled failure had exactly "0%" -- an integer. Latent until
# the measurement stopped being trivial.
_LOSS = re.compile(r"([\d.]+)%\s+packet loss")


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
        # Realtime twin of t_start_run_s, captured at the same instant. Needed
        # because ping does not timestamp its echoes and the per-echo wall time has
        # to be RECONSTRUCTED; without an anchor taken at probe start there is
        # nothing to reconstruct from. See parse().
        self.t_start_wall = None

    def start(self):
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self._fh = self.log_path.open("wb")
        cmd = ["ping", "-n", "-c", str(self.count), "-i", str(self.interval_s), self.dst_ip]
        self.proc = self.src_node.popen(cmd, stdout=self._fh, stderr=subprocess.STDOUT)
        self.t_start_run_s = round(time.monotonic() - self._t0, 6)
        self.t_start_wall = datetime.now(timezone.utc)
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
        """Return (rows, summary). Rows are per-echo; summary is ping's own stats.

        BOTH timestamps are reconstructed from (probe start, seq, interval), because
        ping prints neither. An earlier version reconstructed t_run_s that way but set
        t_wall_utc to datetime.now() INSIDE this method -- i.e. the instant the log
        was parsed, after the run had finished. Every row in a 30-minute probe then
        carried the same wall time, a few milliseconds after the measurement window
        CLOSED, so joining RTT samples to time bins by wall clock put all 3,604 of
        them in one bin outside the window. t_run_s was right and t_wall_utc was not a
        timestamp at all; the two columns described different things while looking
        like a matched pair.

        Reconstruction is still an approximation -- ping's own send instants drift
        against the nominal interval -- and it is the same approximation t_run_s has
        always made, now applied consistently to both columns.
        """
        try:
            text = self.log_path.read_text(encoding="utf-8", errors="replace")
        except Exception as exc:                                # noqa: BLE001
            return [], {"status": "unavailable", "reason": str(exc)}

        rows = []
        for m in _LINE.finditer(text):
            seq, ttl, rtt = int(m.group(1)), int(m.group(2)), float(m.group(3))
            # ping does not timestamp each echo; reconstruct from seq and interval.
            offset = (seq - 1) * self.interval_s
            t_run = round(self.t_start_run_s + offset, 6)
            t_wall = (self.t_start_wall + timedelta(seconds=offset)).isoformat() \
                if self.t_start_wall else None
            rows.append({
                "t_run_s": t_run,
                "t_wall_utc": t_wall,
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
        # float, not int: loss is fractional whenever it is non-zero, and rounding it
        # to an int would report a real 3.2% outage as 3% or a 0.4% one as 0.
        summary["packet_loss_percent"] = float(lm.group(1)) if lm else None
        summary["packets_transmitted"] = _int_after(text, r"(\d+)\s+packets transmitted")
        summary["packets_received"] = _int_after(text, r"(\d+)\s+received")
        if (summary["packets_transmitted"] is not None
                and summary["packets_received"] is not None):
            summary["packets_lost"] = (summary["packets_transmitted"]
                                       - summary["packets_received"])
        return rows, summary


# ---------------------------------------------------------------------------
# Link identification sweep (added Stage 2 Part B follow-up).
#
# Offline derivation has to decide which DIRECTION a captured frame travelled.
# tcpdump on R1-c1 sees both, so the rule is "source MAC belongs to the capturing
# interface" -- which needs a MAC/node binding, and the only self-contained source
# of that binding in a capture is ARP.
#
# Run 1 showed that binding is incidental rather than guaranteed: c1/c2/c4 carried
# ARP because traffic crossed them, while c3/c5/c6 carried none at all, leaving six
# of twelve directed links underivable from packet evidence alone. Waiting for ARP
# to happen by luck is not a measurement design.
#
# This sweep makes it deterministic. Once per run, during WARM-UP, every core link
# is pinged in both directions after flushing that neighbour entry, so an ARP
# request and reply are guaranteed to appear inside the capture for both ends of
# every link. It runs before the measurement window opens, so its packets are
# excluded from measured rates by exactly the same mechanism that excludes warm-up
# traffic.
# ---------------------------------------------------------------------------


# iproute2 emits ANSI colour escapes, which is how the Diamond-plus path trace
# silently "failed" once while the routing underneath it was correct. Same tool,
# same trap: `lladdr\s+<mac>` does not match when an escape sits between them.
_ANSI = re.compile(r"\x1b\[[0-9;]*m")
_LLADDR = re.compile(r"lladdr\s+((?:[0-9a-f]{2}:){5}[0-9a-f]{2})", re.IGNORECASE)


def _clean(text: str) -> str:
    return _ANSI.sub("", text or "").strip()


def _int_after(text: str, pattern: str):
    """Absolute packet counts alongside the percentage.

    A percentage alone cannot be reconciled against a known outage duration: '3.2%'
    could be 2 of 62 or 200 of 6200. The counts make the probe's own loss checkable
    against the recorded convergence delay.
    """
    m = re.search(pattern, text or "")
    return int(m.group(1)) if m else None


def identify_links(node_lookup: dict, core_links: list, count: int = 2,
                   flush: bool = True, wait_s: float = 2.0) -> tuple:
    """Force an ARP exchange on both ends of every core link.

    Flushing first matters: a warm neighbour cache emits no ARP, so a link whose
    cache was populated during topology build -- before tcpdump started -- would
    still produce a capture with no binding in it. Flushing turns "ARP probably
    happened at some point" into "ARP happened inside this capture".

    Packets are queued, not dropped, while a neighbour resolves (unres_qlen is 101
    by default), so a link already carrying warm-up traffic does not lose any.

    The sweep runs CONCURRENTLY. Done sequentially it took 12.5 s on six links --
    longer than a short warm-up -- and delayed the measurement window, which corrupted
    the very run it was meant to make derivable. Twelve parallel pings finish in well
    under a second, so the sweep costs warm-up time it can afford.

    Returns (results, elapsed_s). elapsed_s is recorded so that a future regression
    back into a slow sweep is visible in the artifact rather than inferred from a
    broken rate.
    """
    t_start = time.monotonic()
    targets = []
    for cl in core_links:
        for near, far in ((cl["a"], cl["b"]), (cl["b"], cl["a"])):
            targets.append({
                "link_id": cl["id"], "src_node": near["node"], "dst_node": far["node"],
                "iface": near["intf"], "dst_ip": far["ip"].split("/")[0],
                "node": node_lookup.get(near["node"]),
            })

    # 1. Flush first, for every link, before any ping -- otherwise a link pinged
    #    early would re-populate a peer's cache before that peer is flushed.
    if flush:
        for t in targets:
            if t["node"] is not None:
                t["node"].cmd(f"ip neigh flush dev {t['iface']}")

    # 2. Launch every ping at once. -i 0.2 keeps two echoes inside ~0.4 s.
    for t in targets:
        if t["node"] is None:
            t["proc"] = None
            continue
        t["proc"] = t["node"].popen(
            ["ping", "-n", "-c", str(count), "-i", "0.2", "-W", str(int(wait_s)),
             "-I", t["iface"], t["dst_ip"]],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    # 3. Bounded wait. A link that cannot resolve must not stall the run.
    deadline = time.monotonic() + max(wait_s * 2, 3.0)
    for t in targets:
        p = t.get("proc")
        if p is None:
            continue
        try:
            p.wait(timeout=max(0.05, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            p.kill()

    # 4. Read the neighbour table back. This -- not ping's exit status -- is the
    #    evidence that an ARP exchange actually resolved a peer MAC.
    results = []
    for t in targets:
        entry = {k: t[k] for k in ("link_id", "src_node", "dst_node", "iface", "dst_ip")}
        if t["node"] is None:
            results.append({**entry, "status": "node_not_found", "peer_mac_resolved": None})
            continue
        neigh = _clean(t["node"].cmd(f"ip -4 neigh show to {t['dst_ip']} dev {t['iface']}"))
        m = _LLADDR.search(neigh or "")
        mac = m.group(1).lower() if m else None
        results.append({**entry, "status": "ok" if mac else "failed",
                        "peer_mac_resolved": mac,
                        "neigh_raw": (neigh or "")[:120] if not mac else None})
    return results, round(time.monotonic() - t_start, 3)
