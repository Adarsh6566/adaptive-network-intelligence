"""Stage 4 Part B follow-up: are fitted models still fragile when re-tuned per condition?

    python3 code/stage4b/pb_retune.py

Writes experiments/prediction_degraded_retuned/. Reads the canonical run and
experiments/prediction_degraded/ read-only. Does not change the canonical Part B protocol;
it reuses its masks, splits, models, scoring and reference unchanged and differs in one
thing only: WHERE THE HYPERPARAMETERS COME FROM.

PROTOCOL (fixed before the first run, 2026-10-27)

Canonical Part B ("fixed"): EWMA alpha, window width, AR order and both ridge lambdas are
selected once per series on the COMPLETE rate-0 validation window and reused at every
rate. A practitioner facing missing telemetry would not have that complete window.

This follow-up ("retuned"): for every condition (series, rate, replicate, strategy) the
same hyperparameters are selected again, over the same grids, using only what that
condition observed:
  - candidates are FIT on the training window as in Part B: degraded inputs via the
    strategy map and observed labels only (pb_ladder.training_rows);
  - candidates are SCORED on the validation window [1080, 1440) s with degraded inputs via
    the same strategy map, against validation targets that were OBSERVED under the same
    mask (target_mask). A removed validation bin is neither an input nor a score;
  - EWMA and window-mean read observed bins only, as in Part B, and are scored on the
    same observed validation targets;
  - a candidate is valid only if it produces predictions on at least MIN_VAL_SCORED
    observed validation bins; among valid candidates the lowest validation MAE wins, ties
    to the earlier grid entry (as in Part B);
  - if no candidate is valid, the model is UNSELECTABLE for that condition and makes no
    test predictions. There is no fallback to the complete-data choice: that choice was
    made with information the condition does not have.
The test window [1440, 1800) s is never read during selection. After selection the model
is fit on the training window only (Part B does not refit on train+val, nor does this),
then scored exactly as in Part B: against complete ground truth on the full 360-bin test
window, paired against the same complete-input reference.

Both configurations are evaluated here on the same masks, so the comparison is paired per
condition: the fixed-configuration numbers are recomputed and asserted equal to the
committed Part B results before anything is written.

DECISION RULE for the Part B claim "under forward-fill the fitted models are the most
fragile", read on lofc at 80 % on c1, c3 and c4, retuned configuration:
  SUPPORTS   on every link the model with the largest delta-MAE is a fitted model
             (ar_ols, ridge_short, ridge_full), and on at least two links at least one
             ridge model has a higher MAE than persistence;
  WEAKENS    on at least two links the largest delta-MAE belongs to a non-fitted model,
             or on no link does any ridge model have a higher MAE than persistence;
  otherwise  UNRESOLVED.
Reported alongside, not part of the rule: paired retuned-minus-fixed MAE per model with a
95 % bootstrap interval over replicates, and how often each model was unselectable.
"""

import argparse
import csv
import hashlib
import json
import sys
import time
from multiprocessing import Pool
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "prediction"))
sys.path.insert(0, str(HERE.parent / "observability"))

import degrade                                                      # noqa: E402
import metrics                                                      # noqa: E402

import pb_core as core                                              # noqa: E402
import pb_ladder as ladder                                          # noqa: E402
import pb_run                                                       # noqa: E402

OUT_DEFAULT = "experiments/prediction_degraded_retuned"
CANONICAL_RESULTS = "experiments/prediction_degraded/results_raw.csv"
MIN_VAL_SCORED = 20
FITTED = ("ar_ols", "ridge_short", "ridge_full")
TUNED = ("ewma", "window_mean") + FITTED


# =====================================================================================
# Selection under a mask
# =====================================================================================

def _val_mae(util, val_obs, pred):
    pairs = [(util[b], pred[b]) for b in val_obs if b in pred]
    if len(pairs) < MIN_VAL_SCORED:
        return None, len(pairs)
    return metrics.mae([a for a, _ in pairs], [p for _, p in pairs]), len(pairs)


def _pick(trace):
    """Lowest valid validation MAE; ties to the earlier grid entry. None if none valid."""
    best, best_m = None, float("inf")
    for cand, (m, _n) in trace.items():
        if m is not None and m < best_m:
            best, best_m = cand, m
    return best, (best_m if best is not None else None)


def select_hyper_masked(surface, key, mask, strategy):
    """Part B's select_hyper, using only what `mask` observed. See the module docstring.

    Reads: training-window inputs and observed training labels; validation-window inputs
    and observed validation targets. Never reads the test window or a removed bin's value.
    """
    util = surface.series[key].util
    src = core.resolver(strategy, mask)
    val_obs = [b for b in surface.val_bins if not mask[b]]
    train_bins, _ = surface.guarded_train_bins()
    h = surface.h

    ewma_trace = {}
    for a in ladder.EWMA_ALPHAS:
        st = core.observed_prefix_ewma(util, mask, a)
        p = {b: st[b - h] for b in val_obs if b - h >= 0 and st[b - h] is not None}
        ewma_trace[a] = _val_mae(util, val_obs, p)

    win_trace = {}
    for w_s in ladder.WINDOW_S:
        w = core.to_bins(w_s)
        at = core.observed_window_mean(util, mask, w, h)
        p = {}
        for b in val_obs:
            v = at(b)
            if v is not None:
                p[b] = v
        win_trace[w] = _val_mae(util, val_obs, p)

    def fitted_trace(spec, lams):
        tr = ladder.training_rows(util, src, mask, spec, train_bins)
        va = core.build_rows(util, src, spec, surface.val_bins, target_mask=mask)
        out = {}
        for lam in lams:
            fit = ladder._fit_linear(tr["rows"], tr["targets"], lam)
            yh = ladder._predict_linear(fit, va["rows"]) if va["rows"] else None
            out[lam] = ((None, 0) if yh is None
                        else _val_mae(util, val_obs, dict(zip(va["tbins"], yh))))
        return out

    ar_trace = {p: fitted_trace(ladder._ar_spec(p), [0.0])[0.0] for p in ladder.AR_ORDERS}
    ridge_trace = {label: fitted_trace(spec, ladder.RIDGE_LAMBDAS)
                   for label, spec in (("ridge_short", core.short_spec()),
                                       ("ridge_full", core.full_spec()))}

    alpha, _ = _pick(ewma_trace)
    win, _ = _pick(win_trace)
    order, _ = _pick(ar_trace)
    lambdas = {label: _pick(t)[0] for label, t in ridge_trace.items()}
    return {
        "ewma_alpha": alpha, "window_bins": win, "ar_order": order, "lambdas": lambdas,
        "n_val_observed": len(val_obs),
        "val_scored": {"ewma": ewma_trace.get(alpha, (None, 0))[1] if alpha else 0,
                       "window_mean": win_trace.get(win, (None, 0))[1] if win else 0,
                       "ar_ols": ar_trace.get(order, (None, 0))[1] if order else 0,
                       **{lab: (ridge_trace[lab].get(lam, (None, 0))[1] if lam else 0)
                          for lab, lam in lambdas.items()}},
    }


def unselectable(sel):
    out = []
    if sel["ewma_alpha"] is None:
        out.append("ewma")
    if sel["window_bins"] is None:
        out.append("window_mean")
    if sel["ar_order"] is None:
        out.append("ar_ols")
    out += [lab for lab, lam in sel["lambdas"].items() if lam is None]
    return out


# =====================================================================================
# Scoring: Part B's score_condition, on predictions computed once
# =====================================================================================

def score(util, test, preds, ref):
    """Identical definitions to pb_ladder.score_condition; asserted equal in main()."""
    out = {}
    for m in ladder.MODEL_ORDER:
        p = preds.get(m, {})
        bins = [b for b in test if b in p]
        if not bins:
            out[m] = {"n_pred": 0, "coverage": 0.0, "mae": None, "mae_ref": None,
                      "delta_mae": None, "n_paired": 0}
            continue
        mae_r = metrics.mae([util[b] for b in bins], [p[b] for b in bins])
        r = ref.get(m, {})
        pair = [b for b in bins if b in r]
        mae_ref = (metrics.mae([util[b] for b in pair], [r[b] for b in pair])
                   if pair else None)
        out[m] = {"n_pred": len(bins), "coverage": len(bins) / len(test), "mae": mae_r,
                  "mae_ref": mae_ref, "n_paired": len(pair),
                  "delta_mae": (mae_r - mae_ref) if mae_ref is not None else None}
    return out


def tuned_preds(surface, key, mask, strategy, base_hyper, sel):
    """Predictions under the retuned configuration; unselectable models predict nothing."""
    hyper = {"ewma_alpha": sel["ewma_alpha"] or base_hyper["ewma_alpha"],
             "window_bins": sel["window_bins"] or base_hyper["window_bins"],
             "ar_order": sel["ar_order"] or base_hyper["ar_order"],
             "lambdas": {lab: (lam if lam is not None else base_hyper["lambdas"][lab])
                         for lab, lam in sel["lambdas"].items()}}
    preds = ladder.predict_all(surface, key, mask, strategy, hyper,
                               ladder.model_specs(hyper["ar_order"]))
    for m in unselectable(sel):          # placeholders above never reach a result
        preds[m] = {}
    return preds


# =====================================================================================
# One worker job: one (series, rate, replicate), both strategies
# =====================================================================================

_STATE = {}


def _init(root, delta):
    surface = core.load_surface(root, delta_s=delta)
    _STATE["surface"] = surface
    _STATE["hyper"], _STATE["ref"] = {}, {}
    for key in core.PRIMARY:
        _STATE["hyper"][key] = ladder.select_hyper(surface, key)
        _STATE["ref"][key] = ladder.reference_predictions(surface, key, _STATE["hyper"][key])


def run_condition(job):
    key, rate, rep = job
    surface = _STATE["surface"]
    util = surface.series[key].util
    test = surface.test_bins
    base, ref = _STATE["hyper"][key], _STATE["ref"][key]
    mask, mmeta = degrade.mask_for_series(key, surface.n_bins_available, rate, rep)
    strategies = ["strict"] if rate == 0 else list(core.STRATEGIES)
    rows = []
    for strat in strategies:
        fixed_p = ladder.predict_all(surface, key, mask, strat, base,
                                     ladder.model_specs(base["ar_order"]))
        sel = select_hyper_masked(surface, key, mask, strat)
        tuned_p = tuned_preds(surface, key, mask, strat, base, sel)
        fx, tu = score(util, test, fixed_p, ref), score(util, test, tuned_p, ref)
        for m in ladder.MODEL_ORDER:
            common = [b for b in test if b in fixed_p.get(m, {}) and b in tuned_p.get(m, {})]
            paired = None
            if common:
                y = [util[b] for b in common]
                paired = (metrics.mae(y, [tuned_p[m][b] for b in common])
                          - metrics.mae(y, [fixed_p[m][b] for b in common]))
            hp_fixed, hp_tuned = _hp(base, m), _hp(sel, m)
            rows.append({
                "series": key, "requested_rate_pct": rate, "replicate": rep,
                "strategy": strat, "model": m, "seed": mmeta.get("seed"),
                "n_val_observed": sel["n_val_observed"],
                "val_scored_tuned": sel["val_scored"].get(m, ""),
                "hp_fixed": hp_fixed, "hp_tuned": hp_tuned,
                "unselectable": m in unselectable(sel),
                **{f"fixed_{k}": fx[m][k] for k in ("n_pred", "coverage", "mae", "delta_mae")},
                **{f"tuned_{k}": tu[m][k] for k in ("n_pred", "coverage", "mae", "delta_mae")},
                "n_common": len(common), "tuned_minus_fixed_mae_common": paired,
            })
    return rows


def _hp(h, m):
    if m == "ewma":
        return h["ewma_alpha"]
    if m == "window_mean":
        return h["window_bins"]
    if m == "ar_ols":
        return h["ar_order"]
    if m in ("ridge_short", "ridge_full"):
        return h["lambdas"][m]
    return ""


# =====================================================================================
# Driver
# =====================================================================================

def _f(x):
    return None if x in ("", None) else float(x)


def check_against_canonical(root, raw):
    """The fixed configuration recomputed here must reproduce the committed Part B rows."""
    canon = {}
    with open(root / CANONICAL_RESULTS, newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            canon[(r["series"], int(r["requested_rate_pct"]), int(r["replicate"]),
                   r["strategy"], r["model"])] = r
    bad = []
    for r in raw:
        c = canon.get((r["series"], r["requested_rate_pct"], r["replicate"], r["strategy"],
                       r["model"]))
        if c is None:
            bad.append(("missing", r["series"], r["requested_rate_pct"], r["model"]))
            continue
        for k in ("n_pred", "mae", "delta_mae"):
            a, b = _f(c[k]), r[f"fixed_{k}"]
            if (a is None) != (b is None) or (a is not None and abs(a - float(b)) > 1e-12):
                bad.append((r["series"], r["requested_rate_pct"], r["replicate"],
                            r["strategy"], r["model"], k, a, b))
    return bad, len(canon)


def aggregate(raw, rates):
    agg = []
    for key in core.PRIMARY:
        for strat in core.STRATEGIES:
            for m in ladder.MODEL_ORDER:
                for rate in rates:
                    use = "strict" if rate == 0 else strat
                    rows = [r for r in raw if r["series"] == key and r["model"] == m
                            and r["requested_rate_pct"] == rate and r["strategy"] == use]
                    if not rows:
                        continue
                    a = {"series": key, "strategy": strat, "model": m,
                         "requested_rate_pct": rate, "n_replicates": len(rows),
                         "n_unselectable": sum(1 for r in rows if r["unselectable"])}
                    for cfg in ("fixed", "tuned"):
                        for k in ("mae", "delta_mae", "coverage"):
                            a[f"{cfg}_{k}"] = pb_run.boot_ci([r[f"{cfg}_{k}"] for r in rows])
                    a["tuned_minus_fixed"] = pb_run.boot_ci(
                        [r["tuned_minus_fixed_mae_common"] for r in rows])
                    agg.append(a)
    return agg


def verdict(agg):
    """Apply the pre-declared decision rule (module docstring) to lofc at 80 %."""
    def get(key, m):
        return next(a for a in agg if a["series"] == key and a["strategy"] == "lofc"
                    and a["model"] == m and a["requested_rate_pct"] == 80)
    per_link = {}
    for key in core.PRIMARY:
        d = {m: get(key, m)["tuned_delta_mae"]["mean"] for m in ladder.MODEL_ORDER}
        mae = {m: get(key, m)["tuned_mae"]["mean"] for m in ladder.MODEL_ORDER}
        valid = {m: v for m, v in d.items() if v is not None}
        worst = max(valid, key=valid.get)
        ridge_below = [m for m in ("ridge_short", "ridge_full")
                       if mae[m] is not None and mae["persistence"] is not None
                       and mae[m] > mae["persistence"]]
        per_link[key] = {"most_fragile": worst, "most_fragile_delta": valid[worst],
                         "most_fragile_is_fitted": worst in FITTED,
                         "ridge_worse_than_persistence": ridge_below}
    fitted_everywhere = all(v["most_fragile_is_fitted"] for v in per_link.values())
    n_ridge_links = sum(1 for v in per_link.values() if v["ridge_worse_than_persistence"])
    n_nonfitted = sum(1 for v in per_link.values() if not v["most_fragile_is_fitted"])
    if fitted_everywhere and n_ridge_links >= 2:
        v = "SUPPORTS"
    elif n_nonfitted >= 2 or n_ridge_links == 0:
        v = "WEAKENS"
    else:
        v = "UNRESOLVED"
    return {"verdict": v, "per_link": per_link,
            "rule": "see code/stage4b/pb_retune.py module docstring"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=".")
    ap.add_argument("--out", default=OUT_DEFAULT)
    ap.add_argument("--workers", type=int, default=6)
    args = ap.parse_args()
    root = Path(args.root).resolve()
    out = root / args.out
    if out.exists() and any(out.iterdir()):
        sys.exit(f"{out} exists and is not empty; refusing to overwrite evidence")
    (out / "logs").mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    rates = list(core.RATES_PCT)
    jobs = [(key, rate, rep) for rate in rates
            for rep in range(1 if rate == 0 else core.N_REPLICATES) for key in core.PRIMARY]
    log = [f"Stage 4B follow-up: per-condition re-tuning; {len(jobs)} jobs, "
           f"min validation bins {MIN_VAL_SCORED}"]
    print(log[0], flush=True)
    with Pool(args.workers, initializer=_init, initargs=(root, core.DELTA_S)) as pool:
        raw = [row for rows in pool.imap(run_condition, jobs, chunksize=1) for row in rows]
    log.append(f"conditions done in {time.time() - t0:.1f}s, {len(raw)} rows")

    bad, n_canon = check_against_canonical(root, raw)
    log.append(f"fixed configuration vs committed Part B results: {len(raw)} rows "
               f"checked against {n_canon}; mismatches {len(bad)}")
    if bad:
        (out / "logs" / "run.txt").write_text("\n".join(log + [str(b) for b in bad[:50]]))
        sys.exit("fixed-configuration recomputation does not match committed Part B "
                 "results; nothing else written")

    agg = aggregate(raw, rates)
    ver = verdict(agg)
    log.append(f"verdict: {ver['verdict']}")

    cols = list(raw[0].keys())
    with open(out / "results_raw.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        w.writerows(raw)
    with open(out / "results_aggregated.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        stats = ["mean", "lo", "hi"]
        head = ["series", "strategy", "model", "requested_rate_pct", "n_replicates",
                "n_unselectable"]
        for cfg in ("fixed", "tuned"):
            for k in ("mae", "delta_mae", "coverage"):
                head += [f"{cfg}_{k}_{s}" for s in stats]
        head += [f"tuned_minus_fixed_{s}" for s in stats]
        w.writerow(head)
        for a in agg:
            row = [a[k] for k in head[:6]]
            for cfg in ("fixed", "tuned"):
                for k in ("mae", "delta_mae", "coverage"):
                    row += [a[f"{cfg}_{k}"][s] for s in stats]
            row += [a["tuned_minus_fixed"][s] for s in stats]
            w.writerow(row)
    (out / "verdict.json").write_text(json.dumps(ver, indent=2) + "\n", encoding="utf-8")
    cfg = {"stage": "4B follow-up", "question": "does fitted-model fragility under "
           "missingness persist when hyperparameters are selected per condition, using only "
           "that condition's observed data?",
           "protocol": __doc__,
           "canonical_run": core.CANONICAL_RUN,
           "fixed_configuration_source": "pb_ladder.select_hyper (complete rate-0 "
                                         "validation), as in experiments/prediction_degraded",
           "canonical_results_checked": CANONICAL_RESULTS,
           "rates_pct": rates, "replicates": core.N_REPLICATES, "series": core.PRIMARY,
           "strategies": list(core.STRATEGIES), "models": ladder.MODEL_ORDER,
           "tuned_models": list(TUNED), "min_val_scored": MIN_VAL_SCORED,
           "grids": {"ewma_alpha": ladder.EWMA_ALPHAS, "window_s": ladder.WINDOW_S,
                     "ar_order": ladder.AR_ORDERS, "ridge_lambda": ladder.RIDGE_LAMBDAS},
           "bootstrap": {"resamples": pb_run.BOOT_RESAMPLES, "seed": pb_run.BOOT_SEED},
           "git_commit": pb_run.git_commit(root),
           "wall_clock_s": round(time.time() - t0, 1)}
    (out / "config.json").write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
    log.append(f"wrote {out} in {time.time() - t0:.1f}s")
    (out / "logs" / "run.txt").write_text("\n".join(log) + "\n", encoding="utf-8")
    files = sorted(p for p in out.rglob("*") if p.is_file())
    (out / "manifest.json").write_text(json.dumps(
        {"generated_by": "code/stage4b/pb_retune.py",
         "files": [{"path": str(p.relative_to(out)), "bytes": p.stat().st_size,
                    "sha256": hashlib.sha256(p.read_bytes()).hexdigest()}
                   for p in files]}, indent=2) + "\n", encoding="utf-8")
    print("\n".join(log[1:]), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
