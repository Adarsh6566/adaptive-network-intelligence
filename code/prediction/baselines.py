"""Untrained and lightly-tuned baselines.

Each predictor is a pure function of past observations, expressed over TARGET bin
indices so it lines up exactly with features.build(). None of them fits anything on
the evaluation window.

Persistence is not tuned -- there is nothing to tune -- and that is the point: it
fixes the difficulty of the dataset before any model is allowed to claim credit.
"""

import statistics


def persistence(util, target_bins, horizon=1):
    """yhat(b) = u(b - horizon).

    At horizon 1 this is yhat(t+1) = u(t), the brief's mandatory first baseline.
    """
    return [util[b - horizon] for b in target_bins]


def seasonal_naive(util, target_bins, seasonal_lag, horizon=1):
    """yhat(b) = u(b - seasonal_lag).

    The brief writes this as yhat(t+1) = y(t+1-60); with b = t+1 that is u(b-60),
    i.e. the same phase of the previous cycle. Note it is NOT u(t-60) = u(b-61):
    the phase-matched value is one bin later than a plain 60-lag of the origin, and
    getting that wrong by one bin would shift the whole feature out of phase.
    """
    if seasonal_lag < horizon:
        raise ValueError(f"seasonal_lag {seasonal_lag} < horizon {horizon}")
    return [util[b - seasonal_lag] for b in target_bins]


def drift(util, target_bins, horizon=1):
    """yhat(b) = u(b-h) + (u(b-h) - u(b-h-1)): persistence plus the last slope.

    Included because it is the cheapest way to find out whether the series' local
    trend is worth extrapolating at all. On a mean-reverting series it loses to
    persistence, which is itself informative.
    """
    out = []
    for b in target_bins:
        i = b - horizon
        step = util[i] - util[i - 1] if i - 1 >= 0 else 0.0
        out.append(util[i] + step)
    return out


def ewma_forecast(util, target_bins, alpha, horizon=1):
    """Simple exponential smoothing, recomputed causally for every target.

    The level at the forecast origin is

        S(i) = alpha * u(i) + (1 - alpha) * S(i-1),   S(0) = u(0)

    and the forecast is flat at that level: yhat(b) = S(b - horizon). The recursion
    is run forward from index 0 once and sampled, so no target ever sees its own
    value and the result is identical to re-running the filter from scratch per row.

    alpha -> 1 degenerates to persistence, which is a useful sanity anchor: if the
    selected alpha is ~1 the smoothing is buying nothing.
    """
    if not 0.0 < alpha <= 1.0:
        raise ValueError(f"alpha must be in (0, 1]; got {alpha}")
    level = [0.0] * len(util)
    level[0] = util[0]
    for i in range(1, len(util)):
        level[i] = alpha * util[i] + (1.0 - alpha) * level[i - 1]
    return [level[b - horizon] for b in target_bins]


def ewma_select_alpha(util, fit_bins, select_bins, candidates, horizon=1):
    """Choose alpha on `select_bins` only. The test range is never passed in.

    `fit_bins` is unused by the recursion itself (the filter is causal and needs no
    fitting window) but is recorded so the manifest shows which period the selection
    was allowed to see.

    A deliberately small, justified grid rather than a search: with 36 validation
    points, a fine grid would select noise. The values below span "almost all weight
    on the last observation" to "heavy smoothing" in steps a reader can reason about.
    """
    from metrics import mae
    results = []
    for a in candidates:
        yhat = ewma_forecast(util, select_bins, a, horizon)
        y = [util[b] for b in select_bins]
        results.append({"alpha": a, "mae": mae(y, yhat)})
    best = min(results, key=lambda r: (r["mae"] if r["mae"] is not None else 1e9))
    return best["alpha"], results


DEFAULT_ALPHAS = [0.1, 0.2, 0.3, 0.5, 0.7, 0.9, 1.0]


def window_mean(util, target_bins, window, horizon=1):
    """yhat(b) = mean(u(b-h-window+1) .. u(b-h)). A flat-level reference."""
    out = []
    for b in target_bins:
        hi = b - horizon
        lo = max(0, hi - window + 1)
        out.append(statistics.fmean(util[lo:hi + 1]))
    return out
