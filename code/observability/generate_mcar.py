"""Generate the MCAR degradation conditions (Stage 4 Part A, Checkpoint A).

Run:  python3 code/observability/generate_mcar.py

Reads the canonical Stage 3 telemetry read-only, writes experiments/observability/.
Produces no predictions and draws no conclusions about prediction: Part A establishes
that the machinery is correct, deterministic, reproducible and non-destructive.
"""

import argparse
import csv
import hashlib
import json
import platform
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "prediction"))

import dataset as ds                                               # noqa: E402
import degrade                                                     # noqa: E402
import diagnostics as dg                                           # noqa: E402
import gapstats                                                    # noqa: E402
import obs_seeds                                                   # noqa: E402

REPO = Path("/home/bits/ani")
CANON = REPO / "experiments/runs/s3pilot_workload_v1_20261005T092544Z"
OUT = REPO / "experiments/observability"

RATES_PCT = (0, 10, 20, 30, 40, 60, 80)
N_REPLICATES = 20
PRIMARY = ["c1 R1->R2", "c3 R1->R3", "c4 R3->R4"]
DELTA = 10


def git(*a):
    return subprocess.run(["git", "-c", f"safe.directory={REPO}", "-C", str(REPO), *a],
                          capture_output=True, text=True).stdout.strip()


def code_hashes():
    d = Path(__file__).resolve().parent
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest()[:16]
            for p in sorted(d.glob("*.py"))}


def write_csv(path, columns, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=columns, extrasaction="raise")
        w.writeheader()
        for r in rows:
            w.writerow(r)
    return path


def bits(mask):
    """Compact, human-inspectable mask encoding: one character per bin."""
    return "".join("1" if m else "0" for m in mask)


def unbits(s):
    return [c == "1" for c in s]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", default=str(CANON))
    ap.add_argument("--delta", type=int, default=DELTA,
                    help="aggregation interval of the source telemetry. The engine is "
                         "delta-agnostic; 10 is the Stage 4 Part A condition set, and "
                         "1 works against the committed link_telemetry_1s.csv.")
    ap.add_argument("--replicates", type=int, default=N_REPLICATES)
    ap.add_argument("--out", default=str(OUT))
    a = ap.parse_args()
    run_dir, out = Path(a.run), Path(a.out)
    log = []

    def say(s=""):
        print(s)
        log.append(s)

    def sect(t):
        say("\n" + "=" * 90)
        say(t)
        say("=" * 90)

    # ------------------------------------------------- source, fingerprinted BEFORE
    fp_before = degrade.source_fingerprint(run_dir, a.delta)
    series, meta = ds.load(run_dir, delta_s=a.delta)
    n_bins = meta["n_bins"]
    classes = {k: s.classify() for k, s in series.items()}

    sect("1. CANONICAL SOURCE (opened read-only)")
    say(f"  run id        : {meta['run_id']}")
    say(f"  source        : derived/link_telemetry_{a.delta}s.csv")
    say(f"  sha256        : {fp_before['source_sha256']}")
    say(f"  bytes         : {fp_before['source_bytes']:,}")
    say(f"  series        : {fp_before['n_series']}")
    say(f"  bins/series   : {n_bins}")
    say(f"  workload seed : {meta['master_seed']}")
    ind = obs_seeds.independence_from_workload(meta["master_seed"])
    say(f"  degradation seed : {ind['degradation_master_seed']}  "
        f"(distinct from the workload seed: {ind['distinct']})")
    say("")
    say(f"  {'series':14} {'class':8} {'mean util':>10}   degradable?")
    for k in sorted(series):
        s = series[k]
        import statistics as st
        deg = classes[k] != "idle"
        why = "" if deg else "  <- idle: nothing to remove"
        say(f"  {k:14} {classes[k]:8} {st.fmean(s.util):10.6f}   "
            f"{str(deg):5}{why}")
    say("")
    say("  Removing observations from an idle series is vacuous: c5/c6 are zero in 177")
    say("  of 180 bins, so a mask changes a value in at most 3 of them. Masks are still")
    say("  generated for all 12 series -- the engine must support the whole topology --")
    say("  but the diagnostics report them separately and Part B should not average")
    say("  them in. c1 and c2 are the two hops of one path, so of the 12 series there")
    say("  are only 3 DISTINCT loaded ones: c1(=c2), c3, c4.")

    # ----------------------------------------------------------- condition generation
    sect("2. GENERATING CONDITIONS")
    say(f"  mechanism   : MCAR (independent Bernoulli per bin)")
    say(f"  rates       : {', '.join(f'{r}%' for r in RATES_PCT)}")
    say(f"  replicates  : {a.replicates} per rate "
        f"(independent mask seeds; the mask is the stochastic part, so replication "
        f"is how Part B gets error bars)")
    say(f"  series      : all {len(series)}; primary validation set {PRIMARY}")
    say(f"  imputation  : none. A removed observation stays absent.")

    all_rows = []        # requested vs actual, per series per replicate
    gap_rows = []
    condition_summary = {}

    for rate in RATES_PCT:
        cdir = out / "mcar" / f"{rate:03d}"
        (cdir / "masks").mkdir(parents=True, exist_ok=True)
        per_rep_desc = {k: [] for k in series}
        masks_rep0 = {}

        for rep in range(a.replicates):
            masks, provs = {}, {}
            for k in sorted(series):
                m, prov = degrade.mask_for_series(k, n_bins, rate, rep)
                masks[k] = m
                provs[k] = prov
                d = gapstats.describe(m, a.delta)
                per_rep_desc[k].append(d)
                all_rows.append({
                    "mechanism": "mcar", "requested_rate_pct": rate,
                    "replicate": rep, "series": k, "link_id": k.split()[0],
                    "direction": k.split()[1], "class": classes[k],
                    "n_bins": n_bins, "n_missing": prov["n_missing"],
                    "actual_rate_pct": prov["actual_rate_pct"],
                    "seed": prov["seed"],
                })
                if rep == 0:
                    gap_rows.append({
                        "mechanism": "mcar", "requested_rate_pct": rate,
                        "replicate": rep, "series": k, "class": classes[k],
                        **{kk: d[kk] for kk in
                           ("n_missing", "missing_fraction", "n_missing_runs",
                            "longest_missing_run_bins", "mean_missing_run_bins",
                            "max_gap_duration_s", "longest_observed_run_bins",
                            "expected_mean_missing_run_bins_mcar")},
                        "staleness_mean": d["staleness_bins"]["mean"],
                        "staleness_max": d["staleness_bins"]["max"],
                    })

            (cdir / "masks" / f"seed{rep:02d}.json").write_text(json.dumps({
                "mechanism": "mcar", "requested_rate_pct": rate, "replicate": rep,
                "n_bins": n_bins, "delta_s": a.delta,
                "encoding": "one character per bin, '1' = removed, index 0 = bin 0",
                "source_sha256": fp_before["source_sha256"],
                "degradation_master_seed": obs_seeds.MASTER_DEGRADATION_SEED,
                "per_series": {k: {"mask": bits(masks[k]), **provs[k]}
                               for k in sorted(masks)},
            }, indent=2), encoding="utf-8")

            if rep == 0:
                masks_rep0 = masks

        # model-facing telemetry for replicate 0
        rows = degrade.render_model_input(series, masks_rep0)
        write_csv(cdir / f"telemetry_observed_{a.delta}s.csv",
                  degrade.MODEL_INPUT_COLUMNS, rows)

        agg = {k: gapstats.aggregate(per_rep_desc[k]) for k in series}
        actual_primary = [r["actual_rate_pct"] for r in all_rows
                          if r["requested_rate_pct"] == rate
                          and r["series"] in PRIMARY]
        import statistics as st
        condition_summary[rate] = {
            "requested_rate_pct": rate,
            "replicates": a.replicates,
            "actual_rate_pct_primary": {
                "mean": round(st.fmean(actual_primary), 4),
                "min": min(actual_primary), "max": max(actual_primary),
            },
            "per_series_aggregate": agg,
        }
        (cdir / "condition.json").write_text(json.dumps({
            "mechanism": "mcar", "requested_rate_pct": rate,
            "replicates": a.replicates, "delta_s": a.delta, "n_bins": n_bins,
            "source_run_id": meta["run_id"],
            "source_sha256": fp_before["source_sha256"],
            "degradation_master_seed": obs_seeds.MASTER_DEGRADATION_SEED,
            "model_facing_file": f"telemetry_observed_{a.delta}s.csv",
            "model_facing_note": ("renders replicate 0. Any replicate is regenerable "
                                  "from its mask file plus the canonical source; the "
                                  "mask is the primitive artifact, the CSV is a "
                                  "convenience rendering."),
            "ground_truth_note": ("the canonical value of a removed bin appears "
                                  "NOWHERE in this directory. Ground truth stays in "
                                  "the canonical artifact, referenced by sha256."),
            "summary": condition_summary[rate],
        }, indent=2), encoding="utf-8")
        say(f"  rate {rate:3d}%  -> {cdir.relative_to(REPO)}  "
            f"({a.replicates} masks, mean actual on primary links "
            f"{condition_summary[rate]['actual_rate_pct_primary']['mean']:.2f}%)")

    # -------------------------------------------------- requested vs actual, reported
    sect("3. REQUESTED vs ACTUAL MISSING FRACTION (primary links, "
         f"{a.replicates} replicates each)")
    say(f"  {'requested':>10} {'mean actual':>12} {'min':>8} {'max':>8} "
        f"{'spread':>8}   expected sd of one draw")
    for rate in RATES_PCT:
        s = condition_summary[rate]["actual_rate_pct_primary"]
        import math
        p = rate / 100.0
        sd = 100.0 * math.sqrt(p * (1 - p) / n_bins) if 0 < p < 1 else 0.0
        say(f"  {rate:9d}% {s['mean']:11.3f}% {s['min']:7.3f}% {s['max']:7.3f}% "
            f"{s['max']-s['min']:7.3f}%   {sd:.3f}%")
    say("")
    say("  The realized rate is NOT forced to the requested rate. Each bin is an")
    say("  independent Bernoulli draw, so on 180 bins the realized fraction scatters")
    say("  with sd sqrt(p(1-p)/180) -- about 3.7 points at p=0.4. Removing exactly")
    say("  round(p*n) bins would make the table tidier and the mechanism wrong: a")
    say("  fixed count induces negative dependence between bins.")

    # ----------------------------------------------------------- gap statistics
    sect("4. TEMPORAL STRUCTURE (replicate 0, c4 R3->R4)")
    say(f"  {'rate':>5} {'n_miss':>7} {'runs':>6} {'longest':>8} {'mean run':>9} "
        f"{'exp mean':>9} {'max gap s':>10} {'stale mean':>11} {'stale max':>10}")
    for rate in RATES_PCT:
        r = next(x for x in gap_rows if x["requested_rate_pct"] == rate
                 and x["series"] == "c4 R3->R4")
        say(f"  {rate:4d}% {r['n_missing']:7d} {r['n_missing_runs']:6d} "
            f"{r['longest_missing_run_bins']:8d} {r['mean_missing_run_bins']:9.3f} "
            f"{str(r['expected_mean_missing_run_bins_mcar']):>9} "
            f"{r['max_gap_duration_s']:10d} "
            f"{str(r['staleness_mean']):>11} {str(r['staleness_max']):>10}")
    say("")
    say("  Measured mean run length tracks the MCAR expectation 1/(1-p), which is the")
    say("  point: at this stage clustering should come only from chance. 'stale' is")
    say("  bins since the most recent observed value -- the quantity a persistence")
    say("  forecast under missingness actually depends on.")

    # ------------------------------------------------- MCAR independence diagnostic
    sect("5. MCAR INDEPENDENCE DIAGNOSTIC -- P(missing | utilization quantile)")
    indep = {}
    for rate in RATES_PCT:
        if rate == 0:
            continue
        masks = {}
        for k in sorted(series):
            m, _ = degrade.mask_for_series(k, n_bins, rate, 0)
            masks[k] = m
        prof = dg.pooled_profile(series, masks, 5)
        indep[rate] = prof
        v = prof["verdict"]
        say(f"\n  rate {rate}%  overall {prof['overall_missing_rate']:.4f}")
        say(f"    {'quantile':>9} {'n':>6} {'missing':>8} {'rate':>9} "
            f"{'exp sd':>8} {'z':>7}")
        for r in prof["profile"]:
            say(f"    {r['quantile']:9d} {r['n']:6d} {r['n_missing']:8d} "
                f"{r['missing_rate']:9.4f} {r['expected_sd_of_rate']:8.4f} "
                f"{str(r['z']):>7}")
        say(f"    spread {v['observed_spread']:.4f} = "
            f"{v['spread_in_sd_units']:.2f} sd, max |z| {v['max_abs_z']}, "
            f"consistent with independence: {v['consistent_with_independence']}")
    say("")
    say("  Independence is guaranteed upstream, not by this table: mcar_mask() is")
    say("  never given the utilization values, so it cannot condition on them. This")
    say("  diagnostic exists to catch a misaligned mask/series join, which is the")
    say("  failure that would otherwise be silent.")

    # -------------------------------------------------------------- determinism
    sect("6. DETERMINISM (section 14)")
    r1 = degrade.render_model_input(
        series, {k: degrade.mask_for_series(k, n_bins, 40, 0)[0] for k in series})
    r2 = degrade.render_model_input(
        series, {k: degrade.mask_for_series(k, n_bins, 40, 0)[0] for k in series})
    tmp1 = write_csv(out / "diagnostics" / "_determinism_a.csv",
                     degrade.MODEL_INPUT_COLUMNS, r1)
    tmp2 = write_csv(out / "diagnostics" / "_determinism_b.csv",
                     degrade.MODEL_INPUT_COLUMNS, r2)
    h1 = hashlib.sha256(tmp1.read_bytes()).hexdigest()
    h2 = hashlib.sha256(tmp2.read_bytes()).hexdigest()
    say(f"  40% MCAR generated twice with identical config and seed:")
    say(f"    run A sha256 {h1}")
    say(f"    run B sha256 {h2}")
    say(f"    byte-identical: {h1 == h2}")
    m_seed0, _ = degrade.mask_for_series("c4 R3->R4", n_bins, 40, 0)
    m_seed1, _ = degrade.mask_for_series("c4 R3->R4", n_bins, 40, 1)
    diff = sum(1 for x, y in zip(m_seed0, m_seed1) if x != y)
    say(f"  changing only the replicate index (0 -> 1) on c4:")
    say(f"    bins whose state changed: {diff} of {n_bins}")
    say(f"    mask differs: {m_seed0 != m_seed1}")
    tmp1.unlink()
    tmp2.unlink()

    # ---------------------------------------------------------- source integrity
    sect("7. SOURCE INTEGRITY (section 15)")
    fp_after = degrade.source_fingerprint(run_dir, a.delta)
    same = {k: fp_before[k] == fp_after[k] for k in fp_before}
    for k in ("source_sha256", "source_bytes", "n_series", "n_bins_per_series",
              "capacities_bps", "first_bin_epoch", "last_bin_epoch",
              "value_checksum"):
        say(f"  {k:22} unchanged: {same[k]}")
    say(f"  ALL unchanged: {all(same.values())}")

    # 0% control must equal the complete telemetry rendered the same way
    complete = degrade.render_model_input(series, None)
    ctrl = list(csv.DictReader(
        (out / "mcar" / "000" / f"telemetry_observed_{a.delta}s.csv")
        .open(newline="", encoding="utf-8")))
    rendered = write_csv(out / "diagnostics" / "_complete_reference.csv",
                         degrade.MODEL_INPUT_COLUMNS, complete)
    hc = hashlib.sha256(rendered.read_bytes()).hexdigest()
    h0 = hashlib.sha256(
        (out / "mcar" / "000" / f"telemetry_observed_{a.delta}s.csv").read_bytes()
    ).hexdigest()
    say("")
    say(f"  0% control vs complete telemetry rendered in the same schema:")
    say(f"    control  sha256 {h0}")
    say(f"    complete sha256 {hc}")
    say(f"    identical: {h0 == hc}")
    say(f"    rows {len(ctrl)}, missing observations in control: "
        f"{sum(1 for r in ctrl if r['is_missing'] == '1')}")
    rendered.unlink()

    # ----------------------------------------------------------------- diagnostics out
    write_csv(out / "diagnostics" / "requested_vs_actual.csv",
              ["mechanism", "requested_rate_pct", "replicate", "series", "link_id",
               "direction", "class", "n_bins", "n_missing", "actual_rate_pct", "seed"],
              all_rows)
    write_csv(out / "diagnostics" / "gap_statistics.csv",
              list(gap_rows[0].keys()), gap_rows)
    (out / "diagnostics" / "mcar_independence.json").write_text(
        json.dumps(indep, indent=2), encoding="utf-8")

    # ------------------------------------------------------------------- plots
    import obs_plots
    (out / "plots").mkdir(parents=True, exist_ok=True)
    made = obs_plots.make_all(series, all_rows, gap_rows, indep, RATES_PCT,
                              a.replicates, n_bins, a.delta, out / "plots",
                              degrade, PRIMARY)
    sect("8. PLOTS")
    for name, q in made:
        say(f"  {name}  --  {q}")

    # ---------------------------------------------------------------- manifests
    (out / "logs").mkdir(parents=True, exist_ok=True)
    degdef = {
        "mechanism": "mcar",
        "definition": ("each telemetry bin is independently marked unavailable with "
                       "probability p; the timestamp remains known and the value is "
                       "absent"),
        "missing_observation_means": (f"one unavailable {a.delta}-second telemetry bin; "
                                      f"NOT zero traffic and NOT a shorter interval"),
        "draw": "independent Bernoulli per bin",
        "not_used": ["fixed-count subsample (induces negative dependence between bins)",
                     "forward fill", "backward fill", "interpolation",
                     "Kalman or learned imputation", "zero substitution"],
        "value_blindness": ("mcar_mask(n_bins, rate, rng) receives no utilization "
                            "values, so conditioning on the hidden value is impossible "
                            "by signature rather than by convention"),
        "rates_pct": list(RATES_PCT),
        "control": "the 0% condition consumes no randomness and is identical for every "
                   "replicate",
        "replicates_per_rate": a.replicates,
        "seed_derivation": {
            "function": "BLAKE2b-64 over 'obsv1:<master>:<mechanism>:<rate>:"
                        "<series>:<replicate>', masked to 63 bits",
            "master": obs_seeds.MASTER_DEGRADATION_SEED,
            "independent_of_workload": obs_seeds.independence_from_workload(
                meta["master_seed"]),
        },
        "link_handling": ("one independent mask per directed series. No correlated or "
                          "collector-level missingness in this implementation."),
        "columns": degrade.MODEL_INPUT_COLUMNS,
        "column_notes": {
            "utilization_observed": "empty when missing; never 0",
            "is_missing": "1 when the observation was removed",
            "bins_since_last_observed": ("staleness of the most recent observation, a "
                                         "function of the mask only. Not leakage: it "
                                         "carries no information about hidden values. "
                                         "Recorded because a persistence forecast under "
                                         "missingness depends on exactly this."),
        },
        "leakage_control": ("the canonical value of a removed bin is written nowhere in "
                            "experiments/observability/. Ground truth is obtained by "
                            "joining to the canonical artifact, identified by sha256."),
    }
    (out / "degradation_definition.json").write_text(json.dumps(degdef, indent=2),
                                                     encoding="utf-8")

    config = {
        "stage": "4A", "checkpoint": "A",
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "scientific_question": ("how does prediction reliability change when network "
                                "behaviour is fixed but the telemetry available to the "
                                "predictor becomes incomplete"),
        "part_a_scope": ("build and validate the degradation engine only. No prediction "
                         "evaluation, no imputation, no MAR/MNAR, no drift detection."),
        "independent_variable": "observability quality (MCAR missing fraction)",
        "canonical_source": {
            "run_id": meta["run_id"], "run_dir": str(run_dir),
            "file": f"derived/link_telemetry_{a.delta}s.csv",
            "sha256": fp_before["source_sha256"],
            "bytes": fp_before["source_bytes"],
            "n_series": fp_before["n_series"], "n_bins": n_bins,
            "delta_s": a.delta,
            "workload_master_seed": meta["master_seed"],
        },
        "series_classes": classes,
        "primary_validation_series": PRIMARY,
        "distinct_loaded_series": ["c1 R1->R2 (= c2 R2->R4)", "c3 R1->R3",
                                   "c4 R3->R4"],
        "environment": {
            "python": sys.version.split()[0], "platform": platform.platform(),
            "available": {"PyYAML": "6.0.3"},
            "absent": ["numpy", "pandas", "scipy", "scikit-learn", "statsmodels",
                       "matplotlib"],
            "constraint": "standard library only; this host has no outbound TCP from WSL",
        },
        "git": {"commit": git("rev-parse", "HEAD"),
                "commit_short": git("rev-parse", "--short", "HEAD"),
                "subject": git("log", "-1", "--format=%s")},
        "code_sha256_16": code_hashes(),
        "reproduce": f"python3 code/observability/generate_mcar.py --delta {a.delta} "
                     f"--replicates {a.replicates}",
    }
    (out / "config.json").write_text(json.dumps(config, indent=2), encoding="utf-8")

    (out / "manifest.json").write_text(json.dumps({
        "source_fingerprint_before": fp_before,
        "source_fingerprint_after": fp_after,
        "source_unchanged": all(same.values()),
        "conditions": {str(r): condition_summary[r] for r in RATES_PCT},
        "determinism": {"condition": "40% MCAR replicate 0",
                        "regenerated_byte_identical": h1 == h2,
                        "different_seed_changes_mask": m_seed0 != m_seed1,
                        "bins_changed_by_seed_switch": diff},
        "control_equals_complete": h0 == hc,
    }, indent=2), encoding="utf-8")

    (out / "logs" / "generate_mcar.txt").write_text("\n".join(log) + "\n",
                                                    encoding="utf-8")

    sect("9. ARTIFACTS")
    tot = n = 0
    for f in sorted(out.rglob("*")):
        if f.is_file():
            n += 1
            tot += f.stat().st_size
    say(f"  {n} files, {tot/1e6:.3f} MB under {out.relative_to(REPO)}")
    for f in sorted(out.iterdir()):
        if f.is_file():
            say(f"    {f.name}  ({f.stat().st_size:,} B)")
        else:
            cnt = sum(1 for x in f.rglob('*') if x.is_file())
            say(f"    {f.name}/  ({cnt} files)")
    say("")
    say(f"  Reproduce: {config['reproduce']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
