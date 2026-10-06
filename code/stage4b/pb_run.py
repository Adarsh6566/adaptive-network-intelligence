"""Stage 4 Part B driver: run the ladder across rates, replicates and strategies.

Writes experiments/prediction_degraded/. Reads the canonical run read-only and never
touches any Stage 2 or Stage 3 artifact.

The unit of replication is the MASK, so the confidence intervals here are ordinary
percentile bootstraps over the 20 independent replicate values. Stage 3 needed a
moving-block bootstrap because its resampling unit was a per-bin error with lag-1
autocorrelation around 0.75; replicate-level MAEs are independent draws by construction,
so blocking them would be wrong rather than conservative.
"""

import argparse
import csv
import hashlib
import json
import random
import statistics
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "prediction"))
sys.path.insert(0, str(HERE.parent / "observability"))

import degrade                                                      # noqa: E402
import obs_seeds                                                    # noqa: E402

import pb_core as core                                              # noqa: E402
import pb_ladder as ladder                                          # noqa: E402

OUT_DEFAULT = "experiments/prediction_degraded"
BOOT_RESAMPLES = 2000
BOOT_SEED = 48260106          # the Part A degradation master, so provenance is one number


def git_commit(root):
    try:
        return subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"],
                              capture_output=True, text=True,
                              check=True).stdout.strip()
    except Exception:
        return None


def boot_ci(values, level=0.95, n=BOOT_RESAMPLES, seed=BOOT_SEED):
    """Percentile bootstrap over independent replicate values."""
    vals = [v for v in values if v is not None]
    if len(vals) < 2:
        return {"mean": (vals[0] if vals else None), "lo": None, "hi": None,
                "n": len(vals), "sd": None}
    rng = random.Random(seed)
    means = []
    k = len(vals)
    for _ in range(n):
        means.append(statistics.fmean(rng.choices(vals, k=k)))
    means.sort()
    a = (1 - level) / 2
    return {"mean": statistics.fmean(vals),
            "sd": statistics.stdev(vals),
            "lo": means[int(a * n)],
            "hi": means[min(n - 1, int((1 - a) * n))],
            "n": k}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=".")
    ap.add_argument("--out", default=OUT_DEFAULT)
    ap.add_argument("--delta", type=int, default=core.DELTA_S)
    ap.add_argument("--replicates", type=int, default=core.N_REPLICATES)
    ap.add_argument("--rates", default=",".join(str(r) for r in core.RATES_PCT))
    ap.add_argument("--series", default=",".join(core.PRIMARY))
    args = ap.parse_args()

    root = Path(args.root).resolve()
    out = root / args.out
    (out / "logs").mkdir(parents=True, exist_ok=True)

    rates = [int(r) for r in args.rates.split(",") if r.strip()]
    keys = [k.strip() for k in args.series.split(",") if k.strip()]
    t0 = time.time()
    log = []

    def say(msg):
        print(msg, flush=True)
        log.append(msg)

    say(f"Stage 4 Part B -- prediction under incomplete observability")
    say(f"delta={args.delta}s  horizon={core.HORIZON_S}s  rates={rates}  "
        f"replicates={args.replicates}")

    surface = core.load_surface(root, delta_s=args.delta)
    split = surface.split_dict()
    say(f"surface: {surface.n_bins_available} bins available, "
        f"train {split['n_train_bins_after_guard']} (after guard), "
        f"val {split['n_val_bins']}, test {split['n_test_bins']}")
    say(f"event bin {surface.event_bin}, guard +/-{surface.guard} bins")

    n_bins = surface.n_bins_available

    # --- hyperparameters and the complete-input reference, once per series ------------
    hypers, refs = {}, {}
    for key in keys:
        hypers[key] = ladder.select_hyper(surface, key)
        refs[key] = ladder.reference_predictions(surface, key, hypers[key])
        h = hypers[key]
        say(f"  {key}: alpha={h['ewma_alpha']} window={h['window_bins']}bins "
            f"ar_order={h['ar_order']} lambdas={h['lambdas']}")

    # --- the experiment ---------------------------------------------------------------
    raw = []
    for rate in rates:
        n_rep = 1 if rate == 0 else args.replicates
        # At rate 0 nothing is missing, so the two strategies are the same map.
        strategies = ["strict"] if rate == 0 else list(core.STRATEGIES)
        for rep in range(n_rep):
            for key in keys:
                mask, mmeta = degrade.mask_for_series(key, n_bins, rate, rep)
                realized = sum(1 for m in mask if m) / n_bins
                for strat in strategies:
                    res = ladder.score_condition(surface, key, mask, strat,
                                                 hypers[key], refs[key])
                    for model, r in res.items():
                        raw.append({
                            "series": key, "requested_rate_pct": rate,
                            "replicate": rep, "strategy": strat, "model": model,
                            "realized_missing_frac": round(realized, 6),
                            "seed": mmeta.get("seed"),
                            **{k: r[k] for k in ("n_pred", "coverage", "mae", "rmse",
                                                 "bias", "mae_ref", "delta_mae",
                                                 "n_paired", "skill_vs_ref")},
                        })
        say(f"rate {rate:>2}%: {n_rep} replicate(s) x {len(keys)} series x "
            f"{len(strategies)} strategy(ies) done  [{time.time()-t0:.1f}s]")

    # --- aggregate over replicates ----------------------------------------------------
    agg = []
    for key in keys:
        for strat in core.STRATEGIES:
            for model in ladder.MODEL_ORDER:
                for rate in rates:
                    use = "strict" if rate == 0 else strat
                    rows = [r for r in raw
                            if r["series"] == key and r["model"] == model
                            and r["requested_rate_pct"] == rate
                            and r["strategy"] == use]
                    if not rows:
                        continue
                    agg.append({
                        "series": key, "strategy": strat, "model": model,
                        "requested_rate_pct": rate, "n_replicates": len(rows),
                        "mae": boot_ci([r["mae"] for r in rows]),
                        "delta_mae": boot_ci([r["delta_mae"] for r in rows]),
                        "coverage": boot_ci([r["coverage"] for r in rows]),
                        "n_pred": boot_ci([float(r["n_pred"]) for r in rows]),
                        "strategy_invariant": model in ladder.STRATEGY_INVARIANT,
                    })

    # --- write ------------------------------------------------------------------------
    cfg = {
        "stage": "4B", "checkpoint": "B",
        "question": "how does 10-second-ahead prediction reliability change as telemetry "
                    "becomes incomplete, with the network held fixed?",
        "canonical_run": core.CANONICAL_RUN,
        "delta_s": args.delta, "horizon_s": core.HORIZON_S,
        "horizon_bins": surface.h,
        "rates_pct": rates, "replicates": args.replicates,
        "series": keys, "strategies": list(core.STRATEGIES),
        "models": ladder.MODEL_ORDER,
        "strategy_invariant_models": list(ladder.STRATEGY_INVARIANT),
        "split": split,
        "scoring": {
            "ground_truth": "canonical complete telemetry",
            "test_window_bins": split["n_test_bins"],
            "degradation_metric": "delta_mae = mae(condition) - mae(complete inputs) "
                                  "over the SAME covered bins, same model",
            "coverage": "fraction of the 360 test bins where a prediction was producible",
            "bootstrap": {"kind": "percentile over independent replicates",
                          "resamples": BOOT_RESAMPLES, "seed": BOOT_SEED,
                          "why_not_moving_block": "the resampling unit is a replicate, "
                                                  "which is independent by construction"},
        },
        "hyperparameter_policy": "selected once on rate-0 validation, held fixed across "
                                 "rates; models refit on degraded training data; the "
                                 "test window is never used for selection",
        "degradation_engine": {
            "mechanism": "mcar",
            "master_seed": obs_seeds.MASTER_DEGRADATION_SEED,
            "domain": obs_seeds.DOMAIN,
            "note": "masks are regenerated for this surface from the same name-keyed "
                    "seeds; the seed does not depend on bin count, so the Part A masks "
                    "and these are the same stream truncated differently",
        },
        "not_implemented": ["MAR", "MNAR", "drift detection", "adaptation",
                           "neural models", "GNNs", "new network experiments"],
        "git_commit": git_commit(root),
        "wall_clock_s": round(time.time() - t0, 2),
    }
    (out / "config.json").write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
    (out / "hyperparameters.json").write_text(
        json.dumps(hypers, indent=2) + "\n", encoding="utf-8")
    (out / "feature_definition.json").write_text(json.dumps(
        {"short": core.short_spec(args.delta).as_dict(),
         "full": core.full_spec(args.delta).as_dict()},
        indent=2) + "\n", encoding="utf-8")

    rawcols = ["series", "requested_rate_pct", "replicate", "strategy", "model",
               "realized_missing_frac", "seed", "n_pred", "coverage", "mae", "rmse",
               "bias", "mae_ref", "delta_mae", "n_paired", "skill_vs_ref"]
    with open(out / "results_raw.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=rawcols)
        w.writeheader()
        w.writerows(raw)

    with open(out / "results_aggregated.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["series", "strategy", "model", "requested_rate_pct", "n_replicates",
                    "mae_mean", "mae_lo", "mae_hi", "delta_mae_mean", "delta_mae_lo",
                    "delta_mae_hi", "coverage_mean", "coverage_lo", "coverage_hi",
                    "n_pred_mean"])
        for a in agg:
            w.writerow([a["series"], a["strategy"], a["model"], a["requested_rate_pct"],
                        a["n_replicates"],
                        a["mae"]["mean"], a["mae"]["lo"], a["mae"]["hi"],
                        a["delta_mae"]["mean"], a["delta_mae"]["lo"],
                        a["delta_mae"]["hi"],
                        a["coverage"]["mean"], a["coverage"]["lo"], a["coverage"]["hi"],
                        a["n_pred"]["mean"]])

    (out / "degradation_curve.json").write_text(
        json.dumps(agg, indent=2) + "\n", encoding="utf-8")

    (out / "logs" / "run.txt").write_text("\n".join(log) + "\n", encoding="utf-8")

    files = sorted(p for p in out.rglob("*") if p.is_file())
    man = {"generated_by": "code/stage4b/pb_run.py",
           "n_files": len(files),
           "files": [{"path": str(p.relative_to(out)),
                      "bytes": p.stat().st_size,
                      "sha256": hashlib.sha256(p.read_bytes()).hexdigest()}
                     for p in files if p.name != "manifest.json"]}
    (out / "manifest.json").write_text(json.dumps(man, indent=2) + "\n",
                                       encoding="utf-8")

    say(f"wrote {out} ({len(files)} files) in {time.time()-t0:.1f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
