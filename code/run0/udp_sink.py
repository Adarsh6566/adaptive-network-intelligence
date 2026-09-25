"""UDP sink. Runs inside the receiver host's network namespace.

A listener must exist, otherwise the receiver replies ICMP port-unreachable to every
packet -- which would add unintended reverse traffic and pollute the very counters
the run is trying to validate.

The sink is a receive-side cross-check: sender packets vs sink packets vs pcap
packets vs kernel counters are four independent views of the same flow, and Run 0
exists to confirm they agree.
"""

import argparse
import json
import signal
import socket
import time
from datetime import datetime, timezone

_STOP = False


def _on_signal(signum, _frame):
    """Stop the receive loop so the finally block can still write stats.

    The supervisor SIGTERMs the sink during teardown. Without this handler the
    process dies immediately and sink_stats.json is never written -- which makes the
    receive-side cross-check silently unavailable.
    """
    global _STOP
    _STOP = True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bind-ip", default="0.0.0.0")
    ap.add_argument("--port", type=int, required=True)
    ap.add_argument("--duration-s", type=float, required=True)
    ap.add_argument("--stats-out", required=True)
    args = ap.parse_args()

    signal.signal(signal.SIGTERM, _on_signal)
    signal.signal(signal.SIGINT, _on_signal)

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4 * 1024 * 1024)
    sock.bind((args.bind_ip, args.port))
    sock.settimeout(0.5)

    packets = 0
    payload_bytes = 0
    first_rx_mono = None
    last_rx_mono = None

    t_start_wall = datetime.now(timezone.utc).isoformat()
    t0 = time.monotonic()
    end_at = t0 + args.duration_s

    stopped_by = "duration"
    try:
        while time.monotonic() < end_at and not _STOP:
            try:
                data, _ = sock.recvfrom(65535)
            except socket.timeout:
                continue
            except OSError:
                break
            now = time.monotonic()
            if first_rx_mono is None:
                first_rx_mono = now
            last_rx_mono = now
            packets += 1
            payload_bytes += len(data)
        if _STOP:
            stopped_by = "signal"
    finally:
        # Stats are written unconditionally: on normal exit, on signal, and on error.
        try:
            sock.close()
        except OSError:
            pass
        stats = {
            "t_start_wall_utc": t_start_wall,
            "t_end_wall_utc": datetime.now(timezone.utc).isoformat(),
            "listen_port": args.port,
            "stopped_by": stopped_by,
            "packets_received": packets,
            "payload_bytes_received": payload_bytes,
            "first_rx_t_run_s": round(first_rx_mono - t0, 6) if first_rx_mono else None,
            "last_rx_t_run_s": round(last_rx_mono - t0, 6) if last_rx_mono else None,
        }
        with open(args.stats_out, "w", encoding="utf-8") as fh:
            json.dump(stats, fh, indent=2)
        print(json.dumps(stats))


if __name__ == "__main__":
    main()
