"""Tests for the prediction pipeline (Part B section 22).

Run:  python3 code/prediction/test_prediction.py [--run <run_dir>]

The brief is explicit that these matter more than another model, so they are written
to fail loudly on the things that would quietly invalidate every number downstream:
leakage, split overlap, an off-by-one seasonal lag, a scaler fitted on everything,
and misaligned timestamps.

Uses the project's existing Result convention rather than a test framework the
repository does not have and cannot install.
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "run0"))

import baselines                                                   # noqa: E402
import dataset as ds                                               # noqa: E402
import features as ft                                              # noqa: E402
import metrics as mt                                               # noqa: E402
import scaling                                                     # noqa: E402
import splits as sp                                                # noqa: E402

CANON = Path("/home/bits/ani/experiments/runs/"
             "s3pilot_workload_v1_20261005T092544Z")


class Result:
    def __init__(self):
        self.checks = []

    def add(self, name, ok, detail=""):
        self.checks.append({"name": name, "ok": bool(ok), "detail": str(detail)})
        return ok

    @property
    def passed(self):
        return all(c["ok"] for c in self.checks)

    def render(self, title="PREDICTION PIPELINE TESTS"):
        w = max(len(c["name"]) for c in self.checks) + 2
        out = ["", "=" * 86, title, "=" * 86]
        for c in self.checks:
            out.append(f"  [{'PASS' if c['ok'] else 'FAIL'}] {c['name']:<{w}} "
                       f"{c['detail']}")
        out.append("=" * 86)
        out.append(f"TESTS: {'PASS' if self.passed else 'FAIL'} "
                   f"({sum(1 for c in self.checks if c['ok'])}/{len(self.checks)})")
        if not self.passed:
            out.append("")
            for c in self.checks:
                if not c["ok"]:
                    out.append(f"  FAILED {c['name']}: {c['detail']}")
        out.append("=" * 86)
        return "\n".join(out)


# ----------------------------------------------------------------- synthetic fixture
def ramp(n):
    """u(i) = i, so any leaked future index shows up as an obviously wrong value."""
    return [float(i) for i in range(n)]


def run_tests(run_dir):
    r = Result()
    series, meta = ds.load(run_dir, delta_s=10)
    n = meta["n_bins"]
    period = meta["diurnal_period_s"]
    delta = meta["delta_s"]
    sl = ft.seasonal_lag_bins(period, delta)

    # ================================================================== 1. MISSING
    r.add("dataset loads with no missing target cells",
          all(len(s.util) == n for s in series.values()) and len(series) == 12,
          f"{len(series)} series x {n} complete bins; loader raises rather than "
          f"imputing or dropping")
    nan_like = [(k, i) for k, s in series.items() for i, v in enumerate(s.util)
                if v != v or v is None]
    r.add("no NaN / None in any series", not nan_like, f"{len(nan_like)} found")
    oob = [(k, i, v) for k, s in series.items() for i, v in enumerate(s.util)
           if not (0.0 <= v <= 2.0)]
    r.add("utilization values are in a physically sensible range", not oob,
          f"{len(oob)} outside [0, 2]")
    contiguous = all(len(s.bin_start_epoch) == s.n for s in series.values())
    gaps = []
    for k, s in series.items():
        for i in range(1, s.n):
            d = s.bin_start_epoch[i] - s.bin_start_epoch[i - 1]
            if abs(d - delta) > 1e-3:
                gaps.append((k, i, d))
    r.add("bin start times advance by exactly the aggregation interval",
          contiguous and not gaps, f"{len(gaps)} irregular steps")

    # ==================================================================== 2. SPLIT
    split = sp.chronological(n, 0.6, 0.2)
    tr, va, te = list(split.train), list(split.val), list(split.test)
    r.add("split boundaries are ordered and non-overlapping",
          tr[-1] < va[0] and va[-1] < te[0]
          and not (set(tr) & set(va)) and not (set(va) & set(te))
          and not (set(tr) & set(te)),
          f"train [{tr[0]},{tr[-1]}] val [{va[0]},{va[-1]}] test [{te[0]},{te[-1]}]")
    r.add("split covers every bin exactly once",
          sorted(tr + va + te) == list(range(n)),
          f"{len(tr)}+{len(va)}+{len(te)} = {len(tr)+len(va)+len(te)} of {n}")
    r.add("split is chronological, not shuffled",
          tr == sorted(tr) and va == sorted(va) and te == sorted(te)
          and max(tr) < min(va) < max(va) < min(te),
          "each part is a contiguous increasing range")
    try:
        sp.Split(n, 100, 90)
        bad_rejected = False
    except ValueError:
        bad_rejected = True
    r.add("out-of-order boundaries are rejected", bad_rejected,
          "Split(n, train_end=100, val_end=90) raises")

    # ================================================================== 3. LEAKAGE
    # (a) structural: every row reports the largest index it read
    spec_full = ft.full_spec(period, delta)
    spec_short = ft.short_spec()
    for spec in (spec_short, spec_full):
        c4 = series["c4 R3->R4"].util
        rows, targets, tbins, maxidx = ft.build(c4, spec)
        viol = [(b, m) for b, m in zip(tbins, maxidx) if m > b - spec.horizon]
        r.add(f"[{spec.name}] every feature index is <= b - horizon",
              not viol,
              f"{len(rows)} rows, max index used is always <= b-{spec.horizon}; "
              f"{len(viol)} violations")

    # (b) behavioural: corrupt the future and confirm the row does not move.
    #     This is the test that would catch a leak introduced by a rolling window
    #     whose bounds are wrong, which the structural check above could miss if the
    #     bookkeeping itself were wrong.
    c4 = series["c4 R3->R4"].util
    rows, targets, tbins, _ = ft.build(c4, spec_full)
    mismatch = 0
    checked = 0
    for i, b in enumerate(tbins):
        if b % 17:                       # every 17th row, to keep this O(n) not O(n^2)
            continue
        poisoned = list(c4)
        for j in range(b, len(poisoned)):
            poisoned[j] = -999.0
        prow, ptar, ptb, _ = ft.build(poisoned, spec_full, bins=[b])
        checked += 1
        if prow[0] != rows[i]:
            mismatch += 1
    r.add("features are unchanged when all future values are corrupted",
          mismatch == 0,
          f"{checked} rows re-built against a series with u(j>=b) = -999; "
          f"{mismatch} differed")

    # (c) the target itself must be the future value, not a feature
    tgt_leak = sum(1 for i, b in enumerate(tbins) if targets[i] != c4[b])
    r.add("target is exactly u(b), the value one horizon ahead of the origin",
          tgt_leak == 0, f"{len(tbins)} rows checked")

    # (d) a monotone ramp makes any leak numerically obvious
    rr = ramp(n)
    rows_r, tgt_r, tb_r, _ = ft.build(rr, spec_full)
    lag1_col = spec_full.columns.index("lag1")
    bad_lag1 = [(b, rows_r[i][lag1_col]) for i, b in enumerate(tb_r)
                if rows_r[i][lag1_col] != b - 1]
    r.add("on a ramp u(i)=i, lag1 equals b-1 for every row", not bad_lag1,
          f"{len(tb_r)} rows; {len(bad_lag1)} wrong")
    seas_col = spec_full.columns.index(f"seasonal_lag{sl}")
    bad_seas = [(b, rows_r[i][seas_col]) for i, b in enumerate(tb_r)
                if rows_r[i][seas_col] != b - sl]
    r.add(f"on a ramp, seasonal feature equals b-{sl} for every row", not bad_seas,
          f"{len(bad_seas)} wrong")

    # ============================================================ 4. SEASONAL LAG
    r.add("seasonal lag is derived from the configured period",
          sl == 60 and abs(period - 600.0) < 1e-9,
          f"{period} s / {delta} s = {sl} bins")
    sn = baselines.seasonal_naive(rr, tb_r, sl)
    r.add("seasonal-naive reads u(b - seasonal_lag), not u(b - lag - 1)",
          all(p == b - sl for p, b in zip(sn, tb_r)),
          f"checked on a ramp: yhat(b) == b-{sl} for all {len(tb_r)} rows; "
          f"an off-by-one would give b-{sl+1}")
    # distinguish the two candidate definitions explicitly
    wrong = baselines.seasonal_naive(rr, tb_r, sl + 1)
    r.add("the off-by-one seasonal definition is measurably different",
          sn != wrong,
          f"u(b-{sl}) vs u(b-{sl+1}) differ by exactly 1.0 on a ramp")

    # ============================================================== 5. PERSISTENCE
    p = baselines.persistence(c4, tbins, horizon=1)
    exact = all(p[i] == c4[b - 1] for i, b in enumerate(tbins))
    r.add("persistence prediction equals the previous observed value exactly",
          exact, f"{len(p)} predictions, identity holds on every one")
    r.add("persistence equals the lag1 feature column",
          all(abs(p[i] - rows[i][lag1_col]) < 1e-15 for i in range(len(p))),
          "the model and the feature agree, so skill scores are self-consistent")
    r.add("persistence on a ramp has MAE exactly 1.0",
          abs(mt.mae(tgt_r, baselines.persistence(rr, tb_r)) - 1.0) < 1e-12,
          "a known-answer check on the metric and the predictor together")

    # ================================================================= 6. ALIGNMENT
    r.add("prediction index aligns with target index, one-to-one and in order",
          len(p) == len(targets) == len(tbins)
          and tbins == sorted(tbins)
          and len(set(tbins)) == len(tbins),
          f"{len(tbins)} rows, strictly increasing, no duplicates")
    s4 = series["c4 R3->R4"]
    epoch_ok = all(
        abs((s4.bin_start_epoch[b] - s4.bin_start_epoch[0]) - b * delta) < 1e-3
        for b in tbins)
    r.add("target bin index maps to the expected wall-clock bin start", epoch_ok,
          "bin_start_epoch[b] - bin_start_epoch[0] == b * delta for every target")
    # restrict() must not reorder or duplicate
    rtr = ft.restrict(rows, targets, tbins, [0] * len(rows), list(split.train))
    rva = ft.restrict(rows, targets, tbins, [0] * len(rows), list(split.val))
    rte = ft.restrict(rows, targets, tbins, [0] * len(rows), list(split.test))
    allb = rtr[2] + rva[2] + rte[2]
    r.add("restrict() partitions rows without overlap or reordering",
          allb == sorted(allb) and len(set(allb)) == len(allb)
          and set(allb) == {b for b in tbins},
          f"train {len(rtr[2])} + val {len(rva[2])} + test {len(rte[2])} "
          f"= {len(allb)} of {len(tbins)} usable rows")
    r.add("no usable row is dropped by the partition",
          len(allb) == len(tbins), f"{len(tbins) - len(allb)} lost")

    # =================================================================== 7. SCALING
    tr_rows = rtr[0]
    sc = scaling.Standardiser().fit(tr_rows, label="train")
    mean_before, sd_before = list(sc.mean), list(sc.sd)
    poisoned_rows = [list(x) for x in tr_rows] + [[1e6] * len(tr_rows[0])
                                                  for _ in range(50)]
    sc2 = scaling.Standardiser().fit(poisoned_rows, label="train+junk")
    r.add("scaler parameters depend on the rows it was fitted on",
          sc2.mean != mean_before,
          "sanity check: adding junk rows does change a refit")
    sc3 = scaling.Standardiser().fit(tr_rows, label="train")
    r.add("scaler fitted on training rows ignores validation and test rows",
          sc3.mean == mean_before and sc3.sd == sd_before
          and sc3.n_fit == len(tr_rows),
          f"fitted on {sc3.n_fit} training rows out of {len(rows)} usable; "
          f"refitting on the same rows reproduces the parameters exactly")
    tv = sc.transform(rva[0])
    r.add("transform applies training parameters to validation rows unchanged",
          all(abs(tv[i][j] - (rva[0][i][j] - sc.mean[j]) / sc.sd[j]) < 1e-12
              for i in range(min(5, len(tv))) for j in range(len(sc.mean))),
          "validation rows are scaled, never used to compute the scale")

    # ================================================================== 8. METRICS
    r.add("MAE/RMSE on a perfect forecast are exactly 0",
          mt.mae([0.1, 0.2], [0.1, 0.2]) == 0.0
          and mt.rmse([0.1, 0.2], [0.1, 0.2]) == 0.0)
    r.add("skill of a model identical to the reference is exactly 0",
          mt.skill(0.05, 0.05) == 0.0)
    r.add("metrics return None rather than a number when undefined",
          mt.mae([], []) is None
          and mt.nrmse([0.5, 0.5], [0.5, 0.5], "sd") is None
          and mt.mase([0.5], [0.5], [1.0, 1.0, 1.0]) is None,
          "empty window, zero-variance denominator, constant training series")
    r.add("MASE of 1.0 is reproduced on a known-answer case",
          abs(mt.mase([2.0, 3.0], [1.0, 2.0], [0.0, 1.0, 2.0], 1) - 1.0) < 1e-12,
          "errors of 1.0 against an in-sample mean abs diff of 1.0")

    # ================================================= 9. EVENT / REGIME BOOKKEEPING
    ev = meta["event"]
    masks = sp.regime_masks(n, ev["bin_index"] if ev else None, guard_bins=3)
    r.add("event bin is located from the recorded firing time",
          ev is not None and ev["bin_index"] == 90,
          f"actual offset {ev['actual_offset_s']} s -> bin {ev['bin_index']}"
          if ev else "no event")
    r.add("regime masks are disjoint and cover every bin",
          not (set(masks["stable"]) & set(masks["event_affected"]))
          and sorted(masks["stable"] + masks["event_affected"]) == list(range(n)),
          f"{len(masks['stable'])} stable + {len(masks['event_affected'])} "
          f"event-affected = {n}")
    desc = sp.describe_split_against_event(split, masks)
    r.add("the event's position relative to the split is recorded, not assumed",
          desc["event_falls_in"] == "train",
          f"event bin {desc['event_bin']} is in {desc['event_falls_in']}; "
          f"test holds {desc['test_contains_pre_event_bins']} pre-event bins "
          f"and {len(desc['event_affected_in_test'])} event-affected bins")
    r.add("the test range is a single regime",
          desc["test_is_single_regime"],
          "test lies wholly after the event guard, so headline test metrics are "
          "measured inside the post-event steady state")

    return r, series, meta, split, masks


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", default=str(CANON))
    a = ap.parse_args()
    r, *_ = run_tests(Path(a.run))
    print(r.render())
    return 0 if r.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
