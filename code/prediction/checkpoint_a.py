"""Checkpoint A: establish that the c4 pipeline is correct before training anything.

Reports dataset shape, split boundaries, leakage-test outcome, and the two untrained
baselines (persistence, seasonal naive) on c4. Writes the experiment scaffolding that
later stages extend.

Deliberately stops short of EWMA, the classical model and Ridge: the brief's
Checkpoint A exists so a broken pipeline is caught before compute is spent on models
that would inherit the fault.

Run:  python3 code/prediction/checkpoint_a.py
"""

import argparse
import json
import platform
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import baselines                                                   # noqa: E402
import dataset as ds                                               # noqa: E402
import features as ft                                              # noqa: E402
import metrics as mt                                               # noqa: E402
import splits as sp                                                # noqa: E402
import test_prediction as tp                                       # noqa: E402

REPO = Path("/home/bits/ani")
CANON = REPO / "experiments/runs/s3pilot_workload_v1_20261005T092544Z"
OUT = REPO / "experiments/prediction"
FOCUS = "c4 R3->R4"
GUARD = 3
HORIZON = 1


def git(*a):
    return subprocess.run(
        ["git", "-c", f"safe.directory={REPO}", "-C", str(REPO), *a],
        capture_output=True, text=True).stdout.strip()


def code_hashes():
    import hashlib
    d = Path(__file__).resolve().parent
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest()[:16]
            for p in sorted(d.glob("*.py"))}


def section(t):
    return "\n" + "=" * 86 + f"\n{t}\n" + "=" * 86


def fmt(v, nd=6):
    if v is None:
        return "    n/a"
    return f"{v:.{nd}f}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", default=str(CANON))
    a = ap.parse_args()
    run_dir = Path(a.run)
    log = []

    def say(s=""):
        print(s)
        log.append(s)

    # ------------------------------------------------------------------ tests first
    res, series, meta, split, masks = tp.run_tests(run_dir)
    say(res.render("SECTION 22 - PIPELINE TESTS (run before any result is reported)"))
    if not res.passed:
        say("\nTESTS FAILED -- not reporting baselines on an unverified pipeline.")
        return 1

    n = meta["n_bins"]
    delta = meta["delta_s"]
    period = meta["diurnal_period_s"]
    sl = ft.seasonal_lag_bins(period, delta)
    ev = meta["event"]

    # --------------------------------------------------------------- dataset shape
    say(section("1. DATASET"))
    say(f"  source run        : {run_dir.name}")
    say(f"  target column     : {meta['target_column']}")
    say(f"  bin width         : {delta} s")
    say(f"  complete bins     : {n}  ({n * delta} s of measured time)")
    say(f"  incomplete dropped: {meta['dropped_incomplete_rows']} rows "
        f"(the final short bin of each series)")
    say(f"  directed series   : {meta['n_series']}")
    say(f"  clock skew        : {meta['clock_skew_s']} s")
    say(f"  master seed       : {meta['master_seed']}")
    say("")
    summ = ds.summarise(series)
    say(f"  {'series':14} {'class':8} {'role':11} {'mean':>9} {'sd':>9} {'min':>9} "
        f"{'max':>9} {'E|du|':>9}")
    for k, v in summ.items():
        say(f"  {k:14} {v['class']:8} {v['role'][:11]:11} {v['mean']:9.5f} "
            f"{v['sd']:9.5f} {v['min']:9.5f} {v['max']:9.5f} "
            f"{v['mean_abs_diff']:9.5f}")
    classes = {}
    for k, v in summ.items():
        classes.setdefault(v["class"], []).append(k)
    say("")
    for c, ks in sorted(classes.items()):
        say(f"  {c:8} ({len(ks)}): {', '.join(ks)}")
    say("")
    n_loaded = len(classes.get("loaded", []))
    n_rev = len(classes.get("reverse", []))
    n_idle = len(classes.get("idle", []))
    say(f"  {n_loaded} of {meta['n_series']} series carry forwarded workload; "
        f"{n_rev} carry acknowledgements")
    say(f"  and probe replies only; {n_idle} are effectively idle.")
    idle_detail = {k: series[k].degeneracy() for k in classes.get("idle", [])}
    for k, d in sorted(idle_detail.items()):
        say(f"    {k:14} zero in {d['zero_bins']}/{meta['n_bins']} bins, "
            f"max {d['max']:.3g}, {d['distinct_values']} distinct values")
    say("  No traffic is routed over c5/c6 under primary_r2 and the link-identification")
    say("  sweep runs before the window opens, so what remains is a few stray frames.")
    say("  Any predictor is near-perfect on them, so they are reported but excluded")
    say("  from headline aggregates -- a 12-series mean would be set by the 8 series")
    say("  that are nearly or entirely trivial, not by the 4 that carry load.")
    say("  c1 and c2 are the two hops of ONE path, so they are structurally identical")
    say("  rather than independent evidence (measured r = 1.0000).")

    # ------------------------------------------------------------ split boundaries
    say(section("2. CHRONOLOGICAL SPLIT"))
    sd_ = split.as_dict()
    say(f"  train [{sd_['train'][0]:3d}, {sd_['train'][1]:3d})  "
        f"{sd_['train_bins']:3d} bins  "
        f"{sd_['train'][0]*delta:5d}-{sd_['train'][1]*delta:5d} s  "
        f"frac {sd_['fractions'][0]}")
    say(f"  val   [{sd_['val'][0]:3d}, {sd_['val'][1]:3d})  "
        f"{sd_['val_bins']:3d} bins  "
        f"{sd_['val'][0]*delta:5d}-{sd_['val'][1]*delta:5d} s  "
        f"frac {sd_['fractions'][1]}")
    say(f"  test  [{sd_['test'][0]:3d}, {sd_['test'][1]:3d})  "
        f"{sd_['test_bins']:3d} bins  "
        f"{sd_['test'][0]*delta:5d}-{sd_['test'][1]*delta:5d} s  "
        f"frac {sd_['fractions'][2]}")
    say(f"  convention: {sd_['convention']}")
    desc = sp.describe_split_against_event(split, masks)
    say("")
    say(f"  intensity event   : scale {ev['scale']} on {ev['layers']}")
    say(f"                      scheduled +{ev['scheduled_offset_s']} s, "
        f"actual +{ev['actual_offset_s']} s "
        f"(firing error {ev['firing_error_ms']} ms)")
    say(f"  event bin         : {ev['bin_index']}  -> falls in the "
        f"{desc['event_falls_in'].upper()} period")
    say(f"  regime guard      : +/-{masks['guard_bins']} bins -> "
        f"event_affected = {masks['event_affected']}")
    say(f"  stable bins       : {len(masks['stable'])} of {n}")
    say(f"  test pre-event bins          : {desc['test_contains_pre_event_bins']}")
    say(f"  test event-affected bins     : {len(desc['event_affected_in_test'])}")
    say(f"  test is a single regime      : {desc['test_is_single_regime']}")
    say("")
    say("  DECLARED SCOPE: full-workload forecasting, not stable-regime-only.")
    say("  Stable-regime-only is arithmetically impossible here with a seasonal")
    say(f"  feature: pre-event is bins 0..{ev['bin_index']-1} ({ev['bin_index']} bins),")
    say(f"  60% of that is {int(0.6*ev['bin_index'])} bins, and a {sl}-bin seasonal lag")
    say(f"  leaves {max(0, int(0.6*ev['bin_index']) - sl)} usable training rows.")
    say("  The consolation is real though: with this split the event sits in TRAIN")
    say("  and the test range lies wholly after it, so the headline test metrics are")
    say("  measured inside one regime -- the post-event steady state.")

    # --------------------------------------------------------- feature definitions
    say(section("3. FEATURE SETS"))
    spec_short = ft.short_spec(HORIZON)
    spec_full = ft.full_spec(period, delta, HORIZON)
    for spec in (spec_short, spec_full):
        rows, tgts, tb, _ = ft.build(series[FOCUS].util, spec)
        tr = ft.restrict(rows, tgts, tb, [0] * len(rows), list(split.train))
        va = ft.restrict(rows, tgts, tb, [0] * len(rows), list(split.val))
        te = ft.restrict(rows, tgts, tb, [0] * len(rows), list(split.test))
        say(f"  [{spec.name}] {len(spec.columns)} columns, max lag {spec.max_lag} "
            f"bins, first usable target bin {spec.first_valid_target}")
        say(f"        columns: {', '.join(spec.columns)}")
        say(f"        usable rows: {len(rows)} total -> train {len(tr[0])}, "
            f"val {len(va[0])}, test {len(te[0])}")
    say("")
    say(f"  The seasonal lag is {sl} bins, from the CONFIGURED 600 s period.")
    say(f"  Measured blind periods differ per link (c1/c2/c4 590 s, c3 560 s) and are")
    say(f"  estimated from the very series being predicted; using them would make the")
    say(f"  feature definition a function of the target. Recorded, not chased.")

    # ---------------------------------------------------- baselines on the focus link
    say(section(f"4. UNTRAINED BASELINES ON {FOCUS} (horizon {HORIZON} bin = "
                f"{HORIZON*delta} s)"))
    u = series[FOCUS].util
    rows, tgts, tb, _ = ft.build(u, spec_full)      # full spec fixes the usable range
    train_u = [u[b] for b in split.train]
    results = []

    windows = [("train", list(split.train)), ("val", list(split.val)),
               ("test", list(split.test)),
               ("stable(all)", masks["stable"]),
               ("event_affected", masks["event_affected"])]

    say(f"  {'window':16} {'n':>4} {'model':16} {'MAE':>10} {'RMSE':>10} "
        f"{'bias':>10} {'nRMSE_sd':>9} {'MASE1':>8} {'skill':>8}")
    for wname, wbins in windows:
        usable = [b for b in wbins if b in set(tb)]
        if not usable:
            say(f"  {wname:16} {0:4} (no usable rows after the {spec_full.max_lag}-bin "
                f"feature warm-in)")
            continue
        y = [u[b] for b in usable]
        preds = {
            "persistence": baselines.persistence(u, usable, HORIZON),
            f"seasonal_naive{sl}": baselines.seasonal_naive(u, usable, sl, HORIZON),
            "drift": baselines.drift(u, usable, HORIZON),
            "window_mean6": baselines.window_mean(u, usable, 6, HORIZON),
        }
        ref = mt.mae(y, preds["persistence"])
        for mname, yhat in preds.items():
            m = mt.evaluate(y, yhat, train_u, sl)
            m["skill_vs_persistence"] = mt.skill(ref, m["mae"])
            say(f"  {wname:16} {len(usable):4} {mname:16} {fmt(m['mae'])} "
                f"{fmt(m['rmse'])} {fmt(m['bias'])} {fmt(m['nrmse_sd'], 4):>9} "
                f"{fmt(m.get('mase_1'), 4):>8} "
                f"{fmt(m['skill_vs_persistence'], 4):>8}")
            results.append({"series": FOCUS, "window": wname, "model": mname,
                            "n": len(usable), **m})
        say("")

    # paired comparison on the test window
    te_bins = [b for b in split.test if b in set(tb)]
    y = [u[b] for b in te_bins]
    pp = baselines.persistence(u, te_bins, HORIZON)
    sn = baselines.seasonal_naive(u, te_bins, sl, HORIZON)
    pair = mt.paired_errors(y, pp, sn)
    say("  PAIRED on the test window (persistence = A, seasonal naive = B):")
    for k, v in pair.items():
        say(f"    {k:28} {v}")

    # ------------------------------------------------------------------- artifacts
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "logs").mkdir(exist_ok=True)
    (OUT / "predictions").mkdir(exist_ok=True)
    (OUT / "plots").mkdir(exist_ok=True)

    manifest = {
        "stage": "3B",
        "checkpoint": "A",
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "objective": ("one-step-ahead forecasting of directed core-link utilization "
                      "under complete observability and a stable network regime"),
        "dataset": {k: meta[k] for k in
                    ("run_id", "run_dir", "delta_s", "n_bins", "n_series",
                     "target_column", "window_duration_s", "clock_skew_s",
                     "warmup_s_excluded", "master_seed", "diurnal_period_s",
                     "diurnal_period_bins", "dropped_incomplete_rows")},
        "sub_seeds": meta["sub_seeds"],
        "event": ev,
        "horizon_bins": HORIZON,
        "horizon_s": HORIZON * delta,
        "scope": "full_workload",
        "scope_reason": (f"stable-regime-only training is impossible with a {sl}-bin "
                         f"seasonal lag: pre-event is {ev['bin_index']} bins, 60% is "
                         f"{int(0.6*ev['bin_index'])}, leaving "
                         f"{max(0, int(0.6*ev['bin_index'])-sl)} usable rows"),
        "series_classes": {k: v["class"] for k, v in summ.items()},
        "focus_series": FOCUS,
        "focus_reason": "designated bottleneck (10 Mbps) and highest variability",
        "environment": {
            "python": sys.version.split()[0],
            "platform": platform.platform(),
            "dependencies_available": ["PyYAML 6.0.3"],
            "dependencies_absent": ["numpy", "pandas", "scipy", "scikit-learn",
                                    "statsmodels", "matplotlib", "lightgbm",
                                    "xgboost", "torch"],
            "consequence": ("every model and metric is implemented in the standard "
                            "library; Ridge and AR use a hand-written linear solve, "
                            "and plots are emitted as SVG text"),
        },
        "git": {"commit": git("rev-parse", "HEAD"),
                "commit_short": git("rev-parse", "--short", "HEAD"),
                "subject": git("log", "-1", "--format=%s"),
                "dirty_tracked": [l[3:] for l in
                                  git("status", "--porcelain").splitlines()
                                  if l.startswith(" M")],
                "note": ("the corrected Stage 3 implementation is uncommitted; code "
                         "hashes below pin what actually ran")},
        "code_sha256_16": code_hashes(),
        "seeds": {"model_seeds": None,
                  "note": ("every model at Checkpoint A is deterministic; no RNG is "
                           "used, so repeated seeds would be identical by "
                           "construction")},
        "tests": {"total": len(res.checks),
                  "passed": sum(1 for c in res.checks if c["ok"]),
                  "names": [c["name"] for c in res.checks]},
    }
    (OUT / "manifest.json").write_text(json.dumps(manifest, indent=2),
                                       encoding="utf-8")
    (OUT / "split.json").write_text(json.dumps(
        {"primary": split.as_dict(), "regime_masks": masks,
         "event_vs_split": desc,
         "rolling_origin_plan": [s.as_dict() for s in
                                 sp.rolling_origin(n, 108, 12, 12)]},
        indent=2), encoding="utf-8")
    (OUT / "feature_definition.json").write_text(json.dumps(
        {"short": spec_short.as_dict(), "full": spec_full.as_dict()}, indent=2),
        encoding="utf-8")

    import csv as _csv
    cols = ["series", "window", "model", "n", "mae", "rmse", "bias", "nrmse_sd",
            "nrmse_range", "eval_mean", "eval_sd", "mase_1", f"mase_{sl}",
            "skill_vs_persistence"]
    with (OUT / "results_checkpoint_a.csv").open("w", newline="",
                                                 encoding="utf-8") as fh:
        w = _csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for r in results:
            w.writerow(r)
    (OUT / "logs" / "checkpoint_a.txt").write_text("\n".join(log) + "\n",
                                                   encoding="utf-8")

    say(section("5. ARTIFACTS WRITTEN"))
    for f in sorted(OUT.rglob("*")):
        if f.is_file():
            say(f"  {f.relative_to(REPO)}  ({f.stat().st_size:,} B)")
    say("")
    say("  The canonical run directory was opened read-only; nothing was written "
        "there.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
