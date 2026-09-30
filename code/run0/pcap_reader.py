"""Minimal pcap reader (stdlib only).

Written by hand rather than pulled in as a dependency: the project cannot install
Python packages right now (no outbound TCP from WSL), and Run 0 only needs packet
count, timestamps, original lengths, and the 5-tuple from the first 42 bytes.

Note ORIGINAL length vs CAPTURED length. With snaplen 96 the payload is truncated,
but orig_len records the true on-wire size, so byte accounting stays exact. That
property is what makes header-only capture viable as ground truth.
"""

import struct
from pathlib import Path

_MAGICS = {
    0xA1B2C3D4: ("<", 1e-6),   # little-endian, microseconds
    0xD4C3B2A1: (">", 1e-6),
    0xA1B23C4D: ("<", 1e-9),   # little-endian, nanoseconds
    0x4D3CB2A1: (">", 1e-9),
}
LINKTYPE_EN10MB = 1


def read(path: Path, t_start: float = None, t_end: float = None) -> dict:
    """Parse a pcap. Optionally restrict accounting to [t_start, t_end] epoch seconds.

    The window exists to fix the Run 0 stop-ordering artifact: tcpdump and the counter
    sampler stopped at different instants, so their byte totals covered different
    intervals. Comparing them over an explicit common window removes that mismatch by
    construction instead of tolerating it.
    """
    path = Path(path)
    data = path.read_bytes()
    if len(data) < 24:
        return {"ok": False, "reason": f"file too small ({len(data)} bytes)", "packets": 0}

    magic = struct.unpack("<I", data[:4])[0]
    if magic not in _MAGICS:
        magic_be = struct.unpack(">I", data[:4])[0]
        if magic_be not in _MAGICS:
            return {"ok": False, "reason": f"bad magic 0x{magic:08x}", "packets": 0}
        magic = magic_be
    endian, tick = _MAGICS[magic]

    _, _, _, _, snaplen, network = struct.unpack(endian + "HHiIII", data[4:24])

    packets = 0
    total_orig = 0
    total_capt = 0
    first_ts = None          # first timestamp INSIDE the window
    last_ts = None           # last timestamp INSIDE the window
    prev_ts = None           # previous timestamp anywhere in the file (monotonicity)
    non_monotonic = 0
    # Magnitude matters more than count. A clock step shows up as milliseconds; two
    # packets timestamped by different CPUs inside the same microsecond can invert by
    # ~1 us, which is the resolution limit of the pcap format, not a fault.
    max_inversion_s = 0.0
    udp_flows = {}
    sizes = []

    off = 24
    n = len(data)
    while off + 16 <= n:
        ts_s, ts_frac, incl, orig = struct.unpack(endian + "IIII", data[off:off + 16])
        off += 16
        if off + incl > n:
            break                                   # truncated final record
        pkt = data[off:off + incl]
        off += incl

        ts = ts_s + ts_frac * tick
        # Monotonicity is judged over the WHOLE file, before any window filtering:
        # a window could otherwise hide out-of-order records outside it.
        if prev_ts is not None and ts < prev_ts:
            non_monotonic += 1
            max_inversion_s = max(max_inversion_s, prev_ts - ts)
        prev_ts = ts
        if (t_start is not None and ts < t_start) or (t_end is not None and ts > t_end):
            continue                                # outside the measurement window
        if first_ts is None:
            first_ts = ts
        last_ts = ts

        packets += 1
        total_orig += orig
        total_capt += incl
        sizes.append(orig)

        if network == LINKTYPE_EN10MB and len(pkt) >= 34:
            ethertype = struct.unpack(">H", pkt[12:14])[0]
            if ethertype == 0x0800:                  # IPv4
                ihl = (pkt[14] & 0x0F) * 4
                proto = pkt[23]
                src = ".".join(str(b) for b in pkt[26:30])
                dst = ".".join(str(b) for b in pkt[30:34])
                if proto == 17 and len(pkt) >= 14 + ihl + 8:   # UDP
                    sp, dp = struct.unpack(">HH", pkt[14 + ihl:14 + ihl + 4])
                    key = f"{src}:{sp}->{dst}:{dp}/UDP"
                    e = udp_flows.setdefault(key, {"packets": 0, "orig_bytes": 0})
                    e["packets"] += 1
                    e["orig_bytes"] += orig

    return {
        "ok": True,
        "file": str(path),
        "window": {"t_start": t_start, "t_end": t_end,
                   "applied": t_start is not None or t_end is not None},
        "file_bytes": n,
        "linktype": network,
        "snaplen_in_header": snaplen,
        "packets": packets,
        "total_orig_bytes": total_orig,
        "total_captured_bytes": total_capt,
        "first_ts": first_ts,
        "last_ts": last_ts,
        "duration_s": (last_ts - first_ts) if (first_ts is not None and last_ts is not None) else None,
        "timestamps_monotonic": non_monotonic == 0,
        "non_monotonic_count": non_monotonic,
        "max_inversion_us": round(max_inversion_s * 1e6, 3),
        "min_orig_len": min(sizes) if sizes else None,
        "max_orig_len": max(sizes) if sizes else None,
        "udp_flows": udp_flows,
    }


# ---------------------------------------------------------------------------
# Per-packet iteration (added for Stage 2 Part B).
#
# read() above returns FILE-LEVEL aggregates and nothing else, so there is no way
# to aggregate bytes into fixed time intervals with it. The derivation pipeline
# needs one record per packet.
#
# read() is deliberately left byte-for-byte unchanged: validate.py and
# validate_run1.py both depend on its exact accounting, and it is the established
# reference for Run 0, Run 0-TC and Run 1. This generator duplicates the ~15 lines
# of header handling rather than refactoring read() to share them, because a shared
# refactor would put working validation code at risk to save very little.
# ---------------------------------------------------------------------------


def iter_packets(path):
    """Yield (ts_epoch, orig_len, frame_bytes) for every record in a pcap file.

    orig_len is the ON-WIRE length and is what byte accounting must use; the frame
    bytes are truncated to the capture snaplen (96) and are only good for reading
    headers. Conflating the two is the single easiest way to under-count a link.

    No window filtering here on purpose: the caller decides. Part B learns MAC/IP
    bindings from ARP that occurs during setup -- i.e. BEFORE the measurement window
    opens -- so it must see the whole file and bin only what falls inside.
    """
    data = Path(path).read_bytes()
    if len(data) < 24:
        return
    magic = struct.unpack("<I", data[:4])[0]
    if magic not in _MAGICS:
        magic = struct.unpack(">I", data[:4])[0]
        if magic not in _MAGICS:
            return
    endian, tick = _MAGICS[magic]

    off, n = 24, len(data)
    while off + 16 <= n:
        ts_s, ts_frac, incl, orig = struct.unpack(endian + "IIII", data[off:off + 16])
        off += 16
        if off + incl > n:
            break                                   # truncated final record
        yield (ts_s + ts_frac * tick, orig, data[off:off + incl])
        off += incl
