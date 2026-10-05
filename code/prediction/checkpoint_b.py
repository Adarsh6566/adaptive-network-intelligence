"""Checkpoint B: the complete baseline ladder.

Central question: for one-step-ahead 10 s utilization prediction, does adding temporal
structure or cross-link history give a REPRODUCIBLE improvement over persistence?

A negative answer is a result. Nothing here is tuned on test; every hyperparameter is
chosen on validation from a small pre-declared set, frozen, and then test is scored
once.

Run:  python3 code/prediction/checkpoint_b.py
"""

import argparse
import csv
import json
import platform
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import baselines                                                   # noqa: E402
import compare                                                     # noqa: E402
import crosslink as xl                                             # noqa: E402
import dataset as ds                                               # noqa: E402
import features as ft                                              # noqa: E402
import metrics as mt                                               # noqa: E402
import models as md                                                # noqa: E402
import plots_b                                                     # noqa: E402
import splits as sp                                                # noqa: E402
import test_prediction as tp                                       # noqa: E402

REPO = Path("/home/bits/ani")
CANON = REPO / "experiments/runs/s3pilot_workload_v1_20261005T092544Z"
OUT = REPO / "experiments/prediction"
HORIZON = 1
GUARD = 3

HEADLINE = ["c1 R1->R2", "c3 R1->R3", "c4 R3->R4"]
STRUCTURAL_DUPLICATE = ["c2 R2->R4"]
FOCUS = "c4 R3->R4"


def git(*a):
    return subprocess.run(["git", "-c", f"safe.directory={REPO}", "-C", str(REPO), *a],
                          capture_output=True, text=True).stdout.strip()


def code_hashes():
    import hashlib
    d = Path(__file__).resolve().parent
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest()[:16]
            for p in sorted(d.glob("*.py"))}


def fmt(v, nd=5):
    return "    n/a" if v is None else f"{v:.{nd}f}"


# ===========================================================================
def build_ladder(series, key, split, period, delta, log):
    """Fit and predict every model for one series. Returns {model: {...}}.

    Every model is evaluated on IDENTICAL validation and test bins. The binding
    constraint is the 60-bin seasonal lookback, and since validation starts at bin
    108 every model covers both windows completely -- so paired comparison is exact
    rather than approximate.
    """
    u = series[key].util
    sl = ft.seasonal_lag_bins(period, delta)
    train_bins = list(split.train)
    val_bins = list(split.val)
    test_bins = list(split.test)
    train_u = [u[b] for b in train_bins]

    out = {}

    def record(name, yhat_val, yhat_test, params=None, fitted_on=None):
        out[name] = {
            "val": {"bins": val_bins, "yhat": yhat_val},
            "test": {"bins": test_bins, "yhat": yhat_test},
            "params": params or {},
            "fitted_on": fitted_on,
        }

    # ---------------------------------------------------- untrained baselines
    record("persistence",
           baselines.persistence(u, val_bins, HORIZON),
           baselines.persistence(u, test_bins, HORIZON),
           {"rule": "yhat(b) = u(b-1)", "tuned": False})
    record(f"seasonal_naive_{sl}",
           baselines.seasonal_naive(u, val_bins, sl, HORIZON),
           baselines.seasonal_naive(u, test_bins, sl, HORIZON),
           {"rule": f"yhat(b) = u(b-{sl})", "seasonal_lag_bins": sl,
            "period_s": period, "tuned": False})
    record("window_mean_6",
           baselines.window_mean(u, val_bins, 6, HORIZON),
           baselines.window_mean(u, test_bins, 6, HORIZON),
           {"rule": "mean of the previous 6 bins", "tuned": False})

    # ------------------------------------------------- EWMA, alpha on validation
    alpha, alpha_table = baselines.ewma_select_alpha(
        u, train_bins, val_bins, baselines.DEFAULT_ALPHAS, HORIZON)
    record("ewma",
           baselines.ewma_forecast(u, val_bins, alpha, HORIZON),
           baselines.ewma_forecast(u, test_bins, alpha, HORIZON),
           {"alpha_selected": alpha, "candidates": list(baselines.DEFAULT_ALPHAS),
            "selection_window": "validation", "search_table": alpha_table},
           "validation (selection only; the filter itself needs no fitting)")

    # --------------------------------------------- AR(p) by OLS, p on validation
    p_sel, p_table = md.select_ar_order(u, train_bins, val_bins, md.AR_ORDERS)
    ar = md.ARModel(p_sel).fit(u, train_bins)
    record("ar_ols",
           ar.predict(u, val_bins), ar.predict(u, test_bins),
           {"p_selected": p_sel, "candidates": list(md.AR_ORDERS),
            "selection_window": "validation", "search_table": p_table,
            **ar.as_dict()},
           f"train bins [{split.train_start},{split.train_end})")

    # ----------------------------------------- Ridge on the two local feature sets
    for spec in (ft.short_spec(HORIZON), ft.full_spec(period, delta, HORIZON)):
        rows, tgts, tb, _ = ft.build(u, spec)
        tr = ft.restrict(rows, tgts, tb, [0] * len(rows), train_bins)
        va = ft.restrict(rows, tgts, tb, [0] * len(rows), val_bins)
        te = ft.restrict(rows, tgts, tb, [0] * len(rows), test_bins)
        lam, lam_table = md.select_ridge_lambda(
            tr[0], tr[1], va[0], va[1], spec.name, spec.columns, md.RIDGE_LAMBDAS)
        m = md.RidgeModel(lam, spec.name, spec.columns).fit(tr[0], tr[1])
        record(f"ridge_{spec.name}",
               m.predict(va[0]), m.predict(te[0]),
               {"lambda_selected": lam, "candidates": list(md.RIDGE_LAMBDAS),
                "selection_window": "validation", "search_table": lam_table,
                "n_features": len(spec.columns), "n_train_rows": len(tr[0]),
                "sample_to_feature_ratio": round(len(tr[0]) / len(spec.columns), 2),
                **m.as_dict()},
               f"train bins [{split.train_start},{split.train_end})")

    # -------------------------------------------- Ridge with cross-link features
    if key in xl.NEIGHBOURS:
        spec = xl.spec_for(key, ft.short_spec(HORIZON))
        rows, tgts, tb, _ = xl.build_cross(series, spec)
        tr = ft.restrict(rows, tgts, tb, [0] * len(rows), train_bins)
        va = ft.restrict(rows, tgts, tb, [0] * len(rows), val_bins)
        te = ft.restrict(rows, tgts, tb, [0] * len(rows), test_bins)
        lam, lam_table = md.select_ridge_lambda(
            tr[0], tr[1], va[0], va[1], spec.name, spec.columns, md.RIDGE_LAMBDAS)
        m = md.RidgeModel(lam, spec.name, spec.columns).fit(tr[0], tr[1])
        record("ridge_cross_short",
               m.predict(va[0]), m.predict(te[0]),
               {"lambda_selected": lam, "candidates": list(md.RIDGE_LAMBDAS),
                "selection_window": "validation", "search_table": lam_table,
                "neighbours": spec.neighbour_keys,
                "neighbour_lags": list(spec.neighbour_lags),
                "n_features": len(spec.columns), "n_train_rows": len(tr[0]),
                "sample_to_feature_ratio": round(len(tr[0]) / len(spec.columns), 2),
                **m.as_dict()},
               f"train bins [{split.train_start},{split.train_end})")

    return out, train_u, sl


# ===========================================================================
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", default=str(CANON))
    a = ap.parse_args()
    run_dir = Path(a.run)
    log = []

    def say(s=""):
        print(s)
        log.append(s)

    def sect(t):
        say("\n" + "=" * 94)
        say(t)
        say("=" * 94)

    # ------------------------------------------------------------- tests first
    res, series, meta, split, masks = tp.run_tests(run_dir)
    say(res.render("CHECKPOINT A TESTS (re-run; the ladder is not reported if these "
                   "fail)"))
    if not res.passed:
        return 1

    n = meta["n_bins"]
    delta = meta["delta_s"]
    period = meta["diurnal_period_s"]
    sl = ft.seasonal_lag_bins(period, delta)
    ev = meta["event"]
    summ = ds.summarise(series)

    # ---------------------------------------------------- the ladder, every series
    ladders, train_us = {}, {}
    for key in sorted(series):
        ladders[key], train_us[key], _ = build_ladder(
            series, key, split, period, delta, log)

    sect("1. EVALUATION POPULATIONS")
    groups = {
        "headline_loaded": HEADLINE,
        "structural_duplicate": STRUCTURAL_DUPLICATE,
        "reverse": [k for k, v in summ.items() if v["class"] == "reverse"],
        "idle": [k for k, v in summ.items() if v["class"] == "idle"],
    }
    for g, ks in groups.items():
        say(f"  {g:22} ({len(ks)}): {', '.join(ks)}")
    say("")
    say("  Headline = the three loaded links carrying DISTINCT demand compositions.")
    say("  c2 is reported separately: it is the second hop of the same primary path")
    say("  as c1 (measured r = 1.0000), so it is the same evidence measured again,")
    say("  not an independent link. Reverse and idle directions are secondary")
    say("  diagnostics and are kept out of every headline aggregate.")

    # ------------------------------------------------------- selected hyperparams
    sect("2. SELECTED HYPERPARAMETERS (validation only; test untouched)")
    say(f"  {'series':14} {'EWMA alpha':>11} {'AR p':>6} "
        f"{'ridge_short lam':>16} {'ridge_full lam':>15} {'cross lam':>10}")
    for key in HEADLINE + STRUCTURAL_DUPLICATE:
        L = ladders[key]
        say(f"  {key:14} {L['ewma']['params']['alpha_selected']:>11} "
            f"{L['ar_ols']['params']['p_selected']:>6} "
            f"{L['ridge_short']['params']['lambda_selected']:>16} "
            f"{L['ridge_full']['params']['lambda_selected']:>15} "
            f"{(L['ridge_cross_short']['params']['lambda_selected'] if 'ridge_cross_short' in L else '-'):>10}")
    say("")
    rs = ladders[FOCUS]["ridge_short"]["params"]
    rf = ladders[FOCUS]["ridge_full"]["params"]
    say(f"  Sample-to-feature ratio on {FOCUS}:")
    say(f"    ridge_short  {rs['n_train_rows']} rows / {rs['n_features']} features "
        f"= {rs['sample_to_feature_ratio']}")
    say(f"    ridge_full   {rf['n_train_rows']} rows / {rf['n_features']} features "
        f"= {rf['sample_to_feature_ratio']}   <-- low; see limitations")
    if "ridge_cross_short" in ladders[FOCUS]:
        rc = ladders[FOCUS]["ridge_cross_short"]["params"]
        say(f"    ridge_cross  {rc['n_train_rows']} rows / {rc['n_features']} features "
            f"= {rc['sample_to_feature_ratio']}")

    # ----------------------------------------------------------------- results
    rows_out = []
    # Canonical labels, identical across series. The hyperparameter each series
    # selected (AR order, ridge lambda, EWMA alpha) is a result and lives in
    # `model_variant` and in model_definition.json, not in the model's name.
    model_order = ["persistence", f"seasonal_naive_{sl}", "window_mean_6", "ewma",
                   "ar_ols", "ridge_short", "ridge_full", "ridge_cross_short"]

    def models_for(key):
        return [m for m in model_order if m in ladders[key]]

    def variant_of(key, mname):
        pr = ladders[key][mname]["params"]
        if "p_selected" in pr:
            return f"AR({pr['p_selected']})"
        if "lambda_selected" in pr:
            return f"lambda={pr['lambda_selected']}"
        if "alpha_selected" in pr:
            return f"alpha={pr['alpha_selected']}"
        return "-"

    for key in sorted(series):
        u = series[key].util
        L = ladders[key]
        for window in ("val", "test"):
            bins = L["persistence"][window]["bins"]
            y = [u[b] for b in bins]
            ref = mt.mae(y, L["persistence"][window]["yhat"])
            for mname in models_for(key):
                yhat = L[mname][window]["yhat"]
                m = mt.evaluate(y, yhat, train_us[key], sl)
                m["skill_vs_persistence"] = mt.skill(ref, m["mae"])
                cmp_ = (compare.paired(y, L["persistence"][window]["yhat"], yhat)
                        if mname != "persistence" else None)
                rows_out.append({
                    "series": key, "link_id": key.split()[0],
                    "direction": key.split()[1],
                    "population": next((g for g, ks in groups.items() if key in ks),
                                       "other"),
                    "window": window, "model": mname,
                    "model_variant": variant_of(key, mname), **m,
                    "mae_difference_vs_persistence":
                        cmp_["mae_difference"] if cmp_ else 0.0,
                    "model_wins": cmp_["model_wins"] if cmp_ else None,
                    "persistence_wins": cmp_["reference_wins"] if cmp_ else None,
                    "win_fraction": cmp_["win_fraction"] if cmp_ else None,
                    "mean_paired_improvement":
                        cmp_["mean_paired_improvement"] if cmp_ else 0.0,
                    "bootstrap_ci95_lo":
                        cmp_["bootstrap"]["ci95"][0] if cmp_ else None,
                    "bootstrap_ci95_hi":
                        cmp_["bootstrap"]["ci95"][1] if cmp_ else None,
                    "verdict": (compare.summarise_beats(cmp_) if cmp_
                                else "reference"),
                })

    by = {(r["series"], r["window"], r["model"]): r for r in rows_out}

    # ------------------------------------------------------- headline test table
    sect("3. HEADLINE TEST RESULTS -- three loaded links, bins [144,180), "
         "identical timestamps")
    for key in HEADLINE:
        say(f"\n  {key}   (test mean util "
            f"{by[(key,'test','persistence')]['eval_mean']:.4f}, sd "
            f"{by[(key,'test','persistence')]['eval_sd']:.4f})")
        say(f"    {'model':20} {'selected':>14} {'MAE':>9} {'RMSE':>9} "
            f"{'nRMSE_sd':>9} {'MASE1':>7} {'skill':>8} {'wins':>7} "
            f"{'CI95 of MAE gain':>24} verdict")
        for mname in models_for(key):
            r = by[(key, "test", mname)]
            ci = ("" if r["bootstrap_ci95_lo"] is None else
                  f"[{r['bootstrap_ci95_lo']:+.5f}, {r['bootstrap_ci95_hi']:+.5f}]")
            wins = ("" if r["model_wins"] is None else
                    f"{r['model_wins']}/{r['model_wins']+r['persistence_wins']}")
            say(f"    {mname:20} {r['model_variant']:>14} {fmt(r['mae'])} "
                f"{fmt(r['rmse'])} {fmt(r['nrmse_sd'],4):>9} "
                f"{fmt(r.get('mase_1'),3):>7} "
                f"{fmt(r['skill_vs_persistence'],4):>8} {wins:>7} {ci:>24} "
                f"{r['verdict']}")

    # ------------------------------------------------------------ macro average
    sect("4. LOADED-LINK MACRO AVERAGE (unweighted mean over c1, c3, c4)")
    say(f"  {'model':20} {'macro MAE':>10} {'macro RMSE':>11} {'macro skill':>12} "
        f"{'links improved':>15} {'consistent?':>12}")
    macro = {}
    for mname in models_for(FOCUS):
        maes = [by[(k, "test", mname)]["mae"] for k in HEADLINE]
        rmses = [by[(k, "test", mname)]["rmse"] for k in HEADLINE]
        skills = [by[(k, "test", mname)]["skill_vs_persistence"] for k in HEADLINE]
        improved = sum(1 for k in HEADLINE
                       if by[(k, "test", mname)]["mae_difference_vs_persistence"] > 0)
        import statistics as st
        macro[mname] = {"macro_mae": st.fmean(maes), "macro_rmse": st.fmean(rmses),
                        "macro_skill": st.fmean(skills), "links_improved": improved,
                        "per_link_mae": dict(zip(HEADLINE, maes))}
        say(f"  {mname:20} {st.fmean(maes):10.5f} {st.fmean(rmses):11.5f} "
            f"{st.fmean(skills):+12.4f} {improved:>12}/3 "
            f"{'yes' if improved == 3 else 'no':>12}")

    # ---------------------------------------------------------------- c2 apart
    sect("5. STRUCTURAL DUPLICATE -- c2 reported separately")
    key = STRUCTURAL_DUPLICATE[0]
    say(f"  {'model':20} {'MAE':>9} {'skill':>9}    (c1 MAE for reference)")
    for mname in models_for(key):
        r = by[(key, "test", mname)]
        r1 = by[("c1 R1->R2", "test", mname)]
        say(f"  {mname:20} {fmt(r['mae'])} {fmt(r['skill_vs_persistence'],4):>9}"
            f"    {fmt(r1['mae'])}")
    say("")
    say("  c2's numbers track c1's to ~4 decimal places. That is the routing, not a")
    say("  finding: c1 and c2 are consecutive hops of one path, so a model that works")
    say("  on one works identically on the other. Counting both would double-weight")
    say("  a single piece of evidence in any average.")

    # ------------------------------------------------- low-information diagnostics
    sect("6. LOW-INFORMATION DIRECTIONS (secondary diagnostics, excluded from "
         "headline)")
    say(f"  {'series':14} {'class':8} {'test mean':>10} {'test sd':>9} "
        f"{'persist MAE':>12} {'best model':>20} {'best MAE':>10}")
    for key in groups["reverse"] + groups["idle"]:
        pr = by[(key, "test", "persistence")]
        cands = [(by[(key, "test", m)]["mae"], m) for m in models_for(key)]
        bmae, bm = min(cands)
        say(f"  {key:14} {summ[key]['class']:8} {pr['eval_mean']:10.6f} "
            f"{(pr['eval_sd'] or 0):9.6f} {pr['mae']:12.6f} {bm:>20} "
            f"{bmae:10.6f}")
    say("")
    say("  The reverse directions are acknowledgement traffic at ~0.005 utilization;")
    say("  their absolute errors are two orders of magnitude below the loaded links,")
    say("  so including them in a mean MAE would halve the headline number without")
    say("  anything being predicted better. The idle directions are zero in 177 of")
    say("  180 bins and every model is near-exact on them by default.")

    # ------------------------------------------------------------ event analysis
    sect("7. EVENT TRANSITION -- out-of-sample fold around bins 87-93")
    say(f"  The event fires in bin {ev['bin_index']} (+{ev['actual_offset_s']} s), "
        f"which is inside TRAIN for the primary split, so the headline test metrics")
    say("  above say nothing about it. To look at it without contaminating those")
    say("  metrics, a SEPARATE rolling-origin fold is fitted: train [0,84), evaluate")
    say("  [84,96). The event bins are then genuinely out-of-sample for that fold.")
    ev_split = sp.Split(n, 84, 96, label="event_fold")
    ev_bins = list(ev_split.val)
    say("")
    say(f"  {'model':20} {'MAE 84-86':>11} {'MAE 87-93':>11} {'MAE 94-95':>11} "
        f"{'ratio event/pre':>16}")
    event_rows = []
    for key in HEADLINE:
        u = series[key].util
        L2, train_u2, _ = build_ladder(series, key, ev_split, period, delta, log)
        say(f"\n  {key}")
        for mname in models_for(key):
            if mname not in L2:
                continue
            yhat = dict(zip(L2[mname]["val"]["bins"], L2[mname]["val"]["yhat"]))
            seg = {}
            for lab, rng_ in (("pre", range(84, 87)), ("event", range(87, 94)),
                              ("post", range(94, 96))):
                bs = [b for b in rng_ if b in yhat]
                seg[lab] = mt.mae([u[b] for b in bs], [yhat[b] for b in bs]) if bs \
                    else None
            ratio = (seg["event"] / seg["pre"]
                     if seg["pre"] not in (None, 0) and seg["event"] is not None
                     else None)
            say(f"    {mname:20} {fmt(seg['pre'])} {fmt(seg['event'])} "
                f"{fmt(seg['post'])} {fmt(ratio,3):>16}")
            event_rows.append({"series": key, "model": mname,
                               "mae_pre_84_86": seg["pre"],
                               "mae_event_87_93": seg["event"],
                               "mae_post_94_95": seg["post"],
                               "ratio_event_over_pre": ratio})
    say("")
    say("  Caveat recorded rather than glossed: the ridge_full fit in this fold has")
    say(f"  only {max(0, 84 - 60)} training rows for 14 features, so its numbers here are")
    say("  reported but should not be read as a characterisation of that model.")

    # ------------------------------------------------------------------- plots
    sect("8. PLOTS")
    plotdir = OUT / "plots"
    plotdir.mkdir(parents=True, exist_ok=True)
    made = plots_b.make_all(series, ladders, by, split, masks, meta, HEADLINE,
                            FOCUS, sl, models_for, macro, ev_split, plotdir,
                            build_ladder, period, delta)
    for p, q in made:
        say(f"  {p}  --  {q}")

    # --------------------------------------------------------------- artifacts
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "predictions").mkdir(exist_ok=True)
    (OUT / "logs").mkdir(exist_ok=True)

    cols = ["series", "link_id", "direction", "population", "window", "model",
            "model_variant", "n",
            "mae", "rmse", "bias", "nrmse_sd", "nrmse_range", "eval_mean", "eval_sd",
            "mase_1", f"mase_{sl}", "skill_vs_persistence",
            "mae_difference_vs_persistence", "model_wins", "persistence_wins",
            "win_fraction", "mean_paired_improvement", "bootstrap_ci95_lo",
            "bootstrap_ci95_hi", "verdict"]
    with (OUT / "results_checkpoint_b.csv").open("w", newline="",
                                                 encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for r in rows_out:
            w.writerow(r)

    with (OUT / "per_link_results.csv").open("w", newline="",
                                             encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["population", "series", "model",
                                           "model_variant", "mae", "rmse",
                                           "nrmse_sd", "skill_vs_persistence",
                                           "verdict"], extrasaction="ignore")
        w.writeheader()
        for r in rows_out:
            if r["window"] == "test":
                w.writerow(r)

    with (OUT / "event_analysis.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["series", "model", "mae_pre_84_86",
                                           "mae_event_87_93", "mae_post_94_95",
                                           "ratio_event_over_pre"])
        w.writeheader()
        for r in event_rows:
            w.writerow(r)

    for key in HEADLINE + STRUCTURAL_DUPLICATE:
        u = series[key].util
        L = ladders[key]
        fn = key.replace(" ", "_").replace("->", "to")
        with (OUT / "predictions" / f"{fn}_test.csv").open(
                "w", newline="", encoding="utf-8") as fh:
            mnames = models_for(key)
            w = csv.writer(fh)
            w.writerow(["bin_index", "bin_start_epoch", "t_rel_s", "actual"] + mnames)
            for i, b in enumerate(L["persistence"]["test"]["bins"]):
                w.writerow([b, series[key].bin_start_epoch[b], b * delta, u[b]]
                           + [L[m]["test"]["yhat"][i] for m in mnames])

    model_def = {
        "horizon_bins": HORIZON, "horizon_s": HORIZON * delta,
        "selection_policy": ("every hyperparameter chosen by MAE on the validation "
                             "range [108,144) from a small pre-declared candidate "
                             "set; test [144,180) scored once after freezing"),
        "candidate_sets": {"ewma_alpha": list(baselines.DEFAULT_ALPHAS),
                           "ar_p": list(md.AR_ORDERS),
                           "ridge_lambda": list(md.RIDGE_LAMBDAS)},
        "classical_model_choice": {
            "selected": "AR(p) by OLS",
            "rejected": ["ARIMA", "SARIMA", "VAR"],
            "reason": ("the series has no trend over the window and its diurnal "
                       "component is a bounded oscillation rather than a unit root, "
                       "so differencing has nothing to remove; MA terms need "
                       "iterative MLE and there is no optimiser available without "
                       "scipy. AR by OLS is closed-form and fully inspectable. VAR "
                       "was not used because the cross-link question is answered "
                       "more directly, and with far fewer parameters, by the "
                       "pre-declared ridge_cross_short variant."),
        },
        "per_series": {k: {m: v["params"] for m, v in L.items()}
                       for k, L in ladders.items()},
    }
    (OUT / "model_definition.json").write_text(
        json.dumps(model_def, indent=2, default=str), encoding="utf-8")

    (OUT / "feature_definition.json").write_text(json.dumps({
        "short": ft.short_spec(HORIZON).as_dict(),
        "full": ft.full_spec(period, delta, HORIZON).as_dict(),
        "cross_short": xl.spec_for(FOCUS, ft.short_spec(HORIZON)).as_dict(),
        "cross_neighbour_map": xl.NEIGHBOURS,
    }, indent=2), encoding="utf-8")

    config = {
        "stage": "3B", "checkpoint": "B",
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "objective": ("determine whether temporal structure or cross-link history "
                      "gives a reproducible improvement over persistence for "
                      "one-step-ahead 10 s link-utilization forecasting"),
        "canonical_run_id": meta["run_id"],
        "canonical_run_dir": meta["run_dir"],
        "target_column": meta["target_column"],
        "horizon_bins": HORIZON,
        "split": split.as_dict(),
        "regime_masks": {k: v for k, v in masks.items() if k != "stable"},
        "n_stable_bins": len(masks["stable"]),
        "event": ev,
        "evaluation_populations": groups,
        "population_policy": ("headline aggregates cover the three loaded links with "
                              "distinct demand compositions; c2 is a structural "
                              "duplicate of c1 and is reported apart; reverse and "
                              "idle directions are secondary diagnostics"),
        "environment": {
            "python": sys.version.split()[0],
            "platform": platform.platform(),
            "available": {"PyYAML": "6.0.3"},
            "absent": ["numpy", "pandas", "scipy", "scikit-learn", "statsmodels",
                       "matplotlib", "lightgbm", "xgboost", "torch"],
            "constraint": ("stdlib only, by decision and by necessity: WSL has no "
                           "outbound TCP on this host. Ridge uses a hand-written "
                           "Cholesky solve on the ridge normal equations, AR(p) uses "
                           "Gaussian elimination with partial pivoting, and plots "
                           "are hand-written SVG. No attempt is made to reimplement "
                           "sklearn or statsmodels beyond these models."),
        },
        "determinism": {
            "models": "all deterministic; no RNG in fitting or prediction",
            "stochastic_component": "moving-block bootstrap in compare.py only",
            "bootstrap": {"seed": compare.SEED, "block_len": compare.BLOCK_LEN,
                          "n_resamples": compare.N_RESAMPLES},
            "seeds_note": ("repeated seeds are unnecessary for the models because "
                           "they are deterministic; the bootstrap seed is fixed and "
                           "recorded so its interval is reproducible"),
        },
        "statistical_policy": ("no sign or t test is reported: one-step errors on a "
                               "series with lag-1 autocorrelation of 0.73-0.78 are "
                               "not independent, so a nominal p-value would overstate "
                               "the evidence. Effect size, win counts and a "
                               "moving-block bootstrap interval are reported instead."),
        "git": {"commit": git("rev-parse", "HEAD"),
                "commit_short": git("rev-parse", "--short", "HEAD"),
                "subject": git("log", "-1", "--format=%s"),
                "note": "Stage 3 corrections are uncommitted; code hashes pin what ran"},
        "code_sha256_16": code_hashes(),
        "tests": {"total": len(res.checks),
                  "passed": sum(1 for c in res.checks if c["ok"])},
        "macro_results_test": macro,
    }
    (OUT / "config.json").write_text(json.dumps(config, indent=2, default=str),
                                     encoding="utf-8")
    (OUT / "logs" / "checkpoint_b.txt").write_text("\n".join(log) + "\n",
                                                   encoding="utf-8")

    sect("9. ARTIFACTS")
    for f in sorted(OUT.rglob("*")):
        if f.is_file():
            say(f"  {f.relative_to(REPO)}  ({f.stat().st_size:,} B)")
    say("")
    say("  Checkpoint A artifacts preserved: manifest.json, "
        "results_checkpoint_a.csv, logs/checkpoint_a.txt")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
