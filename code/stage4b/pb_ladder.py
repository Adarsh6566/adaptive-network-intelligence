"""The Stage 3 baseline ladder, run against degraded telemetry.

HOW DEGRADATION IS MEASURED, AND THE CONFOUND THIS AVOIDS. Under missingness a model
cannot always produce a prediction, so the set of test bins it covers SHRINKS as the rate
rises. Comparing MAE at 40% against MAE at 0% over each model's own covered bins would
therefore compare two different evaluation sets, and a change could mean "predictions got
worse" or merely "the surviving bins were different ones".

Every degradation number here is instead a PAIRED comparison of one model against itself:

    B        = the test bins this model could predict at (rate, replicate, strategy)
    mae_r    = its MAE at that condition, over B
    mae_ref  = its MAE with COMPLETE inputs, over the same B
    delta    = mae_r - mae_ref

Same model, same bins, same ground truth; the only difference is what the model was
allowed to see. `coverage` = |B| / 360 is reported alongside, because losing the ability
to predict at all is a distinct failure from predicting badly.

HYPERPARAMETERS ARE CHOSEN ONCE, ON COMPLETE VALIDATION DATA, AND HELD FIXED. AR order and
ridge lambda are selected on the rate-0 validation window and then reused at every rate.
Re-tuning per rate would be the more operationally realistic choice, but it would mix two
effects -- degraded inputs and a differently-tuned model -- in one curve. The test window
is never used for selection under either option.

MODELS ARE REFIT ON DEGRADED TRAINING DATA. Only the hyperparameters are inherited. A
practitioner at 40% missingness trains on what was actually collected, so that is what is
done here -- inputs AND labels. A training row whose target bin was removed is dropped
(see training_rows). Until 2026-10-27 the labels were taken from the complete series, so
at 80% removal about 80% of training labels were values the collector never delivered;
results produced before then overstate the fitted models' robustness.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "prediction"))

import linalg                                                       # noqa: E402
import metrics                                                      # noqa: E402
import scaling                                                      # noqa: E402

import pb_core as core                                              # noqa: E402

AR_ORDERS = (3, 6, 12, 20, 30, 45, 60, 90)
RIDGE_LAMBDAS = (0.001, 0.01, 0.1, 1.0, 10.0, 100.0, 1000.0, 10000.0)
EWMA_ALPHAS = (0.02, 0.05, 0.1, 0.2, 0.3, 0.5, 0.7, 0.9, 1.0)
WINDOW_S = (10, 20, 30, 60, 120, 300)

# Models whose inputs are specific lags see a real difference between strict and lofc.
# EWMA and window-mean aggregate over whatever was observed inside a window, so
# carrying a value forward would only re-weight it by the length of the outage that
# followed -- an artifact of the mask. They are therefore strategy-invariant and are
# reported once; see pb_core.observed_prefix_ewma.
STRATEGY_INVARIANT = ("ewma", "window_mean")


# =====================================================================================
# Linear algebra helpers
# =====================================================================================

def _fit_linear(rows, y, lam):
    """Ridge (lam > 0) or OLS (lam == 0) with an intercept, standardised features."""
    if not rows or len(rows) <= len(rows[0]) + 1:
        return None
    sc = scaling.Standardiser()
    sc.fit(rows)
    X = [[1.0] + r for r in sc.transform(rows)]
    try:
        if lam and lam > 0:
            beta, info = linalg.ridge_solve(X, y, lam)
        else:
            A = linalg.gram(X)
            b = linalg.matvec_t(X, y)
            beta, info = linalg.solve_general(A, b)
    except Exception as exc:                      # singular design under heavy removal
        return {"failed": str(exc)}
    return {"beta": beta, "scaler": sc, "info": info, "n_train": len(rows)}


def _predict_linear(fit, rows):
    if not fit or "beta" not in fit:
        return None
    X = [[1.0] + r for r in fit["scaler"].transform(rows)]
    beta = fit["beta"]
    return [sum(a * c for a, c in zip(x, beta)) for x in X]


def _ar_spec(p, delta_s=core.DELTA_S):
    """AR(p) on the 1 s surface: p consecutive bins ending at the forecast origin.

    Note this is NOT Stage 3's AR(p) re-expressed. Stage 3's AR(3) at delta = 10 s read
    30 s of history; AR(3) here reads 3 s. Consecutive-lag AR is the standard definition
    on whatever surface it is applied to, and longer reach on this surface is carried by
    the seconds-based ridge specs instead. The consequence under MCAR is severe and is a
    result rather than a problem: AR(p) under `strict` needs p CONSECUTIVE observed bins,
    and at 80% removal that has probability 0.2^p.
    """
    h = core.to_bins(core.HORIZON_S, delta_s)
    lags = [((h + k) * delta_s, f"u(b-{h + k})") for k in range(p)]
    return core.PBSpec(f"ar{p}", lags, [], delta_s=delta_s)


# =====================================================================================
# One model's predictions over a set of target bins
# =====================================================================================

def _point_lag_preds(util, src, lag, bins):
    out = {}
    for b in bins:
        i = b - lag
        if i < 0 or i >= len(src) or src[i] is None:
            continue
        out[b] = util[src[i]]
    return out


def training_rows(util, src, mask, spec, train_bins):
    """The design a fitted model is trained on: observed inputs AND observed labels.

    Everything fitting sees -- rows, labels, and the standardiser fitted on those rows
    -- comes from this, so a removed bin's value cannot reach a fitted model by any
    route. Under lofc the label is not forward-filled either: an imputed label would
    teach the model to predict the imputation.
    """
    return core.build_rows(util, src, spec, train_bins, target_mask=mask)


def predict_all(surface, key, mask, strategy, hyper, specs):
    """Every model's predictions on the test window, as {model: {bin: yhat}}."""
    s = surface.series[key]
    util, h = s.util, surface.h
    src = core.resolver(strategy, mask)
    test = surface.test_bins
    preds = {}

    # --- naive baselines -------------------------------------------------------------
    preds["persistence"] = _point_lag_preds(util, src, h, test)
    preds["seasonal_naive"] = _point_lag_preds(util, src, surface.seasonal, test)

    drift = {}
    for b in test:
        i1, i2 = b - h, b - 2 * h
        if i2 < 0 or src[i1] is None or src[i2] is None:
            continue
        v1, v2 = util[src[i1]], util[src[i2]]
        drift[b] = v1 + (v1 - v2)
    preds["drift"] = drift

    # --- strategy-invariant aggregates ------------------------------------------------
    state = core.observed_prefix_ewma(util, mask, hyper["ewma_alpha"])
    preds["ewma"] = {b: state[b - h] for b in test
                     if b - h >= 0 and state[b - h] is not None}

    at = core.observed_window_mean(util, mask, hyper["window_bins"], h)
    wm = {}
    for b in test:
        v = at(b)
        if v is not None:
            wm[b] = v
    preds["window_mean"] = wm

    # --- fitted models ----------------------------------------------------------------
    # Training rows need an OBSERVED target as well as observed inputs; test rows keep
    # canonical targets because those are only ever used for scoring.
    train_bins, _ = surface.guarded_train_bins()
    for label, spec in specs.items():
        lam = hyper["lambdas"].get(label, 0.0)
        tr = training_rows(util, src, mask, spec, train_bins)
        te = core.build_rows(util, src, spec, test)
        if not tr["rows"] or not te["rows"]:
            preds[label] = {}
            continue
        fit = _fit_linear(tr["rows"], tr["targets"], lam)
        yhat = _predict_linear(fit, te["rows"])
        preds[label] = {} if yhat is None else dict(zip(te["tbins"], yhat))
    return preds


def model_specs(ar_order, delta_s=core.DELTA_S):
    return {"ar_ols": _ar_spec(ar_order, delta_s),
            "ridge_short": core.short_spec(delta_s),
            "ridge_full": core.full_spec(delta_s)}


# =====================================================================================
# Hyperparameter selection, on complete validation data only
# =====================================================================================

def select_hyper(surface, key):
    """Choose EWMA alpha, window width, AR order and ridge lambdas on VAL at rate 0."""
    s = surface.series[key]
    util = s.util
    n = len(util)
    complete = [False] * n
    src = core.resolve_strict(complete)
    val = surface.val_bins
    train_bins, _ = surface.guarded_train_bins()
    h = surface.h

    def mae_on(pred):
        pairs = [(util[b], pred[b]) for b in val if b in pred]
        if not pairs:
            return float("inf")
        return metrics.mae([a for a, _ in pairs], [b for _, b in pairs])

    # EWMA alpha
    best_a, best = None, float("inf")
    for a in EWMA_ALPHAS:
        st = core.observed_prefix_ewma(util, complete, a)
        p = {b: st[b - h] for b in val if b - h >= 0 and st[b - h] is not None}
        m = mae_on(p)
        if m < best:
            best_a, best = a, m
    ewma_sel = {"alpha": best_a, "val_mae": best}

    # window width
    best_w, best = None, float("inf")
    for w_s in WINDOW_S:
        w = core.to_bins(w_s)
        at = core.observed_window_mean(util, complete, w, h)
        p = {}
        for b in val:
            v = at(b)
            if v is not None:
                p[b] = v
        m = mae_on(p)
        if m < best:
            best_w, best = w, m
    window_sel = {"window_bins": best_w, "window_s": best_w * surface.delta_s,
                  "val_mae": best}

    # AR order
    best_p, best = None, float("inf")
    ar_trace = {}
    for p_ord in AR_ORDERS:
        spec = _ar_spec(p_ord)
        tr = core.build_rows(util, src, spec, train_bins)
        va = core.build_rows(util, src, spec, val)
        fit = _fit_linear(tr["rows"], tr["targets"], 0.0)
        yh = _predict_linear(fit, va["rows"])
        m = (float("inf") if yh is None
             else metrics.mae(va["targets"], yh))
        ar_trace[p_ord] = m
        if m < best:
            best_p, best = p_ord, m
    ar_sel = {"order": best_p, "val_mae": best, "by_order": ar_trace}

    # ridge lambdas, per spec
    lambdas, lam_trace = {}, {}
    for label, spec in (("ridge_short", core.short_spec()),
                        ("ridge_full", core.full_spec())):
        tr = core.build_rows(util, src, spec, train_bins)
        va = core.build_rows(util, src, spec, val)
        bl, bm, trace = None, float("inf"), {}
        for lam in RIDGE_LAMBDAS:
            fit = _fit_linear(tr["rows"], tr["targets"], lam)
            yh = _predict_linear(fit, va["rows"])
            m = float("inf") if yh is None else metrics.mae(va["targets"], yh)
            trace[lam] = m
            if m < bm:
                bl, bm = lam, m
        lambdas[label] = bl
        lam_trace[label] = {"selected": bl, "val_mae": bm, "by_lambda": trace}

    return {"ewma_alpha": ewma_sel["alpha"], "window_bins": window_sel["window_bins"],
            "ar_order": ar_sel["order"], "lambdas": lambdas,
            "selection_detail": {"ewma": ewma_sel, "window": window_sel, "ar": ar_sel,
                                 "ridge": lam_trace},
            "selected_on": "validation window at rate 0 (complete inputs); "
                           "held fixed across all rates; test never used"}


MODEL_ORDER = ["persistence", "seasonal_naive", "drift", "ewma", "window_mean",
               "ar_ols", "ridge_short", "ridge_full"]


def reference_predictions(surface, key, hyper):
    """Predictions with COMPLETE inputs: the paired reference for every rate."""
    complete = [False] * len(surface.series[key].util)
    return predict_all(surface, key, complete, "strict", hyper,
                       model_specs(hyper["ar_order"]))


def score_condition(surface, key, mask, strategy, hyper, ref):
    """One (series, rate, replicate, strategy): MAE, paired delta and coverage."""
    util = surface.series[key].util
    test = surface.test_bins
    n_test = len(test)
    preds = predict_all(surface, key, mask, strategy, hyper,
                        model_specs(hyper["ar_order"]))

    out = {}
    for m in MODEL_ORDER:
        p = preds.get(m, {})
        bins = [b for b in test if b in p]
        if not bins:
            out[m] = {"n_pred": 0, "coverage": 0.0, "mae": None, "mae_ref": None,
                      "delta_mae": None, "rmse": None, "bias": None,
                      "n_paired": 0, "skill_vs_ref": None}
            continue
        y = [util[b] for b in bins]
        yh = [p[b] for b in bins]
        mae_r = metrics.mae(y, yh)

        r = ref.get(m, {})
        pair = [b for b in bins if b in r]
        mae_ref = (metrics.mae([util[b] for b in pair], [r[b] for b in pair])
                   if pair else None)
        out[m] = {
            "n_pred": len(bins),
            "coverage": len(bins) / n_test,
            "mae": mae_r,
            "rmse": metrics.rmse(y, yh),
            "bias": metrics.bias(y, yh),
            "mae_ref": mae_ref,
            "n_paired": len(pair),
            "delta_mae": (mae_r - mae_ref) if mae_ref is not None else None,
            "skill_vs_ref": (metrics.skill(mae_ref, mae_r)
                             if mae_ref not in (None, 0) else None),
        }
    return out
