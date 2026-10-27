"""Acceptance gates shared by every validator.

validate.py, validate_run1.py and validate_workload.py each carried their own copy of
the capture-drop, CPU and residue checks, and the copies had drifted: a missing drop
statistic read as zero drops, the "sustained > 70 %" half of the Stage 2 CPU criterion
(A-first-controlled-run.md A.5 #4) was enforced nowhere, and no validator checked the
manifest checksum it existed to support. One implementation now, called by all three.

Every gate either passes, fails, or is UNAVAILABLE. Unavailable counts as a failure --
a gate that cannot be evaluated has not been passed -- but it is labelled as such, with
the reason, so "the data is bad" and "the evidence is missing" stay distinguishable.
"""

import hashlib
import json
from datetime import datetime
from pathlib import Path

import yaml

from tabular import read_table

# Stage 2 Part A, A.5 hard-reject criterion #4: "Host CPU sustained > 70 % or any
# bin > 90 %". The 90 % figure is the one every validator already enforced.
CPU_PEAK_MAX_PCT = 90.0
CPU_SUSTAINED_PCT = 70.0
# "Sustained" is not defined in A.5. Fixed at one 10 s derivation bin (Milestone 2,
# decision D1, 2026-10-27): CPU above 70 % for a whole bin can distort that bin.
CPU_SUSTAINED_S = 10.0


def _epoch(iso: str) -> float:
    return datetime.fromisoformat(iso).timestamp()


def run_guarded(r, body, *args, **kwargs):
    """Run a validator body; turn any exception into an explicit failed check.

    A validator that dies on a missing or malformed artifact used to produce no
    verdict at all. That is worse than a FAIL: nothing records which input was bad.
    """
    try:
        body(r, *args, **kwargs)
    except Exception as exc:                                     # noqa: BLE001
        r.add("validator ran to completion", False,
              f"{type(exc).__name__}: {exc}", status="unavailable")
        return
    r.add("validator ran to completion", True, "no exception")


def required_inputs(r, run_dir: Path, rel_paths) -> bool:
    """One check per required input file. Returns True when all are present."""
    run_dir = Path(run_dir)
    missing = [p for p in rel_paths if not (run_dir / p).is_file()]
    r.add(f"required inputs present ({len(rel_paths)})", not missing,
          f"missing: {missing}" if missing else "all present",
          status="unavailable" if missing else None)
    return not missing


def manifest_integrity(r, run_dir: Path):
    """Verify manifest.sha256 against the manifest that is actually on disk.

    Two generations exist (see manifest.write). Current: manifest_digest.json exists
    and manifest.sha256 is a sha256sum line for the FILE's bytes. Legacy: no
    manifest_digest.json, and manifest.sha256 holds the sha256 of the canonical JSON
    of the manifest dict. A legacy digest is checked by reconstructing that canonical
    JSON from the YAML; if the round-trip cannot reproduce it, that is reported as
    unverifiable, not as tampering, because YAML round-tripping is not guaranteed
    lossless.
    """
    run_dir = Path(run_dir)
    mpath, spath = run_dir / "manifest.yaml", run_dir / "manifest.sha256"
    name = "manifest.sha256 verifies manifest.yaml"
    if not (mpath.is_file() and spath.is_file()):
        r.add(name, False, "manifest.yaml or manifest.sha256 missing", status="unavailable")
        return
    try:
        recorded = spath.read_text(encoding="utf-8").split()[0]
    except Exception as exc:                                     # noqa: BLE001
        r.add(name, False, f"unreadable manifest.sha256: {exc}", status="unavailable")
        return
    file_digest = hashlib.sha256(mpath.read_bytes()).hexdigest()
    if (run_dir / "manifest_digest.json").is_file():
        r.add(name, recorded == file_digest,
              f"file-checksum generation: recorded {recorded[:16]}..., file {file_digest[:16]}...")
        return
    canonical = json.dumps(yaml.safe_load(mpath.read_text(encoding="utf-8")),
                           sort_keys=True, separators=(",", ":"), default=str)
    content_digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    if recorded == content_digest:
        r.add(name, True, f"legacy canonical-JSON generation: digest {recorded[:16]}... "
                          f"reproduced from manifest.yaml")
    elif recorded == file_digest:
        r.add(name, True, f"file checksum {recorded[:16]}... (no manifest_digest.json)")
    else:
        r.add(name, False,
              f"legacy generation: recorded {recorded[:16]}... matches neither the file "
              f"({file_digest[:16]}...) nor its canonical JSON ({content_digest[:16]}...); "
              f"YAML round-trip may be lossy, so this is unverifiable rather than proof "
              f"of modification", status="unavailable")


def capture_drops(r, cap_stats, max_pct: float):
    """Kernel drop rate per interface, denominator = captured + dropped.

    A missing drop statistic is UNAVAILABLE, not zero. Reading None as 0 let a capture
    whose tcpdump never reported statistics pass the drop gate unexamined. A recorded
    0 drops is 0 % whatever the denominator, so a missing captured-count matters only
    when drops are non-zero. (capture.py's parser matches only the plural "packets",
    so tcpdump's "1 packet captured" on a near-idle interface leaves it None.)
    """
    name = f"capture drop rate <= {max_pct}%"
    per, missing = {}, []
    for c in cap_stats:
        st = c.get("stats") or {}
        d, got = st.get("packets_dropped_by_kernel"), st.get("packets_captured")
        if d is None or (d and got is None):
            missing.append(c["iface"])
            continue
        tot = d + (got or 0)
        per[c["iface"]] = 100.0 * d / tot if tot else 0.0
    if missing:
        r.add(name, False, f"drop statistics unavailable on {missing}", status="unavailable")
        return
    worst = max(per.values(), default=0.0)
    r.add(name, bool(per) and worst <= max_pct,
          f"worst {worst:.4f}% (dropped / (captured + dropped)); "
          f"non-zero: { {k: round(v, 4) for k, v in per.items() if v} or 'none'}")


def captures_complete(r, pcaps):
    """Every capture ends on a record boundary.

    tcpdump stopped by SIGTERM flushes whole records. A trailing partial record means
    the writer was cut off (killed, disk full), so the capture may also be missing
    packets that no other check would notice.
    """
    from pcap_reader import scan                                 # noqa: PLC0415
    res = {Path(p).name: scan(p) for p in pcaps}
    bad = {k: (v.get("reason") or f"{v['trailing_bytes']} trailing bytes")
           for k, v in res.items() if not v.get("complete")}
    r.add("pcaps end on a record boundary (no partial capture)", bool(res) and not bad,
          bad or f"{len(res)} captures, {sum(v['records'] for v in res.values())} records")


def host_cpu(r, raw: Path, win_open=None, win_close=None,
             peak_max=CPU_PEAK_MAX_PCT, sustained_pct=CPU_SUSTAINED_PCT,
             sustained_s=CPU_SUSTAINED_S):
    """Both halves of A.5 #4, from the per-sample host-metrics table.

    Peak: every sample over the whole run must be below `peak_max` (unchanged from the
    previous validators, which used the summary maximum). Sustained: no stretch of
    consecutive samples above `sustained_pct` lasting `sustained_s` or more of TIME
    inside the measurement window.

    Duration is measured, not counted. Each sample is a /proc/stat jiffy delta since
    the previous successful read, so it describes the interval (t[i-1], t[i]] however
    long that was. Counting samples instead let exactly the case this gate exists for
    through: under load the sampler is delayed, so a 15 s stall at 80 % arrived as ONE
    sample and passed. Intervals are clipped to the window. The first sample in the
    file has no known start and contributes no duration.
    """
    raw = Path(raw)
    peak_name = f"host CPU below {peak_max}% peak"
    sus_name = f"host CPU not sustained above {sustained_pct}% for >= {sustained_s:.0f}s"
    path = raw / "host_metrics" / "host_metrics.csv"
    if not path.is_file():
        reason = f"{path} not found"
        r.add(peak_name, False, reason, status="unavailable")
        r.add(sus_name, False, reason, status="unavailable")
        return
    rows = read_table(path)
    cpu = [(_epoch(x["t_wall_utc"]), float(x["cpu_percent"])) for x in rows
           if x.get("cpu_percent") not in ("", None)]
    if not cpu:
        r.add(peak_name, False, "no CPU samples", status="unavailable")
        r.add(sus_name, False, "no CPU samples", status="unavailable")
        return
    peak = max(v for _, v in cpu)
    r.add(peak_name, peak < peak_max,
          f"{len(cpu)} samples, max {peak}%, mean {sum(v for _, v in cpu) / len(cpu):.3f}%")

    if win_open is None or win_close is None:
        r.add(sus_name, False, "measurement window not recorded", status="unavailable")
        return
    # (start, end, cpu) for every sample whose interval overlaps the window.
    spans, bad = [], []
    for (t_prev, _), (t, v) in zip(cpu, cpu[1:]):
        if t <= win_open or t_prev >= win_close:
            continue
        if t <= t_prev:
            bad.append(f"{t_prev:.3f} -> {t:.3f}")
            continue
        spans.append((max(t_prev, win_open), min(t, win_close), v))
    if bad:
        # A non-increasing wall clock gives no usable duration. Reported, not raised,
        # so the checks after this one still run.
        r.add(sus_name, False, f"non-increasing sample timestamps in the window: {bad[:3]}",
              status="unavailable")
        return
    if len(spans) < 2:
        r.add(sus_name, False, f"{len(spans)} sample intervals inside the window",
              status="unavailable")
        return
    longest = cur = 0.0
    for start, end, v in spans:
        cur = cur + (end - start) if v > sustained_pct else 0.0
        longest = max(longest, cur)
    # Epoch seconds near 1.8e9 carry ~1e-7 s of float noise; without the tolerance a
    # stretch of exactly sustained_s can sum to just under it and pass.
    r.add(sus_name, longest < sustained_s - 1e-6,
          f"{len(spans)} in-window sample intervals covering "
          f"{sum(e - s for s, e, _ in spans):.1f}s; longest stretch above "
          f"{sustained_pct}% = {longest:.3f}s (limit {sustained_s:.0f}s)")


def residual_state(r, link_pattern: str):
    """Live host state after cleanup. Meaningful only right after a run.

    `ip netns list` was dropped: Mininet's namespaces are unnamed, so it is always 0
    and can never fail. Bridges are counted by type, filtered to Mininet switch names,
    instead of through brctl, whose absence used to read as "no bridges".
    """
    from validate import _shell                                  # noqa: PLC0415
    residue = {
        "mn_links": _shell(f"ip -o link show 2>/dev/null | grep -cE '{link_pattern}' || true"),
        "mn_bridges": _shell("ip -o link show type bridge 2>/dev/null "
                             "| grep -cE '^[0-9]+: s[0-9]+[:@]' || true"),
        "mn_procs": _shell("pgrep -c -f '[m]ininet:' 2>/dev/null || true"),
        "tcpdump": _shell("pgrep -c -x tcpdump 2>/dev/null || true"),
    }
    r.add("no residual Mininet state after cleanup",
          all((x or "0").strip() in ("0", "") for x in residue.values()), residue)
