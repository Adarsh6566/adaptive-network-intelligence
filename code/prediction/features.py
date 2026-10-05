"""Causal feature construction for one-step-ahead utilization forecasting.

THE CONTRACT, AND IT IS THE POINT OF THIS FILE.

A supervised row is indexed by its TARGET bin `b`. The target is u(b); the forecast
origin is t = b - 1. Every feature of row b is a function of u(.) at indices <= b-1
ONLY. Nothing at index b or beyond may be read, directly or through a rolling window.

Indexing by the target rather than by the origin is deliberate: it makes the forbidden
region a single comparison (`index < b`), which build() asserts for every feature of
every row via max_index_used, and which test_prediction.py re-checks independently by
perturbing the future and confirming the features do not move.

H = 1: one 10 s bin ahead. Longer horizons are a later change and would shift every
lag by H, which is why the horizon is a parameter here rather than a constant.

WHAT IS DELIBERATELY NOT A FEATURE. The run's own workload schedule
(raw/offered_load.csv, raw/workload_schedule.json) states the intended demand for
every second, including the x1.6 intensity event. It is a perfect predictor and it is
future knowledge -- a deployed forecaster would not hold the generator's plan. It is
used only as ground truth when interpreting errors, never as an input. The same goes
for event labels and for any other link's series: section 16 keeps this baseline
strictly local in order to leave room for a later network-aware comparison.
"""

import math
import statistics

# Lags are expressed relative to the TARGET index b.
#
#   lag k  ->  u(b - k)
#
# so lag 1 is the most recent observation available at the forecast origin and is
# exactly the persistence prediction. The brief lists lags relative to the origin t
# (u(t), u(t-1), u(t-2), u(t-3), u(t-6), u(t-12), u(t-30)); with b = t + 1 those are
# lags 1, 2, 3, 4, 7, 13, 31 here.
#
# Each entry is (name, lag, justification).
SHORT_LAGS = [
    ("lag1", 1, "u(t): the most recent observation; alone it is the persistence model"),
    ("lag2", 2, "u(t-1): first difference information, acf2 ~ 0.70"),
    ("lag3", 3, "u(t-2): short-memory decay still well above zero"),
    ("lag4", 4, "u(t-3): last lag before the acf falls below ~0.6"),
    ("lag7", 7, "u(t-6): one minute back, acf ~ 0.5"),
    ("lag13", 13, "u(t-12): two minutes back, acf ~ 0.4; near the knee of the decay"),
]
LONG_LAGS = [
    ("lag31", 31, "u(t-30): five minutes back, near the half-period acf trough"),
]


def seasonal_lag_bins(period_s, delta_s):
    """Bins between a target and the same phase one cycle earlier.

    Derived from the CONFIGURED period, not from the measured one. The blind
    local-maximum search on this artifact reports 560-590 s against a configured
    600 s; those estimates differ per link (c3 560 s, c1/c2/c4 590 s) and are
    themselves estimated from the series being predicted. Using them would make the
    feature definition depend on the data it is applied to, and would give different
    links different features for no principled reason. 600 s / 10 s = 60 bins exactly,
    and the discrepancy is recorded in the manifest instead of being chased.
    """
    lag = period_s / delta_s
    if abs(lag - round(lag)) > 1e-9:
        raise ValueError(f"period {period_s}s is not a whole number of {delta_s}s bins")
    return int(round(lag))


class FeatureSpec:
    """A named, serialisable feature set. Written to feature_definition.json."""

    def __init__(self, name, lags, roll_windows, seasonal_lag=None,
                 cycle_bins=None, horizon=1):
        self.name = name
        self.lags = list(lags)                       # [(name, lag, why)]
        self.roll_windows = list(roll_windows)       # [(window, why)]
        self.seasonal_lag = seasonal_lag
        self.cycle_bins = cycle_bins
        self.horizon = horizon

    @property
    def columns(self):
        cols = [n for n, _, _ in self.lags]
        for w, _ in self.roll_windows:
            cols += [f"roll_mean_{w}", f"roll_sd_{w}"]
        if self.seasonal_lag:
            cols.append(f"seasonal_lag{self.seasonal_lag}")
        if self.cycle_bins:
            cols += ["cycle_sin", "cycle_cos"]
        return cols

    @property
    def max_lag(self):
        """Largest lookback, in bins, measured from the target index."""
        m = max([lag for _, lag, _ in self.lags] or [0])
        for w, _ in self.roll_windows:
            m = max(m, w)                 # window covers b-w .. b-1
        if self.seasonal_lag:
            m = max(m, self.seasonal_lag)
        return m

    @property
    def first_valid_target(self):
        """Smallest target index for which every feature is defined."""
        return self.max_lag

    def as_dict(self):
        return {
            "name": self.name,
            "horizon_bins": self.horizon,
            "target": "u(b) where b = t + horizon; features use indices <= b - horizon",
            "lags_relative_to_target": [
                {"column": n, "lag_bins": l, "reads": f"u(b-{l})", "why": w}
                for n, l, w in self.lags],
            "rolling": [
                {"columns": [f"roll_mean_{w}", f"roll_sd_{w}"], "window_bins": w,
                 "reads": f"u(b-{w}) .. u(b-1)", "why": why}
                for w, why in self.roll_windows],
            "seasonal_lag_bins": self.seasonal_lag,
            "seasonal_reads": (f"u(b-{self.seasonal_lag})" if self.seasonal_lag
                               else None),
            "cycle_bins": self.cycle_bins,
            "cycle_encoding": ("sin/cos of 2*pi*((b-1) mod P)/P, computed from the "
                               "bin index only -- a clock, not an observation"
                               if self.cycle_bins else None),
            "columns": self.columns,
            "max_lag_bins": self.max_lag,
            "first_valid_target_bin": self.first_valid_target,
            "excluded_by_design": [
                "any u(index >= b)",
                "other links' series (section 16: local baseline)",
                "raw/offered_load.csv and workload_schedule.json (intended demand "
                "is future knowledge)",
                "event labels and their timing",
            ],
        }


def short_spec(horizon=1):
    """Short-memory features only. Cheap in rows: usable from target bin 13."""
    return FeatureSpec(
        name="short",
        lags=SHORT_LAGS,
        roll_windows=[(6, "one-minute causal mean/sd: level and local volatility")],
        horizon=horizon)


def full_spec(period_s, delta_s, horizon=1):
    """Short-memory plus seasonal and cycle-position features.

    Costs 60 bins of warm-in, which on a 180-bin dataset is a third of the record.
    Whether that trade is worth it is an empirical question this stage answers by
    running both.
    """
    sl = seasonal_lag_bins(period_s, delta_s)
    return FeatureSpec(
        name="full",
        lags=SHORT_LAGS + LONG_LAGS,
        roll_windows=[(6, "one-minute causal mean/sd: level and local volatility"),
                      (30, "five-minute causal mean/sd: slow level, half the cycle")],
        seasonal_lag=sl,
        cycle_bins=sl,
        horizon=horizon)


def build(series_util, spec, bins=None):
    """Return (rows, targets, target_bins, max_index_used).

    `rows[i]` are the features for target bin `target_bins[i]`, `targets[i] = u(b)`.
    `max_index_used[i]` is the largest series index any feature of that row read; it
    is returned so the caller can assert causality rather than trust this docstring.
    """
    n = len(series_util)
    H = spec.horizon
    lo = max(spec.first_valid_target, H)
    candidate = range(lo, n) if bins is None else [b for b in bins if lo <= b < n]

    rows, targets, tbins, maxidx = [], [], [], []
    for b in candidate:
        feats = []
        used = -1

        for _, lag, _ in spec.lags:
            i = b - lag
            feats.append(series_util[i])
            used = max(used, i)

        for w, _ in spec.roll_windows:
            lo_i, hi_i = b - w, b - 1
            win = series_util[lo_i:hi_i + 1]
            feats.append(statistics.fmean(win))
            feats.append(statistics.pstdev(win) if len(win) > 1 else 0.0)
            used = max(used, hi_i)

        if spec.seasonal_lag:
            i = b - spec.seasonal_lag
            feats.append(series_util[i])
            used = max(used, i)

        if spec.cycle_bins:
            # Phase of the forecast ORIGIN (b - H), from the index alone. This reads
            # no measurement at all, so it cannot leak; it is a calendar.
            phase = ((b - H) % spec.cycle_bins) / spec.cycle_bins
            feats.append(math.sin(2 * math.pi * phase))
            feats.append(math.cos(2 * math.pi * phase))

        if used > b - H:
            raise AssertionError(
                f"causality violation: row for target {b} read index {used}, "
                f"which is not <= {b - H}")

        rows.append(feats)
        targets.append(series_util[b])
        tbins.append(b)
        maxidx.append(used)

    return rows, targets, tbins, maxidx


def restrict(rows, targets, tbins, maxidx, allowed_bins):
    """Keep only rows whose TARGET bin is in `allowed_bins`.

    Used to carve train/val/test out of one causal feature matrix. Note what this
    does NOT do: it does not restrict which indices a feature may read. A validation
    row legitimately reads training-period history, because at that point in time
    that history had happened. Forbidding it would model a forecaster with amnesia.
    What must never happen is the reverse -- a training row reading validation-period
    values -- and that is prevented by construction, since every feature index is
    <= b - H and the splits are contiguous and ordered.
    """
    allowed = set(allowed_bins)
    keep = [i for i, b in enumerate(tbins) if b in allowed]
    return ([rows[i] for i in keep], [targets[i] for i in keep],
            [tbins[i] for i in keep], [maxidx[i] for i in keep])
