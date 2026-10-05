"""TCP client: replays a precomputed schedule of transfers from one host.

Two modes, both schedule-driven and neither making random draws of its own:

  short  layer D. A list of (t_start_s, bytes, server_port) computed before the run.
         Each entry is one real TCP connection: SYN, data, FIN. Concurrency is real
         -- a slow transfer must not delay the next scheduled arrival, or the Poisson
         arrival process this is meant to realise would silently become a queue.

  long   layer E. One persistent connection, APPLICATION-PACED to a target rate.
         Pacing matters: an unpaced bulk flow takes all spare capacity and pins the
         link near 100%, which would destroy the middle-utilization regime the
         workload exists to produce. Paced, the flow is still closed-loop -- when the
         diurnal peak and a burst coincide it will not achieve its target, and TCP's
         response to that is the behaviour worth capturing.

What is measured here is what the APPLICATION achieved. The network decides the rest,
and that asymmetry is the point of including TCP at all: unlike the UDP layers, the
offered load is a request rather than a guarantee.

BYTE ACCOUNTING UNDER A TIMEOUT. Both modes use send() in a loop rather than sendall().
sendall() on a socket with a timeout raises after writing an UNKNOWN number of bytes,
and the earlier version therefore (a) lost every byte a stalled long flow had already
written and (b) recorded bytes_sent = 0 for a short transfer that had moved megabytes
before timing out. send() returns exactly what the kernel accepted, so the count stays
exact in precisely the regime -- a congested link -- that the TCP layers exist to
exercise. The first pilot had zero stalls, so no recorded number was affected; raising
the long-flow targets would have made it affect every one of them.
"""

import argparse
import json
import signal
import socket
import threading
import time
from datetime import datetime, timezone

_lock = threading.Lock()
_results = []
_CHUNK = 32768
_STOP = threading.Event()


def _install_handlers():
    """SIGTERM sets a stop flag; main() writes stats in a finally block.

    The supervisor terminates these clients at teardown. Without this a client cut
    short leaves no stats file, and the validator cannot tell "no transfers" from "no
    measurement". Same fix as udp_sink.py and tcp_server.py already carry.
    """
    def _handler(signum, _frame):
        _STOP.set()
    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            signal.signal(sig, _handler)
        except (ValueError, OSError):
            pass


def _transfer(dst_ip, port, nbytes, payload, index, t_sched):
    t_conn0 = time.monotonic()
    rec = {"index": index, "t_scheduled_s": t_sched, "bytes_target": nbytes,
           "server_port": port}
    sent = 0
    t_send0 = None
    s = None
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(30.0)
        s.connect((dst_ip, port))
        rec["t_connected_s"] = round(time.monotonic() - t_conn0, 6)
        t_send0 = time.monotonic()
        while sent < nbytes:
            n = min(_CHUNK, nbytes - sent)
            # send(), not sendall(): a sendall() that times out has written an
            # unknown amount, so a partial transfer used to be recorded as 0 bytes.
            sent += s.send(payload[:n])
        s.shutdown(socket.SHUT_WR)
        rec["ok"] = sent == nbytes
    except OSError as exc:
        rec["ok"] = False
        rec["error"] = type(exc).__name__
    finally:
        if s is not None:
            try:
                s.close()
            except OSError:
                pass
    # bytes_sent is what the kernel accepted, whether or not the transfer completed.
    rec["bytes_sent"] = sent
    now = time.monotonic()
    rec["duration_s"] = round(now - t_conn0, 6)
    rec["send_duration_s"] = round(now - t_send0, 6) if t_send0 else None
    if rec["duration_s"]:
        # duration_s INCLUDES the TCP handshake, so achieved_bps is the rate the
        # application saw end to end. achieved_send_bps excludes it and is the
        # transfer's own goodput; at a ~4 ms RTT and a 52 ms median transfer the two
        # differ by roughly 8%, which is why both are recorded rather than one being
        # labelled "achieved" and left ambiguous.
        rec["achieved_bps"] = round(sent * 8 / rec["duration_s"], 1)
    if rec["send_duration_s"]:
        rec["achieved_send_bps"] = round(sent * 8 / rec["send_duration_s"], 1)
    with _lock:
        _results.append(rec)


def run_short(a, spec):
    payload = bytes((i % 251) for i in range(_CHUNK))
    items = spec["transfers"]
    t0 = time.monotonic()
    threads = []
    launched = 0
    skipped_late = 0
    for it in items:
        if _STOP.is_set():
            break
        due = t0 + float(it["t_start_s"])
        now = time.monotonic()
        if now > due + 2.0:
            # More than 2 s late: skip. Launching it now would place an arrival the
            # schedule never contained, and a skipped arrival is recorded honestly
            # whereas a displaced one silently rewrites the arrival process.
            skipped_late += 1
            continue
        if now < due:
            time.sleep(due - now)
        th = threading.Thread(target=_transfer,
                              args=(spec["dst_ip_by_port"][str(it["server_port"])],
                                    it["server_port"], int(it["bytes"]), payload,
                                    it["index"], float(it["t_start_s"])),
                              daemon=True)
        th.start()
        threads.append(th)
        launched += 1

    deadline = time.monotonic() + 30.0
    for th in threads:
        th.join(timeout=max(0.0, deadline - time.monotonic()))
    with _lock:
        res = list(_results)
    done = [r for r in res if r.get("ok")]
    return {
        "mode": "short",
        "scheduled": len(items),
        "launched": launched,
        "skipped_late": skipped_late,
        "completed": len(done),
        "failed": len(res) - len(done),
        "completed_frac": round(len(done) / len(items), 6) if items else None,
        "bytes_sent_total": sum(r.get("bytes_sent", 0) for r in res),
        "still_running": sum(1 for th in threads if th.is_alive()),
        "transfers": res,
    }


def run_long(a, spec):
    """One paced connection. Pacing is a byte budget per 100 ms slot, and the slot
    index comes from the CLOCK so the flow cannot bank credit during a stall and then
    burst to catch up.

    The earlier version advanced the slot counter once per loop iteration instead. A
    one-second stall therefore left ten slots' worth of deadlines already in the past,
    every one of them immediately eligible, and the flow ran flat out until the counter
    caught up -- emitting exactly the catch-up burst the docstring promised it would
    not. Deriving the index from elapsed time forfeits the skipped slots, which is what
    "paced" has to mean.

    start_delay_s is slept here rather than subtracted from the duration. The schedule
    records a per-flow start offset; subtracting it from the duration made the flows
    start together and STOP at staggered times, 15-22 s before traffic end, which
    depressed the last two complete bins of the first pilot by up to 55% against the
    same diurnal phase one period earlier. The recorded offset now means what it says.
    """
    target_bps = float(spec["target_bps"])
    duration = float(spec["duration_s"])
    start_delay = float(spec.get("start_delay_s", 0.0) or 0.0)
    payload = bytes((i % 251) for i in range(_CHUNK))
    slot = 0.1
    bytes_per_slot = max(1, int(target_bps / 8 * slot))

    if start_delay > 0:
        if _STOP.wait(start_delay):
            return {"mode": "long", "connected": False, "start_delay_s": start_delay,
                    "error": "stopped before start", "bytes_sent": 0}

    t_start_wall = datetime.now(timezone.utc).isoformat()
    sent = 0
    errors = 0
    stalls = 0
    stall_bytes_pending = 0
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(10.0)
        s.connect((spec["dst_ip"], int(spec["server_port"])))
        connected = True
    except OSError as exc:
        return {"mode": "long", "connected": False, "error": type(exc).__name__,
                "start_delay_s": start_delay, "bytes_sent": 0}
    t0 = time.monotonic()

    while not _STOP.is_set():
        now = time.monotonic()
        elapsed_now = now - t0
        if elapsed_now >= duration:
            break
        k = int(elapsed_now / slot)          # from the clock, never a loop counter
        slot_end = t0 + (k + 1) * slot
        budget = bytes_per_slot
        while budget > 0:
            n = min(_CHUNK, budget)
            try:
                w = s.send(payload[:n])      # exact count, unlike sendall()
                sent += w
                budget -= w
            except socket.timeout:
                stalls += 1       # send blocked: the network is not accepting the
                stall_bytes_pending += budget
                break             # target rate, which is the closed-loop signal
            except OSError:
                errors += 1
                budget = 0
                break
        rest = slot_end - time.monotonic()
        if rest > 0:
            time.sleep(rest)
    elapsed = time.monotonic() - t0
    try:
        s.shutdown(socket.SHUT_WR)
        s.close()
    except OSError:
        pass
    return {
        "mode": "long", "connected": connected,
        "t_start_wall_utc": t_start_wall,
        "t_end_wall_utc": datetime.now(timezone.utc).isoformat(),
        "start_delay_s": start_delay,
        "elapsed_s": round(elapsed, 6),
        "stopped_by": "signal" if _STOP.is_set() else "duration",
        "target_bps": target_bps,
        "bytes_sent": sent,
        "achieved_bps": round(sent * 8 / elapsed, 1) if elapsed else 0,
        "fidelity": round((sent * 8 / elapsed) / target_bps, 6) if elapsed and target_bps else None,
        "send_stalls": stalls,
        # Bytes the pacer wanted to write in a slot where send() timed out. These were
        # never handed to the kernel, so they are forfeited demand, not lost bytes.
        "stall_forfeited_bytes": stall_bytes_pending,
        "send_errors": errors,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--schedule", required=True)
    ap.add_argument("--mode", choices=("short", "long"), required=True)
    ap.add_argument("--client-id", required=True)
    ap.add_argument("--stats-out", required=True)
    a = ap.parse_args()
    _install_handlers()
    spec = json.loads(open(a.schedule, encoding="utf-8").read())
    stats = {"mode": a.mode, "status": "incomplete"}
    try:
        stats = run_short(a, spec) if a.mode == "short" else run_long(a, spec)
    except Exception as exc:                                   # noqa: BLE001
        stats = {"mode": a.mode, "status": "error",
                 "error": f"{type(exc).__name__}: {exc}"}
        raise
    finally:
        # Unconditional, for the same reason tcp_server.py writes unconditionally: a
        # client killed at teardown must still leave a record of what it did.
        stats["client_id"] = a.client_id
        with open(a.stats_out, "w", encoding="utf-8") as fh:
            json.dump(stats, fh)
        print(json.dumps({k: v for k, v in stats.items() if k != "transfers"}))


if __name__ == "__main__":
    main()
