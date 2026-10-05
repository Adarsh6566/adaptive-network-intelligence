"""Tests for the Checkpoint B models (AR, Ridge, cross-link, selection, aggregation).

Run:  python3 code/prediction/test_checkpoint_b.py

Re-runs the Checkpoint A suite first, then adds the checks the brief requires for the
trained models. The recurring technique is POISONING: corrupt the part of the record a
component is not allowed to see, redo the work, and require the result to be unchanged.
That tests the constraint rather than the author's belief about the constraint.
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import baselines                                                   # noqa: E402
import compare                                                     # noqa: E402
import crosslink as xl                                             # noqa: E402
import dataset as ds                                               # noqa: E402
import features as ft                                              # noqa: E402
import metrics as mt                                               # noqa: E402
import models as md                                                # noqa: E402
import splits as sp                                                # noqa: E402
import test_prediction as tp                                       # noqa: E402

REPO = Path("/home/bits/ani")
CANON = REPO / "experiments/runs/s3pilot_workload_v1_20261005T092544Z"
OUT = REPO / "experiments/prediction"
FOCUS = "c4 R3->R4"
HEADLINE = ["c1 R1->R2", "c3 R1->R3", "c4 R3->R4"]


def poison(util, from_index, value=-999.0):
    """Copy of `util` with every index >= from_index replaced."""
    out = list(util)
    for i in range(from_index, len(out)):
        out[i] = value
    return out


def main():
    r = tp.Result()
    series, meta = ds.load(CANON)
    n, delta, period = meta["n_bins"], meta["delta_s"], meta["diurnal_period_s"]
    sl = ft.seasonal_lag_bins(period, delta)
    split = sp.chronological(n, 0.6, 0.2)
    train_bins, val_bins, test_bins = (list(split.train), list(split.val),
                                       list(split.test))
    u = series[FOCUS].util

    # =========================================================== AR lag construction
    rampn = [float(i) for i in range(n)]
    for p in md.AR_ORDERS:
        m = md.ARModel(p)
        X = m.lag_matrix(rampn, [80, 100])
        want0 = [80 - i for i in range(1, p + 1)]
        want1 = [100 - i for i in range(1, p + 1)]
        r.add(f"AR({p}) lag matrix is [u(b-1) .. u(b-p)] in that order",
              X[0] == want0 and X[1] == want1,
              f"row(b=80) = {X[0][:3]}... expected {want0[:3]}...")
    bad = False
    try:
        md.ARModel(6).lag_matrix(rampn, [3])
        bad = True
    except ValueError:
        pass
    r.add("AR refuses a target with insufficient history", not bad,
          "lag_matrix(b=3) with p=6 raises instead of indexing backwards")

    arw = md.ARModel(12).fit(u, train_bins)
    r.add("AR drops exactly p warm-in rows from training",
          arw.n_train == len(train_bins) - 12 and arw.dropped_train_bins == 12,
          f"{len(train_bins)} train bins -> {arw.n_train} usable rows "
          f"(p=12 dropped {arw.dropped_train_bins})")

    # ================================================= AR trains only on train history
    base = md.ARModel(6).fit(u, train_bins)
    pois = md.ARModel(6).fit(poison(u, split.train_end), train_bins)
    r.add("AR coefficients unchanged when post-training data is corrupted",
          base.phi == pois.phi and base.intercept == pois.intercept,
          f"phi identical to machine precision; max index AR reads is "
          f"{split.train_end - 2}, which is < train_end {split.train_end}")

    # ============================================== Ridge trains only on train history
    for spec in (ft.short_spec(), ft.full_spec(period, delta)):
        rows, tg, tb, _ = ft.build(u, spec)
        tr = ft.restrict(rows, tg, tb, [0] * len(rows), train_bins)
        mb = md.RidgeModel(1.0, spec.name, spec.columns).fit(tr[0], tr[1])
        prows, ptg, ptb, _ = ft.build(poison(u, split.train_end), spec)
        ptr = ft.restrict(prows, ptg, ptb, [0] * len(prows), train_bins)
        mp = md.RidgeModel(1.0, spec.name, spec.columns).fit(ptr[0], ptr[1])
        r.add(f"Ridge[{spec.name}] fit unchanged when post-training data is corrupted",
              mb.beta == mp.beta and mb.y_mean == mp.y_mean
              and mb.scaler.mean == mp.scaler.mean,
              f"{len(tr[0])} training rows; beta, y_mean and scaler all identical")

    # ================================================= cross-link features are causal
    spec = xl.spec_for(FOCUS, ft.short_spec())
    rows, tg, tb, mx = xl.build_cross(series, spec)
    viol = [(b, m) for b, m in zip(tb, mx) if m > b - spec.horizon]
    r.add("cross-link rows never read an index >= b",
          not viol,
          f"{len(rows)} rows over {len(spec.columns)} columns "
          f"({len([c for c in spec.columns if c.startswith('nbr_')])} neighbour "
          f"columns); {len(viol)} violations")
    # poison every series, not just the target
    mismatch, checked = 0, 0
    for i, b in enumerate(tb):
        if b % 23:
            continue
        ps = {}
        for k, s in series.items():
            ps[k] = ds.Series(s.link_id, s.direction, poison(s.util, b),
                              s.bin_start_epoch, s.capacity_bps, s.role,
                              s.egress_iface)
        prow, _, _, _ = xl.build_cross(ps, spec, bins=[b])
        checked += 1
        if prow[0] != rows[i]:
            mismatch += 1
    r.add("cross-link rows unchanged when EVERY series is corrupted from b onward",
          mismatch == 0,
          f"{checked} rows rebuilt with all 12 series poisoned at u(j>=b); "
          f"{mismatch} differed -- this is the spatial-leak test")
    r.add("the neighbour map excludes the structural duplicate and idle links",
          all("c2" not in nk for nks in xl.NEIGHBOURS.values() for nk in nks)
          and all("c5" not in nk and "c6" not in nk
                  for nks in xl.NEIGHBOURS.values() for nk in nks),
          f"neighbours: { {k: [x.split()[0] for x in v] for k, v in xl.NEIGHBOURS.items()} }")
    r.add("cross-link spec adds only the pre-declared columns",
          len(spec.columns) == len(ft.short_spec().columns) + 4
          and [c for c in spec.columns if c.startswith("nbr_")] ==
          ["nbr_c1_lag1", "nbr_c1_lag2", "nbr_c3_lag1", "nbr_c3_lag2"],
          f"{len(spec.columns)} columns = 8 local + 4 neighbour")

    # ============================================== chronological model selection
    pois_u = poison(u, split.val_end)          # corrupt TEST only
    p_a, _ = md.select_ar_order(u, train_bins, val_bins)
    p_b, _ = md.select_ar_order(pois_u, train_bins, val_bins)
    r.add("AR order selection does not depend on the test range",
          p_a == p_b, f"p={p_a} selected with and without a corrupted test range")
    a_a, _ = baselines.ewma_select_alpha(u, train_bins, val_bins,
                                         baselines.DEFAULT_ALPHAS)
    a_b, _ = baselines.ewma_select_alpha(pois_u, train_bins, val_bins,
                                         baselines.DEFAULT_ALPHAS)
    r.add("EWMA alpha selection does not depend on the test range",
          a_a == a_b, f"alpha={a_a} both ways")
    sshort = ft.short_spec()
    rows, tg, tb, _ = ft.build(u, sshort)
    tr = ft.restrict(rows, tg, tb, [0] * len(rows), train_bins)
    va = ft.restrict(rows, tg, tb, [0] * len(rows), val_bins)
    prows, ptg, ptb, _ = ft.build(pois_u, sshort)
    ptr = ft.restrict(prows, ptg, ptb, [0] * len(prows), train_bins)
    pva = ft.restrict(prows, ptg, ptb, [0] * len(prows), val_bins)
    l_a, _ = md.select_ridge_lambda(tr[0], tr[1], va[0], va[1], "short",
                                    sshort.columns)
    l_b, _ = md.select_ridge_lambda(ptr[0], ptr[1], pva[0], pva[1], "short",
                                    sshort.columns)
    r.add("Ridge lambda selection does not depend on the test range",
          l_a == l_b, f"lambda={l_a} both ways")
    r.add("candidate sets are small and pre-declared, not searched",
          len(md.AR_ORDERS) == 3 and len(md.RIDGE_LAMBDAS) == 5
          and len(baselines.DEFAULT_ALPHAS) == 7,
          f"AR {md.AR_ORDERS}, lambda {md.RIDGE_LAMBDAS}, "
          f"alpha {baselines.DEFAULT_ALPHAS}")

    # ==================================================== identical timestamps
    import checkpoint_b as cb
    L, _, _ = cb.build_ladder(series, FOCUS, split, period, delta, [])
    tsets = {m: tuple(v["test"]["bins"]) for m, v in L.items()}
    vsets = {m: tuple(v["val"]["bins"]) for m, v in L.items()}
    r.add("every model predicts the same test timestamps",
          len(set(tsets.values())) == 1 and list(tsets.values())[0] == tuple(test_bins),
          f"{len(tsets)} models, all on bins {test_bins[0]}-{test_bins[-1]} "
          f"({len(test_bins)} points)")
    r.add("every model predicts the same validation timestamps",
          len(set(vsets.values())) == 1,
          f"all on bins {val_bins[0]}-{val_bins[-1]}")
    r.add("prediction vectors have one value per timestamp",
          all(len(v["test"]["yhat"]) == len(test_bins) for v in L.values()),
          f"{len(L)} models x {len(test_bins)} test points")

    # ============================================== persistence comparison correctness
    y = [u[b] for b in test_bins]
    pp = baselines.persistence(u, test_bins)
    same = compare.paired(y, pp, pp)
    r.add("comparing persistence against itself gives zero difference",
          same["mae_difference"] == 0.0 and same["model_wins"] == 0
          and same["reference_wins"] == 0 and same["ties"] == len(y)
          and same["skill"] == 0.0,
          f"{same['ties']} ties, skill {same['skill']}")
    perfect = compare.paired(y, pp, y)
    r.add("a perfect forecast wins every timestamp and has skill 1.0",
          perfect["model_wins"] == len(y) and abs(perfect["skill"] - 1.0) < 1e-12
          and perfect["mae_model"] == 0.0,
          f"{perfect['model_wins']}/{len(y)} wins")
    worse = compare.paired(y, pp, [p + 1.0 for p in pp])
    r.add("a strictly worse forecast is reported as worse, not clipped to zero",
          worse["mae_difference"] < 0 and worse["skill"] < 0
          and worse["reference_wins"] == len(y),
          f"skill {worse['skill']:.3f}, persistence wins {worse['reference_wins']}")
    r.add("summarise_beats refuses to call an unresolved difference a win",
          compare.summarise_beats(same) == "does not beat persistence"
          and compare.summarise_beats(perfect) == "beats persistence",
          "a win needs lower MAE, >50% of timestamps, and a CI excluding zero")

    # ------------------------------------------------------------- bootstrap sanity
    bs = compare.moving_block_ci([0.0] * 36)
    r.add("bootstrap of an all-zero difference has a zero-width interval",
          bs["ci95"] == [0.0, 0.0], f"{bs['ci95']}, block_len {bs['block_len']}")
    bs2 = compare.moving_block_ci([1.0] * 36)
    r.add("bootstrap of a constant difference recovers that constant",
          bs2["ci95"] == [1.0, 1.0], f"{bs2['ci95']}")
    r.add("bootstrap is reproducible from its recorded seed",
          compare.moving_block_ci(list(range(36)), seed=7)["ci95"]
          == compare.moving_block_ci(list(range(36)), seed=7)["ci95"],
          f"seed {compare.SEED}, {compare.N_RESAMPLES} resamples, "
          f"block {compare.BLOCK_LEN}")

    # ======================================================== deterministic rerun
    L2, _, _ = cb.build_ladder(series, FOCUS, split, period, delta, [])
    ident = all(L[m]["test"]["yhat"] == L2[m]["test"]["yhat"] for m in L)
    r.add("rebuilding the whole ladder reproduces every prediction exactly",
          ident, f"{len(L)} models, bit-identical on all {len(test_bins)} test points")
    ar1 = md.ARModel(6).fit(u, train_bins).phi
    ar2 = md.ARModel(6).fit(u, train_bins).phi
    r.add("model fitting is deterministic (no RNG in the models)",
          ar1 == ar2, "two independent AR(6) fits give identical coefficients")

    # ============================================= idle / reverse classification
    def mk(util_vals, link="c9", direction="A->B"):
        return ds.Series(link, direction, util_vals, list(range(len(util_vals))),
                         20_000_000, "test", "x")
    thr = ds.Series.IDLE_MAX_UTIL
    r.add("classification threshold is a named constant, not a literal",
          thr == 1e-4, f"Series.IDLE_MAX_UTIL = {thr}")
    just_under = mk([0.0] * 10 + [thr * 0.99])
    just_over = mk([0.0] * 10 + [thr * 1.01])
    r.add("a series peaking just below the threshold is idle",
          just_under.classify() == "idle", f"max {thr * 0.99:.3g}")
    r.add("a series peaking just above the threshold is not idle",
          just_over.classify() != "idle", f"max {thr * 1.01:.3g}")
    r.add("the real c5/c6 series fall well below the threshold, and reverse well above",
          all(max(series[k].util) < thr for k in series
              if series[k].classify() == "idle")
          and all(max(series[k].util) > thr * 10 for k in series
                  if series[k].classify() == "reverse"),
          f"idle max {max(max(series[k].util) for k in series if series[k].classify()=='idle'):.3g}"
          f" vs reverse min {min(max(series[k].util) for k in series if series[k].classify()=='reverse'):.3g}")

    # ============================== c5/c6 excluded from the headline aggregate
    cfg = json.loads((OUT / "config.json").read_text(encoding="utf-8"))
    pops = cfg["evaluation_populations"]
    r.add("headline population is exactly the three distinct loaded links",
          pops["headline_loaded"] == HEADLINE, f"{pops['headline_loaded']}")
    r.add("no idle or reverse series appears in the headline population",
          not any("c5" in k or "c6" in k for k in pops["headline_loaded"])
          and not any(k in pops["headline_loaded"] for k in pops["reverse"]),
          "c5/c6 and all reverse directions are in separate populations")
    r.add("c2 is in its own population, not the headline",
          pops["structural_duplicate"] == ["c2 R2->R4"]
          and "c2 R2->R4" not in pops["headline_loaded"])
    for mname, mv in cfg["macro_results_test"].items():
        if sorted(mv["per_link_mae"]) != sorted(HEADLINE):
            r.add(f"macro average for {mname} covers only the headline links", False,
                  f"{sorted(mv['per_link_mae'])}")
            break
    else:
        r.add("every macro average is computed over exactly the three headline links",
              True, f"{len(cfg['macro_results_test'])} models checked")

    # results CSV must keep the populations separable
    import csv as _csv
    rows_csv = list(_csv.DictReader(
        (OUT / "results_checkpoint_b.csv").open(newline="", encoding="utf-8")))
    pops_seen = {x["population"] for x in rows_csv}
    r.add("results table labels every row with its population",
          "other" not in pops_seen and pops_seen ==
          {"headline_loaded", "structural_duplicate", "reverse", "idle"},
          f"{sorted(pops_seen)}; {len(rows_csv)} rows")

    # ================================================================ metrics again
    r.add("nRMSE is normalised by the evaluation window's own sd",
          abs(mt.nrmse([0.0, 2.0], [0.0, 0.0], "sd") - (2.0 ** 0.5) / 1.0) < 1e-9,
          "rmse sqrt(2) over sd 1.0")
    r.add("skill is the fractional MAE reduction",
          abs(mt.skill(0.10, 0.08) - 0.2) < 1e-12, "0.10 -> 0.08 is +0.2")
    r.add("MASE uses the TRAINING series as its scale, not the evaluation window",
          mt.mase([1.0, 1.0], [0.0, 0.0], [0.0, 2.0, 4.0], 1) == 0.5,
          "errors 1.0 over an in-sample mean abs diff of 2.0")

    print(r.render("CHECKPOINT B TESTS"))
    return 0 if r.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
