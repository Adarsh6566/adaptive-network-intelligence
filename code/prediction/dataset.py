"""Load the canonical Stage 3 telemetry as per-link time series.

READ-ONLY with respect to the artifact. This module opens
experiments/runs/<run_id>/derived/link_telemetry_10s.csv and nothing else writes
there; the canonical run is frozen.

WHY A LOADER AND NOT pandas. Nothing is installed: no numpy, no pandas, no scipy,
no sklearn, no statsmodels. The repository already hand-writes its pcap reader for
the same reason (no outbound TCP from WSL, see docs/environment/offline_packages.md).
A 180-point series per link does not need a dataframe, and a plain list of floats
makes the causality of every later operation inspectable.

COMPLETENESS IS CHECKED, NOT ASSUMED. load() raises on a non-contiguous bin index, a
missing utilization cell, or a series of the wrong length. Section 22 of the Part B
brief asks for missing values to be checked explicitly rather than silently dropped,
so a gap is an error here rather than a shorter list downstream.
"""

import csv
import json
from pathlib import Path

# The directed series carrying the workload under routing profile primary_r2.
# Everything else is either acknowledgement traffic or exactly idle; see
# classify_series().
LOADED_DIR = {"c1": "R1->R2", "c2": "R2->R4", "c3": "R1->R3",
              "c4": "R3->R4", "c5": "R1->R5", "c6": "R5->R4"}

TARGET_COLUMN = "pcap_utilization_total"


class Series:
    """One directed core link's utilization series, plus its identity."""

    def __init__(self, link_id, direction, util, bin_start_epoch, capacity_bps,
                 role, egress_iface):
        self.link_id = link_id
        self.direction = direction
        self.util = util                      # list[float], index == bin_index
        self.bin_start_epoch = bin_start_epoch
        self.capacity_bps = capacity_bps
        self.role = role
        self.egress_iface = egress_iface

    @property
    def key(self):
        return f"{self.link_id} {self.direction}"

    @property
    def n(self):
        return len(self.util)

    def is_loaded(self):
        """True for the direction that carries forwarded workload on this link."""
        return LOADED_DIR.get(self.link_id) == self.direction

    # A series whose peak utilization is below this carries less than the probe and
    # ARP traffic that rides on a loaded link, so it is idle for modelling purposes.
    #
    # The threshold is not a guess at a round number. On this artifact c5 and c6 sit
    # at exactly 0 in 177 of 180 bins and at 2.8e-06 in three -- that is one ~70-byte
    # frame per bin, an ARP refresh. The reverse directions, which do carry
    # acknowledgements, bottom out at 2.5e-03. The two groups are separated by three
    # orders of magnitude, and 1e-04 sits in the gap.
    #
    # Exact equality was the first test used here and it was wrong: it called c5/c6
    # "loaded" because three stray frames made max != min, which then put four
    # effectively-empty series into the headline aggregate.
    IDLE_MAX_UTIL = 1e-4

    def classify(self):
        """'loaded' | 'reverse' | 'idle'.

        Reported separately throughout, because averaging over all twelve series
        would let eight nearly-trivial ones dominate any network-wide number.
        """
        if max(self.util) < self.IDLE_MAX_UTIL:
            return "idle"
        return "loaded" if self.is_loaded() else "reverse"

    def degeneracy(self):
        """Why a series may be unmodellable, as numbers rather than a label."""
        import statistics
        u = self.util
        nz = sum(1 for v in u if v != 0.0)
        return {
            "class": self.classify(),
            "nonzero_bins": nz,
            "zero_bins": self.n - nz,
            "distinct_values": len(set(u)),
            "max": max(u),
            "sd": statistics.pstdev(u) if self.n > 1 else 0.0,
            "mean_abs_diff": (statistics.fmean(
                abs(u[i] - u[i - 1]) for i in range(1, self.n)) if self.n > 1 else 0.0),
        }

    def __repr__(self):
        return f"<Series {self.key} n={self.n} class={self.classify()}>"


def load(run_dir, delta_s=10, target_column=TARGET_COLUMN):
    """Return {key: Series} for every directed core link, plus metadata.

    Only bins flagged bin_complete=1 are kept. The final bin of every run is short
    (the window is not an exact multiple of the aggregation interval) and in this
    artifact also lands after traffic stop, so it is a real measurement of a
    different thing and is excluded rather than mixed in.
    """
    run_dir = Path(run_dir)
    path = run_dir / "derived" / f"link_telemetry_{delta_s}s.csv"
    if not path.is_file():
        raise FileNotFoundError(path)

    rows = list(csv.DictReader(path.open(newline="", encoding="utf-8")))
    if target_column not in rows[0]:
        raise KeyError(f"{target_column} not in {sorted(rows[0])}")

    staged = {}
    dropped_incomplete = 0
    for r in rows:
        key = (r["link_id"], r["direction"])
        if r["bin_complete"] != "1":
            dropped_incomplete += 1
            continue
        if r[target_column] in ("", None):
            raise ValueError(
                f"{key} bin {r['bin_index']}: {target_column} is empty. This loader "
                f"refuses to impute or skip; fix the derivation instead.")
        staged.setdefault(key, []).append(r)

    out = {}
    lengths = set()
    for key, rs in staged.items():
        rs.sort(key=lambda x: int(x["bin_index"]))
        idx = [int(x["bin_index"]) for x in rs]
        if idx != list(range(idx[0], idx[0] + len(idx))):
            raise ValueError(f"{key}: bin_index is not contiguous: "
                             f"{idx[:5]}...{idx[-5:]}")
        if idx[0] != 0:
            raise ValueError(f"{key}: series does not start at bin 0 (starts {idx[0]})")
        caps = {int(x["capacity_bps"]) for x in rs}
        if len(caps) != 1:
            raise ValueError(f"{key}: capacity changes mid-run: {caps}")
        s = Series(
            link_id=key[0], direction=key[1],
            util=[float(x[target_column]) for x in rs],
            bin_start_epoch=[float(x["bin_start_epoch"]) for x in rs],
            capacity_bps=caps.pop(),
            role=rs[0]["role"], egress_iface=rs[0]["egress_iface"])
        out[s.key] = s
        lengths.add(s.n)

    if len(lengths) != 1:
        raise ValueError(f"series have differing lengths: {sorted(lengths)}")

    meta = run_meta(run_dir, delta_s)
    meta["n_bins"] = lengths.pop()
    meta["n_series"] = len(out)
    meta["dropped_incomplete_rows"] = dropped_incomplete
    meta["target_column"] = target_column
    return out, meta


def run_meta(run_dir, delta_s=10):
    """Identity and time base of the source run, for the experiment manifest."""
    run_dir = Path(run_dir)
    raw = run_dir / "raw"
    win = json.loads((raw / "measurement_window.json").read_text(encoding="utf-8"))
    sched = json.loads((raw / "workload_schedule.json").read_text(encoding="utf-8"))
    ev = [json.loads(l) for l in (raw / "events.jsonl")
          .read_text(encoding="utf-8").splitlines() if l.strip()]
    by = {}
    for e in ev:
        by.setdefault(e["event_type"], e)
    t_open_run = by["measurement_window_open"]["t_run_s"]

    event = None
    if "workload_intensity_change" in by:
        e = by["workload_intensity_change"]
        off = e["t_run_s"] - t_open_run
        event = {
            "event_type": "workload_intensity_change",
            "scheduled_offset_s": e["params"].get("scheduled_at_s"),
            "actual_offset_s": round(off, 6),
            "firing_error_ms": e["params"].get("firing_error_ms"),
            "scale": e["params"].get("scale"),
            "layers": e["params"].get("layers"),
            # Which bin CONTAINS the event instant. The bin is partly pre-event and
            # partly post-event, so it belongs to neither regime cleanly.
            "bin_index": int(off // delta_s),
        }

    period_s = float(((sched.get("meta") or {}).get("diurnal_period_s")
                      or _diurnal_period(run_dir)))
    return {
        "run_id": sched["meta"].get("run_id") or run_dir.name,
        "run_dir": str(run_dir),
        "delta_s": delta_s,
        "window_open_epoch": win["window_open_epoch"],
        "window_close_epoch": win["window_close_epoch"],
        "window_duration_s": win["window_duration_s"],
        "window_duration_monotonic_s": win["window_duration_monotonic_s"],
        "clock_skew_s": win["clock_skew_s"],
        "warmup_s_excluded": win["warmup_s_configured"],
        "master_seed": sched["meta"]["master_seed"],
        "sub_seeds": sched["meta"]["sub_seeds"],
        "diurnal_period_s": period_s,
        "diurnal_period_bins": period_s / delta_s,
        "event": event,
    }


def _diurnal_period(run_dir):
    import yaml
    cfg = yaml.safe_load((Path(run_dir) / "manifest.yaml").read_text(encoding="utf-8"))
    return float(((cfg.get("workload") or {}).get("diurnal") or {})["period_s"])


def summarise(series):
    """Per-series descriptive table, used to decide what is worth modelling."""
    import statistics
    out = {}
    for key, s in sorted(series.items()):
        u = s.util
        diffs = [abs(u[i] - u[i - 1]) for i in range(1, len(u))]
        out[key] = {
            "link_id": s.link_id, "direction": s.direction,
            "class": s.classify(), "role": s.role,
            "capacity_bps": s.capacity_bps, "n": s.n,
            "mean": statistics.fmean(u),
            "sd": statistics.pstdev(u) if s.n > 1 else 0.0,
            "min": min(u), "max": max(u),
            "mean_abs_diff": statistics.fmean(diffs) if diffs else 0.0,
            "nonzero_bins": sum(1 for v in u if v != 0.0),
            "distinct_values": len(set(u)),
        }
    return out
