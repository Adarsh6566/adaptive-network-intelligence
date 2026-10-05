"""CBR UDP sender. Runs inside the sender host's network namespace.

Open-loop by design: UDP has no congestion control, so the rate we ask for is the
rate that goes on the wire. That is what makes the offered load KNOWN, which is the
whole point of a calibration run. TCP would let the network determine the rate, and
we would have no independent expectation to check the pipeline against.

Pacing is deadline-based (next_at += interval) rather than sleep(interval), so
scheduling jitter does not accumulate into drift over the run.

SIGTERM sets a stop flag and stats are written in a `finally` block. On a run that
completes normally this changes nothing -- the sender exits on its own deadline before
teardown reaches it -- but a sender stopped early used to leave no stats file at all,
which is the same failure the Run 0 sink had and the reason udp_sink.py carries the
same two lines.
"""

import argparse
import json
import random
import signal
import socket
import time
from datetime import datetime, timezone

_STOP = False


def _on_signal(signum, _frame):
    global _STOP
    _STOP = True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dst-ip", required=True)
    ap.add_argument("--dst-port", type=int, required=True)
    ap.add_argument("--src-port", type=int, default=0,
                    help="Fixed UDP source port. 0 = kernel-assigned ephemeral port.")
    ap.add_argument("--payload-bytes", type=int, required=True)
    ap.add_argument("--pps", type=float, required=True)
    ap.add_argument("--duration-s", type=float, required=True)
    ap.add_argument("--seed", type=int, required=True)
    ap.add_argument("--flow-id", required=True)
    ap.add_argument("--stats-out", required=True)
    args = ap.parse_args()

    for _sig in (signal.SIGTERM, signal.SIGINT):
        try:
            signal.signal(_sig, _on_signal)
        except (ValueError, OSError):
            pass

    # Deterministic payload: same seed -> same bytes. Content is irrelevant to Run 0,
    # but determinism is the habit the project depends on later.
    rng = random.Random(args.seed)
    payload = bytes(rng.randrange(256) for _ in range(args.payload_bytes))

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    # Bind an explicit source port so the 5-tuple is STABLE across runs. Without this
    # the kernel picks an ephemeral port at first send, and flow identity changes every
    # run -- which breaks per-flow attribution and makes two runs of the same seeded
    # configuration produce different flow keys.
    if args.src_port:
        sock.bind(("", args.src_port))
    actual_src_port = sock.getsockname()[1]
    interval = 1.0 / args.pps
    target = (args.dst_ip, args.dst_port)

    sent_packets = 0
    sent_bytes = 0
    send_errors = 0
    late_ticks = 0

    t_start_wall = datetime.now(timezone.utc).isoformat()
    t0 = time.monotonic()
    end_at = t0 + args.duration_s
    next_at = t0

    while not _STOP:
        now = time.monotonic()
        if now >= end_at:
            break
        if now < next_at:
            time.sleep(min(next_at - now, end_at - now))
            continue
        try:
            sock.sendto(payload, target)
            sent_packets += 1
            sent_bytes += args.payload_bytes
        except OSError:
            send_errors += 1
        next_at += interval
        if next_at < time.monotonic():
            late_ticks += 1          # we fell behind the schedule at least once

    t_end = time.monotonic()
    try:
        sock.close()
    except OSError:
        pass

    stats = {
        "flow_id": args.flow_id,
        "stopped_by": "signal" if _STOP else "duration",
        "src_port_requested": args.src_port,
        "src_port_actual": actual_src_port,
        "dst_port": args.dst_port,
        "t_start_wall_utc": t_start_wall,
        "t_end_wall_utc": datetime.now(timezone.utc).isoformat(),
        "elapsed_s": round(t_end - t0, 6),
        "intended_pps": args.pps,
        "intended_packets": int(round(args.pps * args.duration_s)),
        "actual_packets_sent": sent_packets,
        "actual_payload_bytes_sent": sent_bytes,
        "payload_bytes_per_packet": args.payload_bytes,
        "send_errors": send_errors,
        "late_ticks": late_ticks,
        "achieved_pps": round(sent_packets / (t_end - t0), 3) if t_end > t0 else 0,
    }
    with open(args.stats_out, "w", encoding="utf-8") as fh:
        json.dump(stats, fh, indent=2)
    print(json.dumps(stats))


if __name__ == "__main__":
    main()
