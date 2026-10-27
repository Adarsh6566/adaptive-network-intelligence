"""Stage 4 Part B core: the 1 s surface, the splits, and the two missingness strategies.

WHAT CHANGES FROM STAGE 3 AND WHAT DOES NOT. The forecasting problem is unchanged:
predict utilization 10 seconds ahead. The telemetry resolution becomes 1 s, so the
horizon is 10 BINS instead of 1, and the telemetry is degraded by the Part A MCAR engine.
Everything expressed in Stage 3 as a bin count is re-expressed here in SECONDS and
converted, because copying bin indices across a 10x resolution change would silently
shrink every model's temporal reach by 10x. See docs/stage4/part-b-design-decisions.md.

WHY THIS MODULE OWNS ITS OWN FEATURE BUILDER. code/prediction/features.py cannot be
reused at H = 10 for two independent reasons, and neither is a defect in it:

  1. Its rolling windows read u(b-w) .. u(b-1). At H = 1 that is causal; at H = 10 the
     index b-1 is six seconds into the future of the forecast origin, and build() itself
     raises AssertionError on exactly that. Part B shifts rolling windows to end at
     b - H.
  2. It assumes every index it reads holds a value. Under MCAR most do not.

Stage 3's module is therefore left untouched and Stage 3 stays reproducible.

THE TWO STRATEGIES ARE INDEX MAPS, WHICH IS WHY THEY CANNOT LEAK. A strategy is a
function from "the index a model wants" to "the index it is actually allowed to read",
or None. Both maps satisfy src[i] <= i by construction, so no strategy can reach forward
in time no matter what a model asks for -- causality is a property of the map, not of
each model's good behaviour.

  strict : src[i] = i if bin i was observed, else None
  lofc   : src[i] = the largest observed index <= i, else None   (this IS forward-fill)

Part A recorded that persistence under missingness is forward-fill and left the
resolution to Part B. The resolution is to make it a declared experimental factor rather
than a hidden convention, so that `lofc` rows carry the staleness they depended on.
"""

import math
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "prediction"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "observability"))

import dataset                                                      # noqa: E402

CANONICAL_RUN = "experiments/runs/s3pilot_workload_v1_20261005T092544Z"

# --- the surface, fixed by Decision 3 -------------------------------------------------
DELTA_S = 1
HORIZON_S = 10

# --- split boundaries in SECONDS, so they cover the same wall-clock stretches as the
# --- Stage 3 split did at delta = 10 s (bins 108 / 144 / 180).
TRAIN_END_S = 1080
VAL_END_S = 1440
TEST_END_S = 1800

GUARD_S = 30                 # Stage 3's +/-3 bins at delta = 10 s
SEASONAL_S = 600             # the configured diurnal cycle, not a measured estimate
BLOCK_S = 60                 # Stage 3's BLOCK_LEN = 6 bins at delta = 10 s

RATES_PCT = (0, 10, 20, 30, 40, 60, 80)
N_REPLICATES = 20
PRIMARY = ["c1 R1->R2", "c3 R1->R3", "c4 R3->R4"]

# A rolling statistic needs at least this many OBSERVED bins inside its window. Computing
# a mean over the observed subset of a window is not imputation: it is an estimate from
# available data, and the count that produced it is recorded per row.
MIN_WINDOW_OBS = 2

STRATEGIES = ("strict", "lofc")


def to_bins(seconds, delta_s=DELTA_S):
    """Seconds -> bins, refusing a conversion that is not exact."""
    b = seconds / delta_s
    if abs(b - round(b)) > 1e-9:
        raise ValueError(f"{seconds}s is not a whole number of {delta_s}s bins")
    return int(round(b))


# =====================================================================================
# Surface
# =====================================================================================

class Surface:
    """The canonical complete telemetry at delta = 1 s, plus the Part B split.

    `util` is GROUND TRUTH. It is used for two things only: to be degraded into a
    model's inputs, and to score predictions. A model never sees it directly.
    """

    def __init__(self, series, meta, delta_s=DELTA_S):
        self.delta_s = delta_s
        self.meta = meta
        self.h = to_bins(HORIZON_S, delta_s)
        self.seasonal = to_bins(SEASONAL_S, delta_s)
        self.block = to_bins(BLOCK_S, delta_s)
        self.guard = to_bins(GUARD_S, delta_s)

        self.train_end = to_bins(TRAIN_END_S, delta_s)
        self.val_end = to_bins(VAL_END_S, delta_s)
        self.test_end = to_bins(TEST_END_S, delta_s)

        # Every primary series must agree on length, or the splits mean different
        # things for different links.
        lens = {k: s.n for k, s in series.items() if k in PRIMARY}
        if len(set(lens.values())) != 1:
            raise ValueError(f"primary series differ in length: {lens}")
        self.n_bins_available = next(iter(lens.values()))
        if self.n_bins_available < self.test_end:
            raise ValueError(f"surface has {self.n_bins_available} bins, need "
                             f"{self.test_end}")

        self.series = series
        ev = (meta.get("event") or {})
        self.event_bin = ev.get("bin_index")

    # -- split membership --------------------------------------------------------------
    @property
    def train_bins(self):
        return list(range(0, self.train_end))

    @property
    def val_bins(self):
        return list(range(self.train_end, self.val_end))

    @property
    def test_bins(self):
        return list(range(self.val_end, self.test_end))

    def guarded_train_bins(self):
        """Training targets with a +/-GUARD_S window around the event removed.

        The event is a step change in offered load. A training row whose target sits on
        the step learns the transient as if it were ordinary dynamics, so Stage 3
        excluded a guard band and Part B preserves it in seconds.
        """
        if self.event_bin is None:
            return self.train_bins, {"event_bin": None, "excluded": 0}
        lo, hi = self.event_bin - self.guard, self.event_bin + self.guard
        keep = [b for b in self.train_bins if not (lo <= b <= hi)]
        return keep, {"event_bin": self.event_bin, "guard_bins": self.guard,
                      "excluded_range": [lo, hi],
                      "excluded": len(self.train_bins) - len(keep)}

    def split_dict(self):
        keep, ev = self.guarded_train_bins()
        return {
            "delta_s": self.delta_s,
            "horizon_bins": self.h,
            "horizon_s": HORIZON_S,
            "boundaries_s": {"train": [0, TRAIN_END_S],
                             "val": [TRAIN_END_S, VAL_END_S],
                             "test": [VAL_END_S, TEST_END_S]},
            "boundaries_bins": {"train": [0, self.train_end],
                                "val": [self.train_end, self.val_end],
                                "test": [self.val_end, self.test_end]},
            "n_train_bins": len(self.train_bins),
            "n_train_bins_after_guard": len(keep),
            "n_val_bins": len(self.val_bins),
            "n_test_bins": len(self.test_bins),
            "bins_available": self.n_bins_available,
            "bins_dropped_tail": self.n_bins_available - self.test_end,
            "event_guard": ev,
            "equivalent_stage3_bins_at_10s": {"train": [0, 108], "val": [108, 144],
                                              "test": [144, 180]},
            "note": ("boundaries are defined in seconds so train/val/test cover the "
                     "identical wall-clock stretches as the Stage 3 split; the test "
                     "window is 360 bins here against 36 there, same 360 seconds"),
        }


def load_surface(root=".", run_dir=CANONICAL_RUN, delta_s=DELTA_S):
    series, meta = dataset.load(str(Path(root) / run_dir), delta_s=delta_s)
    return Surface(series, meta, delta_s=delta_s)


# =====================================================================================
# Missingness strategies, as index maps
# =====================================================================================

def resolve_strict(mask):
    """src[i] = i when bin i was observed, else None. Nothing is ever invented."""
    return [None if m else i for i, m in enumerate(mask)]


def resolve_lofc(mask):
    """src[i] = the most recent observed index <= i, else None.

    This is last-observation-carried-forward, i.e. forward-fill, named rather than
    smuggled in. Staleness is i - src[i] and is reported for every row that uses it.
    """
    out, last = [], None
    for i, m in enumerate(mask):
        if not m:
            last = i
        out.append(last)
    return out


def resolver(strategy, mask):
    if strategy == "strict":
        return resolve_strict(mask)
    if strategy == "lofc":
        return resolve_lofc(mask)
    raise ValueError(f"unknown strategy {strategy!r}")


# =====================================================================================
# Feature specification, expressed in seconds
# =====================================================================================

# Stage 3's SHORT_LAGS were 1,2,3,4,7,13 bins at delta = 10 s, i.e. 10,20,30,40,70,130
# seconds of reach. The reach is what is preserved here, not the index.
SHORT_LAGS_S = [
    (10, "the most recent observation the horizon allows; alone it is persistence"),
    (20, "one bin further back: first-difference information"),
    (30, "short-memory decay"),
    (40, "last lag before Stage 3's 10 s acf fell below ~0.6"),
    (70, "one minute back"),
    (130, "two minutes back, near the knee of the Stage 3 decay"),
]
LONG_LAGS_S = [(310, "five minutes back, near the half-period acf trough")]
ROLL_S = [(60, "one-minute causal mean/sd: level and local volatility")]
ROLL_LONG_S = [(300, "five-minute causal mean/sd: slow level, half the cycle")]


class PBSpec:
    """A Part B feature set. Lags and windows are given in seconds and converted once.

    Rolling windows end at b - H, not b - 1. At H = 1 those coincide, which is why
    Stage 3 could define them the other way; at H = 10 they do not.
    """

    def __init__(self, name, lags_s, roll_s, seasonal_s=None, cycle=False,
                 horizon_s=HORIZON_S, delta_s=DELTA_S):
        self.name = name
        self.delta_s = delta_s
        self.horizon_s = horizon_s
        self.h = to_bins(horizon_s, delta_s)
        self.lags = [(f"lag{s}s", to_bins(s, delta_s), why) for s, why in lags_s]
        self.rolls = [(f"roll{s}s", to_bins(s, delta_s), why) for s, why in roll_s]
        self.seasonal = to_bins(seasonal_s, delta_s) if seasonal_s else None
        self.cycle = bool(cycle)

        bad = [n for n, l, _ in self.lags if l < self.h]
        if bad:
            raise ValueError(f"lags {bad} are shorter than the horizon {self.h} bins, "
                             f"which would read past the forecast origin")

    @property
    def columns(self):
        cols = [n for n, _, _ in self.lags]
        for n, _, _ in self.rolls:
            cols += [f"{n}_mean", f"{n}_sd"]
        if self.seasonal:
            cols.append(f"seasonal{self.seasonal}")
        if self.cycle:
            cols += ["cycle_sin", "cycle_cos"]
        return cols

    @property
    def max_lag(self):
        m = max([l for _, l, _ in self.lags] or [0])
        for _, w, _ in self.rolls:
            m = max(m, self.h + w - 1)
        if self.seasonal:
            m = max(m, self.seasonal)
        return m

    @property
    def first_valid_target(self):
        return max(self.max_lag, self.h)

    def as_dict(self):
        return {
            "name": self.name,
            "delta_s": self.delta_s,
            "horizon_s": self.horizon_s,
            "horizon_bins": self.h,
            "target": "u(b); every feature index is <= b - H, enforced per row",
            "lags": [{"column": n, "lag_bins": l, "lag_s": l * self.delta_s,
                      "reads": f"u(b-{l})", "why": w} for n, l, w in self.lags],
            "rolling": [{"columns": [f"{n}_mean", f"{n}_sd"], "window_bins": w,
                         "window_s": w * self.delta_s,
                         "reads": f"u(b-{self.h + w - 1}) .. u(b-{self.h})",
                         "ends_at_forecast_origin": True, "why": w2}
                        for n, w, w2 in self.rolls],
            "seasonal_lag_bins": self.seasonal,
            "cycle_encoding": ("sin/cos of the forecast origin's phase, from the bin "
                               "index alone -- a clock, not an observation"
                               if self.cycle else None),
            "columns": self.columns,
            "max_lag_bins": self.max_lag,
            "first_valid_target_bin": self.first_valid_target,
            "min_window_observations": MIN_WINDOW_OBS,
            "excluded_by_design": [
                "any index > b - H",
                "other links' series",
                "intended demand (workload_schedule.json, offered_load.csv)",
                "the event label and its timing",
                "the canonical value of any bin the mask removed",
            ],
        }


def short_spec(delta_s=DELTA_S):
    return PBSpec("short", SHORT_LAGS_S, ROLL_S, delta_s=delta_s)


def full_spec(delta_s=DELTA_S):
    return PBSpec("full", SHORT_LAGS_S + LONG_LAGS_S, ROLL_S + ROLL_LONG_S,
                  seasonal_s=SEASONAL_S, cycle=True, delta_s=delta_s)


# =====================================================================================
# Masked feature construction
# =====================================================================================

def _gather(src, util, idx):
    """Resolve one wanted index through the strategy map. Returns (value, staleness)."""
    if idx < 0 or idx >= len(src):
        return None, None
    s = src[idx]
    if s is None:
        return None, None
    return util[s], idx - s


def build_rows(util, src, spec, target_bins, target_mask=None):
    """Build the design matrix under one strategy.

    Returns a dict with parallel lists over USABLE rows only, plus the bins that were
    not usable and why. A row is usable when every feature it needs resolved to some
    observed bin; `strict` therefore loses rows as the missing rate climbs, and that
    loss is the `coverage` result rather than something to paper over.

    `targets` are canonical util[b]. That is right for SCORING, which is always against
    complete ground truth. It is wrong for FITTING when bin b was removed: the label
    would be a value the collector never delivered. Rows built for fitting must
    therefore pass the mask as `target_mask`; a removed target then makes the row
    unusable ("target_unobserved") and its value is never read. Until 2026-10-27 the
    training path did not pass the mask, so fitted models learned from hidden labels.
    """
    n = len(util)
    h = spec.h
    lo = max(spec.first_valid_target, h)

    rows, targets, tbins, maxsrc, stale_max, win_obs = [], [], [], [], [], []
    unusable = []

    for b in target_bins:
        if b < lo or b >= n:
            unusable.append((b, "warm_in"))
            continue
        if target_mask is not None and target_mask[b]:
            unusable.append((b, "target_unobserved"))
            continue

        feats = []
        used = -1
        worst_stale = 0
        min_obs = None
        ok = True

        for _, lag, _ in spec.lags:
            v, st = _gather(src, util, b - lag)
            if v is None:
                ok = False
                break
            feats.append(v)
            used = max(used, src[b - lag])
            worst_stale = max(worst_stale, st)
        if not ok:
            unusable.append((b, "lag_unavailable"))
            continue

        for _, w, _ in spec.rolls:
            hi_i = b - h
            lo_i = hi_i - w + 1
            vals, srcs = [], []
            for i in range(lo_i, hi_i + 1):
                v, st = _gather(src, util, i)
                if v is None:
                    continue
                vals.append(v)
                srcs.append(src[i])
                worst_stale = max(worst_stale, st)
            # Distinct source bins, so that under lofc a single observation carried
            # across a long gap is not counted as many independent observations.
            n_obs = len(set(srcs))
            min_obs = n_obs if min_obs is None else min(min_obs, n_obs)
            if n_obs < MIN_WINDOW_OBS:
                ok = False
                break
            feats.append(statistics.fmean(vals))
            feats.append(statistics.pstdev(vals) if len(vals) > 1 else 0.0)
            used = max(used, max(srcs))
        if not ok:
            unusable.append((b, "window_too_sparse"))
            continue

        if spec.seasonal:
            v, st = _gather(src, util, b - spec.seasonal)
            if v is None:
                unusable.append((b, "seasonal_unavailable"))
                continue
            feats.append(v)
            used = max(used, src[b - spec.seasonal])
            worst_stale = max(worst_stale, st)

        if spec.cycle:
            period = spec.seasonal or to_bins(SEASONAL_S, spec.delta_s)
            phase = ((b - h) % period) / period
            feats.append(math.sin(2 * math.pi * phase))
            feats.append(math.cos(2 * math.pi * phase))

        if used > b - h:
            raise AssertionError(
                f"causality violation: row for target {b} read index {used} > {b - h}")

        rows.append(feats)
        targets.append(util[b])          # observed if target_mask was given; see docstring
        tbins.append(b)
        maxsrc.append(used)
        stale_max.append(worst_stale)
        win_obs.append(min_obs if min_obs is not None else -1)

    return {"rows": rows, "targets": targets, "tbins": tbins, "max_index_used": maxsrc,
            "max_staleness": stale_max, "min_window_obs": win_obs,
            "unusable": unusable, "columns": spec.columns,
            "n_requested": len(target_bins), "n_usable": len(rows)}


# =====================================================================================
# History aggregates that are strategy-invariant by construction
# =====================================================================================

def observed_prefix_ewma(util, mask, alpha):
    """state[i] = EWMA over the OBSERVED values at indices <= i, or None.

    Strategy-invariant on purpose. Carrying an already-observed value forward and then
    averaging it in again would weight one measurement by how long the outage after it
    lasted, which is an artifact of the mask rather than a property of the traffic. So
    this recursion simply skips absent bins, for both strategies, and the model is
    reported once instead of twice.
    """
    out, s = [], None
    for i, m in enumerate(mask):
        if not m:
            s = util[i] if s is None else alpha * util[i] + (1 - alpha) * s
        out.append(s)
    return out


def observed_window_mean(util, mask, width, h):
    """mean over observed bins in [b-h-width+1, b-h], keyed by target bin b."""
    n = len(util)
    pre_sum, pre_cnt = [0.0] * (n + 1), [0] * (n + 1)
    for i in range(n):
        pre_sum[i + 1] = pre_sum[i] + (0.0 if mask[i] else util[i])
        pre_cnt[i + 1] = pre_cnt[i] + (0 if mask[i] else 1)

    def at(b):
        hi = b - h
        lo = hi - width + 1
        if hi < 0:
            return None
        lo = max(lo, 0)
        c = pre_cnt[hi + 1] - pre_cnt[lo]
        if c == 0:
            return None
        return (pre_sum[hi + 1] - pre_sum[lo]) / c

    return at
