"""Rolling-origin robustness: is any model's edge over persistence reproducible?

The single 36-point test window can only say whether a model won once. The central
Checkpoint B question is whether an improvement is REPRODUCIBLE, and that needs more
than one chronological evaluation.

FOLD CONSTRUCTION, AND THE TRAP IT AVOIDS. For a fold evaluating [k, k+12):

    inner train     [0, k-24)      fit here
    inner selection [k-24, k)      choose alpha / p / lambda here
    evaluation      [k, k+12)      scored once, never seen before

Selection uses a window that lies strictly BEFORE the evaluation range, so each fold
re-selects its own hyperparameters from its own past. Re-using the primary split's
validation range instead would have let folds whose evaluation window overlaps it
select on the data they are then scored on -- a subtle leak that would have made every
tuned model look better than it is.

Folds overlap in training data (expanding window), so the five results per model are
not independent samples and no confidence interval is computed across them. What they
support is a count: in how many separate windows did this model actually beat
persistence? That is a statement about consistency, which is what "reproducible" means
here.

Run:  python3 code/prediction/robustness.py
"""

import csv
import json
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import baselines                                                   # noqa: E402
import checkpoint_b as cb                                          # noqa: E402
import dataset as ds                                               # noqa: E402
import features as ft                                              # noqa: E402
import metrics as mt                                               # noqa: E402
import splits as sp                                                # noqa: E402

REPO = Path("/home/bits/ani")
CANON = REPO / "experiments/runs/s3pilot_workload_v1_20261005T092544Z"
OUT = REPO / "experiments/prediction"

EVAL_BINS = 12            # 120 s per fold
SELECT_BINS = 24          # 240 s of selection history, immediately before the fold
ORIGINS = (120, 132, 144, 156, 168)


def main():
    series, meta = ds.load(CANON)
    n, delta, period = meta["n_bins"], meta["delta_s"], meta["diurnal_period_s"]
    sl = ft.seasonal_lag_bins(period, delta)

    print("=" * 94)
    print("ROLLING-ORIGIN ROBUSTNESS -- expanding window, per-fold re-selection")
    print("=" * 94)
    print(f"  {len(ORIGINS)} folds, evaluation window {EVAL_BINS} bins "
          f"({EVAL_BINS * delta} s), selection window {SELECT_BINS} bins")
    print(f"  {'fold':6} {'inner train':>14} {'selection':>14} {'evaluation':>14}")
    for k in ORIGINS:
        print(f"  k={k:<4} {f'[0,{k-SELECT_BINS})':>14} "
              f"{f'[{k-SELECT_BINS},{k})':>14} {f'[{k},{k+EVAL_BINS})':>14}")

    rows = []
    for key in cb.HEADLINE:
        u = series[key].util
        for k in ORIGINS:
            split = sp.Split(n, k - SELECT_BINS, k, label=f"fold{k}")
            L, train_u, _ = cb.build_ladder(series, key, split, period, delta, [])
            eval_bins = [b for b in range(k, min(k + EVAL_BINS, n))]
            y = [u[b] for b in eval_bins]
            # build_ladder's "test" is [k, n); slice to this fold's window
            idx = {b: i for i, b in enumerate(L["persistence"]["test"]["bins"])}
            take = [idx[b] for b in eval_bins]
            ref = [L["persistence"]["test"]["yhat"][i] for i in take]
            ref_mae = mt.mae(y, ref)
            for mname, v in L.items():
                yhat = [v["test"]["yhat"][i] for i in take]
                m = mt.evaluate(y, yhat, train_u, sl)
                rows.append({
                    "series": key, "fold_origin": k, "model": mname,
                    "n": len(y), "mae": m["mae"], "rmse": m["rmse"],
                    "skill_vs_persistence": mt.skill(ref_mae, m["mae"]),
                    "beat_persistence": int(m["mae"] < ref_mae) if mname != "persistence" else None,
                })

    models = [r["model"] for r in rows if r["series"] == cb.HEADLINE[0]
              and r["fold_origin"] == ORIGINS[0]]
    print()
    print("  Folds in which each model beat persistence (out of "
          f"{len(ORIGINS)} per link):")
    print(f"  {'model':20} {'c1':>8} {'c3':>8} {'c4':>8} {'total':>8} "
          f"{'mean skill':>12} {'skill range':>22}")
    summary = {}
    for mname in models:
        if mname == "persistence":
            continue
        counts, skills = [], []
        for key in cb.HEADLINE:
            rs = [r for r in rows if r["series"] == key and r["model"] == mname]
            counts.append(sum(r["beat_persistence"] for r in rs))
            skills += [r["skill_vs_persistence"] for r in rs
                       if r["skill_vs_persistence"] is not None]
        summary[mname] = {
            "folds_beaten_per_link": dict(zip(cb.HEADLINE, counts)),
            "folds_beaten_total": sum(counts),
            "folds_total": len(ORIGINS) * len(cb.HEADLINE),
            "mean_skill": statistics.fmean(skills),
            "min_skill": min(skills), "max_skill": max(skills),
        }
        print(f"  {mname:20} {counts[0]:>8} {counts[1]:>8} {counts[2]:>8} "
              f"{sum(counts):>5}/{len(ORIGINS)*3} "
              f"{statistics.fmean(skills):+12.4f} "
              f"[{min(skills):+.3f}, {max(skills):+.3f}]")

    print()
    print("  A model that genuinely improves on persistence should win most of the 15")
    print("  link-fold combinations and have a mean skill clearly above zero. Folds")
    print("  share training data, so these are consistency counts, not independent")
    print("  trials, and no interval is computed across them.")

    with (OUT / "rolling_origin_results.csv").open("w", newline="",
                                                   encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["series", "fold_origin", "model", "n",
                                           "mae", "rmse", "skill_vs_persistence",
                                           "beat_persistence"])
        w.writeheader()
        for r in rows:
            w.writerow(r)
    (OUT / "rolling_origin_summary.json").write_text(json.dumps({
        "design": {
            "origins": list(ORIGINS), "eval_bins": EVAL_BINS,
            "selection_bins": SELECT_BINS,
            "scheme": "expanding inner train, selection window immediately before "
                      "each evaluation window, evaluation never used for selection",
            "caveat": "folds share training data; counts measure consistency, not "
                      "independent replication",
        },
        "summary": summary,
    }, indent=2), encoding="utf-8")
    print(f"\n  wrote {(OUT / 'rolling_origin_results.csv').relative_to(REPO)} and "
          f"{(OUT / 'rolling_origin_summary.json').relative_to(REPO)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
