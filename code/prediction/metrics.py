"""Forecast error metrics.

MAE is primary. MAPE is deliberately absent: utilization on the reverse directions
of this topology sits at ~0.004 and on c5/c6 it is exactly 0, so a percentage error
would divide by something arbitrarily close to -- or exactly -- zero and report a
number that says more about the denominator than the forecast.

Everything returns None rather than a number when the quantity is undefined, so
"not computable here" never silently becomes "0.0".
"""

import math
import statistics


def mae(y, yhat):
    if not y:
        return None
    return statistics.fmean(abs(a - b) for a, b in zip(y, yhat))


def rmse(y, yhat):
    if not y:
        return None
    return math.sqrt(statistics.fmean((a - b) ** 2 for a, b in zip(y, yhat)))


def bias(y, yhat):
    """Mean signed error. Separates "wrong" from "wrong in one direction"."""
    if not y:
        return None
    return statistics.fmean(b - a for a, b in zip(y, yhat))


def nrmse(y, yhat, denom="sd"):
    """RMSE scaled to make links of very different load comparable.

    denom='sd'    -> by the evaluation period's own standard deviation. An nRMSE of
                     1.0 then means "no better than predicting the period's mean".
    denom='range' -> by max-min.
    denom='mean'  -> by the mean level.
    Returns None when the chosen denominator is zero, which is the honest answer for
    a constant series.
    """
    r = rmse(y, yhat)
    if r is None:
        return None
    if denom == "sd":
        d = statistics.pstdev(y) if len(y) > 1 else 0.0
    elif denom == "range":
        d = max(y) - min(y)
    elif denom == "mean":
        d = statistics.fmean(y)
    else:
        raise ValueError(denom)
    return None if d <= 0 else r / d


def mase(y, yhat, train_series, seasonal=1):
    """Mean absolute scaled error.

    Scaled by the in-sample mean absolute `seasonal`-step difference of the TRAINING
    series, which is the standard Hyndman-Koehler definition. Using the training
    series rather than the evaluation series matters: the scale factor must not be a
    function of the period being scored.

    MASE < 1 beats an in-sample naive forecast of the same step size. Returns None
    for a constant training series, where the denominator is 0.
    """
    num = mae(y, yhat)
    if num is None or len(train_series) <= seasonal:
        return None
    d = statistics.fmean(abs(train_series[i] - train_series[i - seasonal])
                         for i in range(seasonal, len(train_series)))
    return None if d <= 0 else num / d


def skill(reference_mae, model_mae):
    """Fractional reduction in MAE against a reference. 0 = tied, 1 = perfect.

    Negative means worse than the reference, which is reported as-is: a baseline
    losing to persistence is a result, not a bug to be hidden behind max(0, .).
    """
    if reference_mae in (None, 0) or model_mae is None:
        return None
    return (reference_mae - model_mae) / reference_mae


def paired_errors(y, yhat_a, yhat_b):
    """Per-point absolute errors of two models on identical targets.

    Section 17 asks for paired comparison rather than two independent averages. The
    pairing is what makes "A beat B on 31 of 36 bins" meaningful on a 36-point test
    set, where a difference in means can easily be one outlier.
    """
    ea = [abs(a - p) for a, p in zip(y, yhat_a)]
    eb = [abs(a - p) for a, p in zip(y, yhat_b)]
    diff = [x - z for x, z in zip(ea, eb)]
    wins_b = sum(1 for d in diff if d > 0)
    wins_a = sum(1 for d in diff if d < 0)
    return {
        "n": len(diff),
        "mean_abs_err_a": mae(y, yhat_a),
        "mean_abs_err_b": mae(y, yhat_b),
        "mean_paired_diff_a_minus_b": statistics.fmean(diff) if diff else None,
        "median_paired_diff": statistics.median(diff) if diff else None,
        "b_better_count": wins_b,
        "a_better_count": wins_a,
        "ties": len(diff) - wins_a - wins_b,
        "note": "positive mean_paired_diff means model B had the smaller error",
    }


def evaluate(y, yhat, train_series=None, seasonal_bins=None):
    """The standard metric bundle for one model on one evaluation window."""
    out = {
        "n": len(y),
        "mae": mae(y, yhat),
        "rmse": rmse(y, yhat),
        "bias": bias(y, yhat),
        "nrmse_sd": nrmse(y, yhat, "sd"),
        "nrmse_range": nrmse(y, yhat, "range"),
        "eval_mean": statistics.fmean(y) if y else None,
        "eval_sd": statistics.pstdev(y) if len(y) > 1 else None,
    }
    if train_series:
        out["mase_1"] = mase(y, yhat, train_series, 1)
        if seasonal_bins:
            out[f"mase_{seasonal_bins}"] = mase(y, yhat, train_series, seasonal_bins)
    return out
