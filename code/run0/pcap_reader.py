"""Minimal pcap reader (stdlib only).

Written by hand rather than pulled in as a dependency: the project cannot install
Python packages right now (no outbound TCP from WSL), and Run 0 only needs packet
count, timestamps, original lengths, and the 5-tuple from the first 42 bytes.

Note ORIGINAL length vs CAPTURED length. With snaplen 96 the payload is truncated,
but orig_len records the true on-wire size, so byte accounting stays exact. That
property is what makes header-only capture viable as ground truth.

Files are STREAMED in fixed-size chunks (Milestone 2). Both entry points used to load
the whole file with read_bytes(): fine at Run 1's ~13 MB per interface, not at the
Stage 3 pilot's 313 MB (validate_run1 reads each capture two or three times), and not
at all at the planned 8-hour runs. Memory is now bounded by one chunk plus one record.
The accounting is unchanged: the streamed reader was checked against the previous
whole-file implementation on every committed capture of Runs 0-2 and the canonical
Stage 3 pilot, field by field (docs/stage2/milestone2-provenance-and-validation.md).
"""

import os
import struct
from pathlib import Path

_MAGICS = {
    0xA1B2C3D4: ("<", 1e-6),   # little-endian, microseconds
    0xD4C3B2A1: (">", 1e-6),
    0xA1B23C4D: ("<", 1e-9),   # little-endian, nanoseconds
    0x4D3CB2A1: (">", 1e-9),
}
LINKTYPE_EN10MB = 1
CHUNK = 8 * 1024 * 1024


def _open(path: Path):
    """Open a pcap and parse its global header.

    Returns (fh, endian, tick, snaplen, linktype) or (None, reason). The caller owns fh.
    """
    fh = open(path, "rb")
    head = fh.read(24)
    if len(head) < 24:
        fh.close()
        return None, f"file too small ({len(head)} bytes)"
    magic = struct.unpack("<I", head[:4])[0]
    if magic not in _MAGICS:
        magic_be = struct.unpack(">I", head[:4])[0]
        if magic_be not in _MAGICS:
            fh.close()
            return None, f"bad magic 0x{magic:08x}"
        magic = magic_be
    endian, tick = _MAGICS[magic]
    _, _, _, _, snaplen, network = struct.unpack(endian + "HHiIII", head[4:24])
    return (fh, endian, tick, snaplen, network), None


def _records(fh, endian, tick, state):
    """Yield (ts_epoch, incl_len, orig_len, frame_bytes) for each complete record.

    A partial record at end of file -- a capture cut off mid-write -- is not yielded,
    exactly as before, but its size is left in state["trailing_bytes"] so that a
    partial capture can be told apart from a complete one.

    Reads never ask for more than the file still holds. A corrupt header can claim an
    incl_len near 4 GB, and fh.read(n) allocates n bytes before reading: on a 500-byte
    file that was a 4.3 GB allocation where the whole-file reader simply stopped.
    """
    hdr = struct.Struct(endian + "IIII")
    size = os.fstat(fh.fileno()).st_size
    buf, off = fh.read(CHUNK), 0
    state["trailing_bytes"] = 0
    while True:
        if off + 16 > len(buf):
            more = fh.read(CHUNK)
            if not more:
                state["trailing_bytes"] = len(buf) - off
                return
            buf, off = buf[off:] + more, 0
            continue
        ts_s, ts_frac, incl, orig = hdr.unpack_from(buf, off)
        end = off + 16 + incl
        if end > len(buf):
            need, left = end - len(buf), max(0, size - fh.tell())
            more = fh.read(max(CHUNK, need)) if need <= left else b""
            if not more:
                # truncated final record: everything from its header to end of file
                state["trailing_bytes"] = len(buf) - off + left
                return
            buf, off = buf[off:] + more, 0
            continue
        yield ts_s + ts_frac * tick, incl, orig, buf[off + 16:end]
        off = end


def read(path: Path, t_start: float = None, t_end: float = None) -> dict:
    """Parse a pcap. Optionally restrict accounting to [t_start, t_end] epoch seconds.

    The window exists to fix the Run 0 stop-ordering artifact: tcpdump and the counter
    sampler stopped at different instants, so their byte totals covered different
    intervals. Comparing them over an explicit common window removes that mismatch by
    construction instead of tolerating it.

    `complete` is False when the file ends in a partial record. The packets before it
    are still counted; the flag says the capture did not end cleanly.
    """
    path = Path(path)
    opened, reason = _open(path)
    if opened is None:
        return {"ok": False, "reason": reason, "packets": 0}
    fh, endian, tick, snaplen, network = opened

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
    min_orig = max_orig = None
    state = {}

    with fh:
        for ts, incl, orig, pkt in _records(fh, endian, tick, state):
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
            min_orig = orig if min_orig is None or orig < min_orig else min_orig
            max_orig = orig if max_orig is None or orig > max_orig else max_orig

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
        "file_bytes": path.stat().st_size,
        "complete": state["trailing_bytes"] == 0,
        "trailing_bytes": state["trailing_bytes"],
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
        "min_orig_len": min_orig,
        "max_orig_len": max_orig,
        "udp_flows": udp_flows,
    }


def scan(path: Path) -> dict:
    """Record count and completeness from record headers alone, seeking over payloads.

    Cheap enough to run on every capture of a run, so a capture cut off mid-record is
    caught even on interfaces whose packets no check otherwise reads.
    """
    path = Path(path)
    opened, reason = _open(path)
    if opened is None:
        return {"ok": False, "reason": reason, "records": 0}
    fh, endian, _tick, _snaplen, _network = opened
    hdr = struct.Struct(endian + "IIII")
    size = path.stat().st_size
    off, records = 24, 0
    with fh:
        while off + 16 <= size:
            fh.seek(off)
            incl = hdr.unpack(fh.read(16))[2]
            if off + 16 + incl > size:
                break
            off += 16 + incl
            records += 1
    return {"ok": True, "records": records, "trailing_bytes": size - off,
            "complete": size == off}


# ---------------------------------------------------------------------------
# Per-packet iteration (added for Stage 2 Part B).
#
# read() above returns FILE-LEVEL aggregates and nothing else, so there is no way
# to aggregate bytes into fixed time intervals with it. The derivation pipeline
# needs one record per packet. Both now share the streamed record parser above.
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
    opened, _reason = _open(Path(path))
    if opened is None:
        return
    fh, endian, tick, _snaplen, _network = opened
    with fh:
        for ts, _incl, orig, frame in _records(fh, endian, tick, {}):
            yield (ts, orig, frame)
