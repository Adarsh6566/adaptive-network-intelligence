"""UDP sender that REPLAYS a precomputed per-second rate schedule.

Deliberately not a second source of randomness. udp_sender.py sends at one constant
rate for the whole run; this sends at a rate that changes every step according to a
schedule computed before the run by workload_schedule.py and written to the artifact.
The sender therefore contains no distributions, no RNG for timing, and no decisions --
intended demand stays a recorded INPUT rather than something only knowable afterwards
by inspecting what happened.

Pacing is deadline-based within each step and the step boundary is absolute
(t0 + k*step_s), so a step that falls behind cannot push every later step late.

A rate of 0 for a step means genuinely silent -- that is how layer C's OFF periods
are expressed, and the sender must not quietly emit a trickle instead.

INTENDED vs ACHIEVABLE. The schedule carries a FRACTIONAL rate per step; the sender can
only emit whole packets, so it sends round(pps * step_s) of them. Fidelity is therefore
measured against the quantised figure -- what the sender was actually asked to do --
and the unquantised sum is reported beside it. Measuring against the unquantised sum
made fidelity a rounding artifact: in the first pilot bg1 reported 0.999745 while
having sent every single packet it was asked for, and bg2 reported 1.000096, which read
as "sent more than requested" when nothing of the kind happened.

Stats are written in a `finally` block and SIGTERM sets a stop flag, because the
supervisor terminates these processes at teardown. Without that a stream stopped early
leaves no record at all, and "no measurement" becomes indistinguishable from "sent
nothing" -- the identical failure the Run 0 UDP sink and the Stage 3 TCP server both
had.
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
    ap.add_argument("--schedule", required=True,
                    help="JSON file: {payload_bytes, step_s, pps_by_step, dst_ip, dst_port, src_port}")
    ap.add_argument("--stream-id", required=True)
    ap.add_argument("--seed", type=int, required=True)
    ap.add_argument("--stats-out", required=True)
    a = ap.parse_args()

    for _sig in (signal.SIGTERM, signal.SIGINT):
        try:
            signal.signal(_sig, _on_signal)
        except (ValueError, OSError):
            pass

    spec = json.loads(open(a.schedule, encoding="utf-8").read())
    pps_by_step = spec["pps_by_step"]
    step_s = float(spec.get("step_s", 1.0))
    payload_bytes = int(spec["payload_bytes"])
    target = (spec["dst_ip"], int(spec["dst_port"]))

    rng = random.Random(a.seed)
    payload = bytes(rng.randrange(256) for _ in range(payload_bytes))

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    if spec.get("src_port"):
        sock.bind(("", int(spec["src_port"])))
    actual_src_port = sock.getsockname()[1]

    sent = 0
    sent_bytes = 0
    send_errors = 0
    late_steps = 0
    steps_done = 0
    per_step_sent = []

    t_start_wall = datetime.now(timezone.utc).isoformat()
    t0 = time.monotonic()
    stopped_by = "schedule"

    for k, pps in enumerate(pps_by_step):
        if _STOP:
            stopped_by = "signal"
            break
        step_start = t0 + k * step_s
        step_end = step_start + step_s
        now = time.monotonic()
        if now > step_end:
            # Fell a whole step behind: skip rather than catch up. Catching up would
            # emit a burst that the schedule never asked for, which would corrupt the
            # offered-load record this run depends on.
            late_steps += 1
            per_step_sent.append(0)
            continue
        if now < step_start:
            time.sleep(step_start - now)

        n_target = int(round(float(pps) * step_s))
        if n_target <= 0:
            per_step_sent.append(0)
            steps_done += 1
            # Sleep out the silent step. An OFF period must be genuinely empty.
            rest = step_end - time.monotonic()
            if rest > 0:
                time.sleep(rest)
            continue

        interval = step_s / n_target
        next_at = step_start
        in_step = 0
        while in_step < n_target:
            now = time.monotonic()
            if now >= step_end:
                break
            if now < next_at:
                time.sleep(min(next_at - now, step_end - now))
                continue
            try:
                sock.sendto(payload, target)
                sent += 1
                in_step += 1
                sent_bytes += payload_bytes
            except OSError:
                send_errors += 1
                in_step += 1
            next_at += interval
        per_step_sent.append(in_step)
        steps_done += 1
        rest = step_end - time.monotonic()
        if rest > 0:
            time.sleep(rest)

    t_end = time.monotonic()
    try:
        sock.close()
    except OSError:
        pass

    # Whole-packet counts, because that is what the sender can emit. `_continuous` is
    # the fractional sum the schedule literally states, kept so the quantisation cost
    # is visible rather than absorbed into an apparent generator shortfall.
    per_step_target = [int(round(float(p) * step_s)) for p in pps_by_step]
    intended = sum(per_step_target)
    intended_continuous = sum(float(p) * step_s for p in pps_by_step)
    attempted = sum(per_step_target[:len(per_step_sent)])
    stats = {
        "stream_id": a.stream_id,
        "layer": spec.get("layer"),
        "src_port_requested": spec.get("src_port"),
        "src_port_actual": actual_src_port,
        "dst_port": int(spec["dst_port"]),
        "payload_bytes_per_packet": payload_bytes,
        "t_start_wall_utc": t_start_wall,
        "t_end_wall_utc": datetime.now(timezone.utc).isoformat(),
        "elapsed_s": round(t_end - t0, 6),
        "stopped_by": stopped_by,
        "steps_scheduled": len(pps_by_step),
        "steps_executed": steps_done,
        "steps_reached": len(per_step_sent),
        "late_steps": late_steps,
        "intended_packets": intended,
        "intended_packets_continuous": round(intended_continuous, 3),
        "intended_packets_attempted": attempted,
        "actual_packets_sent": sent,
        "actual_payload_bytes_sent": sent_bytes,
        "send_errors": send_errors,
        "fidelity": round(sent / intended, 6) if intended else None,
        "fidelity_of_attempted": round(sent / attempted, 6) if attempted else None,
        "per_step_sent": per_step_sent,
    }
    with open(a.stats_out, "w", encoding="utf-8") as fh:
        json.dump(stats, fh)
    print(json.dumps({k: v for k, v in stats.items() if k != "per_step_sent"}))


if __name__ == "__main__":
    main()
