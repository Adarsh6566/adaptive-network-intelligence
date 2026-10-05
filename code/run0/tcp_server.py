"""TCP sink: accept connections, drain them, record per-connection outcomes.

One process per listening port, running inside the receiving host's namespace. Threaded
because layer D opens many short connections and a serialised accept loop would turn
concurrency into queueing at the application rather than in the network -- which would
mean the telemetry showed an artifact of this program instead of the network's
behaviour.

Deliberately dumb: it never sends application data back (only TCP's own ACKs), so the
reverse direction carries acknowledgements and nothing else. That keeps the forward
direction's byte accounting interpretable.
"""

import argparse
import json
import signal
import socket
import threading
import time
from datetime import datetime, timezone

_lock = threading.Lock()
_conns = []
_stop = threading.Event()


def _install_handlers():
    """Stop cleanly on SIGTERM so stats are still written.

    Without this the server is killed at teardown and its stats file never appears,
    so every per-port record reads as unavailable and the validator cannot tell "no
    connections" from "no measurement". This is the identical failure the Run 0 UDP
    sink had -- SIGTERM'd with no handler -- and it is being fixed the same way: a
    handler that requests shutdown, plus an unconditional write in `finally`.
    """
    def _handler(signum, _frame):
        _stop.set()
    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            signal.signal(sig, _handler)
        except (ValueError, OSError):
            pass


def _serve(conn, addr, bufsize):
    t0 = time.monotonic()
    total = 0
    try:
        conn.settimeout(30.0)
        while True:
            b = conn.recv(bufsize)
            if not b:
                break
            total += len(b)
    except (socket.timeout, OSError):
        pass
    finally:
        try:
            conn.close()
        except OSError:
            pass
    with _lock:
        _conns.append({
            "peer_port": addr[1],
            "bytes_received": total,
            "duration_s": round(time.monotonic() - t0, 6),
        })


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, required=True)
    ap.add_argument("--duration-s", type=float, required=True)
    ap.add_argument("--bufsize", type=int, default=65536)
    ap.add_argument("--stats-out", required=True)
    a = ap.parse_args()

    _install_handlers()

    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("", a.port))
    srv.listen(256)
    srv.settimeout(1.0)

    t_start = datetime.now(timezone.utc).isoformat()
    t0 = time.monotonic()
    threads = []
    accept_errors = 0
    stopped_by_signal = False

    try:
        while time.monotonic() - t0 < a.duration_s:
            if _stop.is_set():
                stopped_by_signal = True
                break
            try:
                conn, addr = srv.accept()
            except socket.timeout:
                continue
            except OSError:
                accept_errors += 1
                continue
            th = threading.Thread(target=_serve, args=(conn, addr, a.bufsize),
                                  daemon=True)
            th.start()
            threads.append(th)
    finally:
        _stop.set()
        # Bounded drain: a connection still transferring when the window ends gets a
        # little time to finish so its bytes are not lost from the record, but not so
        # much that teardown stalls.
        deadline = time.monotonic() + 8.0
        for th in threads:
            th.join(timeout=max(0.0, deadline - time.monotonic()))
        try:
            srv.close()
        except OSError:
            pass

        with _lock:
            conns = list(_conns)
        stats = {
            "port": a.port,
            "t_start_wall_utc": t_start,
            "t_end_wall_utc": datetime.now(timezone.utc).isoformat(),
            "elapsed_s": round(time.monotonic() - t0, 6),
            "connections_accepted": len(conns),
            "accept_errors": accept_errors,
            "bytes_received_total": sum(c["bytes_received"] for c in conns),
            "threads_still_running": sum(1 for th in threads if th.is_alive()),
            "stopped_by_signal": stopped_by_signal,
            "connections": conns,
        }
        # Unconditional: written whether the loop ended on its own deadline or was
        # cut short by teardown.
        with open(a.stats_out, "w", encoding="utf-8") as fh:
            json.dump(stats, fh)
        print(json.dumps({k: v for k, v in stats.items() if k != "connections"}))


if __name__ == "__main__":
    main()
