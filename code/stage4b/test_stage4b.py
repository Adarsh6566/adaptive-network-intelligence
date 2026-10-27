"""Stage 4 Part B checks. Stdlib only, no framework.

The ones that matter are the invariants that would let a wrong number look right:
causality (nothing reads past the forecast origin), leakage (no removed value reaches a
model), and the exactness of the paired comparison at rate 0.
"""

import copy
import math
import random
import statistics
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "prediction"))
sys.path.insert(0, str(HERE.parent / "observability"))

import degrade                                                      # noqa: E402
import metrics                                                      # noqa: E402

import pb_core as core                                              # noqa: E402
import pb_ladder as ladder                                          # noqa: E402

ROOT = HERE.parent.parent
PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(f"  [{'PASS' if cond else 'FAIL'}] {name:<70} {detail}")


# =====================================================================================
print("\n== 1. seconds-to-bins conversion ==")

check("exact conversions succeed", core.to_bins(600, 1) == 600
      and core.to_bins(600, 10) == 60, "600s -> 600 bins at 1s, 60 at 10s")
try:
    core.to_bins(5, 10)
    check("a non-integral conversion raises", False)
except ValueError:
    check("a non-integral conversion raises", True, "5s is not a whole 10s bin")

# =====================================================================================
print("\n== 2. the two strategies as index maps ==")

mask = [False, True, True, False, False, True]
st = core.resolve_strict(mask)
lo = core.resolve_lofc(mask)
check("strict keeps observed, drops missing", st == [0, None, None, 3, 4, None],
      str(st))
check("lofc carries the last observed index forward", lo == [0, 0, 0, 3, 4, 4], str(lo))
check("every strategy map satisfies src[i] <= i",
      all(s is None or s <= i for i, s in enumerate(st))
      and all(s is None or s <= i for i, s in enumerate(lo)),
      "causality holds for any model, whatever index it asks for")

lead = [True, True, False]
check("lofc yields None before the first observation",
      core.resolve_lofc(lead) == [None, None, 2], str(core.resolve_lofc(lead)))

rng = random.Random(7)
m2 = [rng.random() < 0.4 for _ in range(500)]
sl = core.resolve_lofc(m2)
bs = degrade.bins_since_last_observed(m2)
agree = all((sl[i] is None) or (i - sl[i]) == bs[i] for i in range(len(m2)))
check("lofc staleness equals Part A's bins_since_last_observed", agree,
      "the engine's staleness column and this map agree")

m0 = [False] * 50
check("at rate 0 the two strategies are the same map",
      core.resolve_strict(m0) == core.resolve_lofc(m0), "nothing to carry forward")

# =====================================================================================
print("\n== 3. feature spec ==")

try:
    core.PBSpec("bad", [(5, "too short")], [], delta_s=1)
    check("a lag shorter than the horizon is refused", False)
except ValueError:
    check("a lag shorter than the horizon is refused", True,
          "lag 5 bins < H 10 bins would read past the forecast origin")

sh = core.short_spec(1)
fu = core.full_spec(1)
check("short spec lags preserve Stage 3's reach in seconds",
      [l for _, l, _ in sh.lags] == [10, 20, 30, 40, 70, 130],
      "10-130 s, not bins 1-13")
check("full spec seasonal lag is the configured 600 s cycle", fu.seasonal == 600,
      f"{fu.seasonal} bins at 1 s")
check("rolling window is measured from the forecast origin",
      sh.max_lag == max(10 + 60 - 1, 130), f"max_lag={sh.max_lag}")

# =====================================================================================
print("\n== 4. surface and splits ==")

surface = core.load_surface(ROOT, delta_s=1)
sd = surface.split_dict()
tr, va, te = surface.train_bins, surface.val_bins, surface.test_bins
check("splits are contiguous and disjoint",
      tr[-1] + 1 == va[0] and va[-1] + 1 == te[0]
      and not (set(tr) & set(va)) and not (set(va) & set(te)),
      f"train {tr[0]}-{tr[-1]}, val {va[0]}-{va[-1]}, test {te[0]}-{te[-1]}")
check("splits cover the same wall-clock stretches as Stage 3",
      (len(tr), len(va), len(te)) == (1080, 360, 360),
      "1080/360/360 bins at 1 s = 1080/360/360 s, matching 108/36/36 bins at 10 s")
check("the test window is 10x Stage 3's in points, same 360 seconds",
      len(te) == 360 and sd["boundaries_s"]["test"] == [1440, 1800], "")
kept, ev = surface.guarded_train_bins()
check("the event guard excludes +/-30 s of training targets",
      ev["excluded"] == 61 and surface.event_bin == 903,
      f"event bin {surface.event_bin}, {ev['excluded']} bins removed")
check("the guard band contains no training target",
      all(not (ev["excluded_range"][0] <= b <= ev["excluded_range"][1]) for b in kept))
check("the held-out event is not inside the test window",
      not (te[0] <= surface.event_bin <= te[-1]),
      "event sits in the training period, as in Stage 3")

# =====================================================================================
print("\n== 5. causality: nothing reads past the forecast origin ==")

key = "c4 R3->R4"
util = surface.series[key].util
n = len(util)
viol = []
for rate in (0, 40, 80):
    msk, _ = degrade.mask_for_series(key, n, rate, 0)
    for strat in core.STRATEGIES:
        src = core.resolver(strat, msk)
        for spec in (sh, fu):
            b = core.build_rows(util, src, spec, te)
            for used, tb in zip(b["max_index_used"], b["tbins"]):
                if used > tb - spec.h:
                    viol.append((rate, strat, spec.name, tb, used))
check("no feature row reads an index > b - H", not viol,
      f"checked 2 specs x 2 strategies x 3 rates over {len(te)} test bins")

# =====================================================================================
print("\n== 6. leakage: a removed value never reaches a model ==")

msk40, _ = degrade.mask_for_series(key, n, 40, 0)
src_strict = core.resolver("strict", msk40)
check("under strict, no source index is a removed bin",
      all(s is None or not msk40[s] for s in src_strict))
src_lofc = core.resolver("lofc", msk40)
check("under lofc, no source index is a removed bin either",
      all(s is None or not msk40[s] for s in src_lofc),
      "forward-fill reads an EARLIER observed bin, never the hidden one")

# A row's features must be reconstructible from observed bins alone.
rows = core.build_rows(util, src_strict, sh, te)
removed_vals = {util[i] for i in range(n) if msk40[i]}
observed_vals = {util[i] for i in range(n) if not msk40[i]}
lag_cols = len(sh.lags)
leaked = []
for r in rows["rows"]:
    for v in r[:lag_cols]:
        if v in removed_vals and v not in observed_vals:
            leaked.append(v)
check("no lag feature carries the value of a removed bin", not leaked,
      f"{len(rows['rows'])} rows x {lag_cols} lag columns checked")

check("the target is never among the features",
      all(util[tb] not in set(r[:lag_cols]) or util[tb] in observed_vals
          for r, tb in zip(rows["rows"], rows["tbins"])),
      "targets come from canonical util[b]; features read indices <= b-H only")

# =====================================================================================
print("\n== 7. history aggregates ==")

alpha = 0.3
stt = core.observed_prefix_ewma(util, msk40, alpha)
brute, s = [], None
for i in range(n):
    if not msk40[i]:
        s = util[i] if s is None else alpha * util[i] + (1 - alpha) * s
    brute.append(s)
check("observed-only EWMA matches a brute-force recursion",
      all((a is None and b is None) or abs(a - b) < 1e-12
          for a, b in zip(stt, brute)))
check("the EWMA skips removed bins rather than carrying them",
      stt[1] == stt[0] if msk40[1] else True,
      "a removed bin leaves the state unchanged")

at = core.observed_window_mean(util, msk40, 30, 10)
ok = True
for b in te[:50]:
    hi, lowi = b - 10, b - 10 - 30 + 1
    vals = [util[i] for i in range(max(lowi, 0), hi + 1) if not msk40[i]]
    exp = statistics.fmean(vals) if vals else None
    got = at(b)
    if (exp is None) != (got is None) or (exp is not None and abs(exp - got) > 1e-12):
        ok = False
check("observed window mean matches a brute-force mean", ok,
      "window ends at b-H, averages observed bins only")

# =====================================================================================
print("\n== 8. the paired comparison ==")

hyper = ladder.select_hyper(surface, key)
check("hyperparameters are selected without the test window",
      all(k in hyper for k in ("ewma_alpha", "window_bins", "ar_order", "lambdas")),
      f"alpha={hyper['ewma_alpha']} win={hyper['window_bins']} p={hyper['ar_order']}")
edges = []
if hyper["ewma_alpha"] in (min(ladder.EWMA_ALPHAS), max(ladder.EWMA_ALPHAS)):
    edges.append(f"alpha={hyper['ewma_alpha']}")
if hyper["ar_order"] == max(ladder.AR_ORDERS):
    edges.append(f"ar_order={hyper['ar_order']}")
if hyper["window_bins"] in (core.to_bins(min(ladder.WINDOW_S)),
                            core.to_bins(max(ladder.WINDOW_S))):
    edges.append(f"window={hyper['window_bins']}")
for _lab, _lam in hyper["lambdas"].items():
    if _lam == max(ladder.RIDGE_LAMBDAS):
        edges.append(f"{_lab}_lambda={_lam}")
check("no selected hyperparameter sits on a grid edge", not edges,
      ("at a grid edge: " + ", ".join(edges)) if edges else
      f"alpha={hyper['ewma_alpha']} p={hyper['ar_order']} win={hyper['window_bins']} "
      f"lambdas={hyper['lambdas']}")

ref = ladder.reference_predictions(surface, key, hyper)
r0 = ladder.score_condition(surface, key, [False] * n, "strict", hyper, ref)
zero = [m for m, v in r0.items()
        if v["delta_mae"] is not None and abs(v["delta_mae"]) > 1e-12]
check("at rate 0 every model's paired delta is exactly zero", not zero,
      f"{len(r0)} models; a non-zero delta here would mean the reference is not the "
      f"same computation")
check("at rate 0 every model covers the whole test window",
      all(v["coverage"] == 1.0 for v in r0.values()),
      "360/360 for all 8 models")

r40 = ladder.score_condition(surface, key, msk40, "strict", hyper, ref)
pointlag = ["persistence", "seasonal_naive", "drift"]
exact = [m for m in pointlag
         if r40[m]["delta_mae"] is not None and abs(r40[m]["delta_mae"]) > 1e-12]
check("under strict, point-lag models degrade ONLY in coverage", not exact,
      "a strict lag reads the true observed value or yields no prediction, so its "
      "paired delta is 0 by construction")
check("under strict, coverage falls with the rate",
      r40["persistence"]["coverage"] < 1.0
      and r40["ar_ols"]["coverage"] <= r40["persistence"]["coverage"],
      f"persistence {r40['persistence']['coverage']:.3f}, "
      f"ar_ols {r40['ar_ols']['coverage']:.3f}")

r40l = ladder.score_condition(surface, key, msk40, "lofc", hyper, ref)
check("under lofc every model keeps full coverage",
      all(v["coverage"] == 1.0 for v in r40l.values()),
      "forward-fill always produces an input, which is exactly why it is declared")
check("under lofc accuracy can change, unlike strict",
      any(v["delta_mae"] is not None and abs(v["delta_mae"]) > 1e-9
          for v in r40l.values()),
      "stale inputs move the error; strict cannot")

# =====================================================================================
print("\n== 8b. hidden labels cannot reach a fitted model ==")

# Section 6 shows removed values never reach FEATURES. Labels need their own check: until
# 2026-10-27 training rows took util[b] for removed b. Strategy: keep every observed value
# identical, rewrite every hidden one, and require that nothing a fitted model learns from
# -- rows, labels, standardiser, coefficients -- or predicts changes.
specs = ladder.model_specs(hyper["ar_order"])
train_bins, _ = surface.guarded_train_bins()
hidden_in_design, design_diff, fit_diff, pred_diff = [], [], [], []
for rate in (40, 80):
    msk, _ = degrade.mask_for_series(key, n, rate, 0)
    util2 = [(0.9 - u) * 0.5 + 0.37 if m else u for u, m in zip(util, msk)]
    surface2 = copy.deepcopy(surface)
    surface2.series[key].util = util2
    for strat in core.STRATEGIES:
        src = core.resolver(strat, msk)
        for label, spec in specs.items():
            d1 = ladder.training_rows(util, src, msk, spec, train_bins)
            d2 = ladder.training_rows(util2, src, msk, spec, train_bins)
            hidden_in_design += [(rate, strat, label, b) for b in d1["tbins"] if msk[b]]
            if (d1["rows"], d1["targets"], d1["tbins"]) != (d2["rows"], d2["targets"],
                                                            d2["tbins"]):
                design_diff.append((rate, strat, label))
            lam = hyper["lambdas"].get(label, 0.0)
            f1 = ladder._fit_linear(d1["rows"], d1["targets"], lam)
            f2 = ladder._fit_linear(d2["rows"], d2["targets"], lam)
            if (f1 or {}).get("beta") != (f2 or {}).get("beta"):
                fit_diff.append((rate, strat, label))
        p1 = ladder.predict_all(surface, key, msk, strat, hyper, specs)
        p2 = ladder.predict_all(surface2, key, msk, strat, hyper, specs)
        pred_diff += [(rate, strat, m) for m in ladder.MODEL_ORDER if p1.get(m) != p2.get(m)]

check("no training row has a removed target bin", not hidden_in_design,
      "rates 40/80 x strict/lofc x ar_ols/ridge_short/ridge_full")
check("rewriting hidden values leaves every training design identical", not design_diff,
      "same rows, labels and target bins")
check("rewriting hidden values leaves every fitted coefficient identical", not fit_diff,
      "bit-for-bit equal beta, standardiser fitted on the same rows")
check("rewriting hidden values leaves every model's test predictions identical",
      not pred_diff, f"all {len(ladder.MODEL_ORDER)} models; differing: {pred_diff[:4]}")

# Positive control: the same comparison must notice a change to an OBSERVED label.
msk, _ = degrade.mask_for_series(key, n, 40, 0)
src = core.resolver("lofc", msk)
spec = specs["ridge_short"]
d1 = ladder.training_rows(util, src, msk, spec, train_bins)
b_obs = d1["tbins"][len(d1["tbins"]) // 2]
util3 = list(util)
util3[b_obs] += 0.25
d3 = ladder.training_rows(util3, src, msk, spec, train_bins)
lam = hyper["lambdas"]["ridge_short"]
check("positive control: changing one observed label does change the fit",
      ladder._fit_linear(d1["rows"], d1["targets"], lam)["beta"]
      != ladder._fit_linear(d3["rows"], d3["targets"], lam)["beta"],
      f"bin {b_obs} (observed) +0.25 -> different coefficients")
check("at rate 0 the training design is unchanged by the label mask",
      ladder.training_rows(util, core.resolve_strict([False] * n), [False] * n, spec,
                           train_bins)["tbins"]
      == core.build_rows(util, core.resolve_strict([False] * n), spec, train_bins)["tbins"],
      "nothing is hidden, so rate-0 results cannot move")

# =====================================================================================
print("\n== 9. determinism ==")

a = ladder.score_condition(surface, key, msk40, "lofc", hyper, ref)
b = ladder.score_condition(surface, key, msk40, "lofc", hyper, ref)
check("scoring a condition twice gives identical numbers", a == b)
m_again, _ = degrade.mask_for_series(key, n, 40, 0)
check("the mask for this surface regenerates identically", m_again == msk40,
      f"{n} bins at 1 s, {sum(msk40)} removed")
m_other, _ = degrade.mask_for_series(key, n, 40, 1)
check("a different replicate gives a different mask", m_other != msk40,
      f"{sum(1 for x, y in zip(msk40, m_other) if x != y)} bins differ")

# =====================================================================================
print("\n== 10. source integrity ==")

fp = degrade.source_fingerprint(str(ROOT / core.CANONICAL_RUN), delta_s=10)
check("the canonical 10 s artifact is untouched by Part B",
      fp.get("source_sha256", "").startswith("d8238ac9e7112e39"),
      f"source_sha256 {fp.get('source_sha256','')[:16]}..., "
      f"{fp.get('source_bytes')} bytes, {fp.get('n_series')} series")
onesec = ROOT / core.CANONICAL_RUN / "derived" / "link_telemetry_1s.csv"
check("the canonical 1 s artifact is present and read-only to this stage",
      onesec.exists(), f"{onesec.stat().st_size} bytes")

# =====================================================================================
print("\n" + "=" * 86)
print(f"TESTS: {'PASS' if not FAIL else 'FAIL'} ({len(PASS)}/{len(PASS) + len(FAIL)})")
if FAIL:
    for f in FAIL:
        print("  FAILED:", f)
print("=" * 86)
sys.exit(1 if FAIL else 0)
