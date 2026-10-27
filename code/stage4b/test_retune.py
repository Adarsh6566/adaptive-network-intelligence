"""Checks for the per-condition re-tuning follow-up (pb_retune.py). Stdlib only.

The selection procedure is only legitimate if it uses nothing the condition did not
observe and never touches the test window. Both are checked by rewriting exactly the
values it must not read and requiring an identical selection.
"""

import copy
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "prediction"))
sys.path.insert(0, str(HERE.parent / "observability"))

import degrade                                                      # noqa: E402

import pb_core as core                                              # noqa: E402
import pb_ladder as ladder                                          # noqa: E402
import pb_retune as rt                                              # noqa: E402

ROOT = HERE.parent.parent
PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(f"  [{'PASS' if cond else 'FAIL'}] {name:<70} {detail}")


def chosen(sel):
    return (sel["ewma_alpha"], sel["window_bins"], sel["ar_order"],
            tuple(sorted(sel["lambdas"].items())))


surface = core.load_surface(ROOT, delta_s=1)
key = "c4 R3->R4"
util = surface.series[key].util
n = len(util)

# =====================================================================================
print("\n== 1. at rate 0 the masked selection is Part B's selection ==")
t = time.time()
base = ladder.select_hyper(surface, key)
sel0 = rt.select_hyper_masked(surface, key, [False] * n, "strict")
check("rate-0 masked selection equals the canonical complete-data selection",
      (base["ewma_alpha"], base["window_bins"], base["ar_order"],
       tuple(sorted(base["lambdas"].items()))) == chosen(sel0),
      f"{chosen(sel0)} ({time.time() - t:.1f}s for both)")

# =====================================================================================
print("\n== 2. selection reads neither the test window nor a removed value ==")
diff_test, diff_hidden = [], []
for rate in (40, 80):
    msk, _ = degrade.mask_for_series(key, n, rate, 0)
    s_test = copy.deepcopy(surface)
    s_test.series[key].util = [0.5 if b >= surface.test_bins[0] else u
                               for b, u in enumerate(util)]
    s_hid = copy.deepcopy(surface)
    s_hid.series[key].util = [(0.9 - u) * 0.5 + 0.37 if m else u for u, m in zip(util, msk)]
    for strat in core.STRATEGIES:
        ref = rt.select_hyper_masked(surface, key, msk, strat)
        if chosen(rt.select_hyper_masked(s_test, key, msk, strat)) != chosen(ref):
            diff_test.append((rate, strat))
        if chosen(rt.select_hyper_masked(s_hid, key, msk, strat)) != chosen(ref):
            diff_hidden.append((rate, strat))
check("rewriting every test-window value leaves every selection unchanged",
      not diff_test, "rates 40/80 x strict/lofc")
check("rewriting every removed value leaves every selection unchanged",
      not diff_hidden, "observed training and validation values identical")

# Positive control: the selection must be able to respond to observed validation data.
msk, _ = degrade.mask_for_series(key, n, 40, 0)
ref = rt.select_hyper_masked(surface, key, msk, "lofc")
s_val = copy.deepcopy(surface)
s_val.series[key].util = [u + (0.3 if (surface.val_bins[0] <= b <= surface.val_bins[-1]
                                       and not m and b % 2) else 0.0)
                          for b, (u, m) in enumerate(zip(util, msk))]
check("positive control: altering observed validation values can change a selection",
      chosen(rt.select_hyper_masked(s_val, key, msk, "lofc")) != chosen(ref),
      "so the two checks above are not vacuous")

# =====================================================================================
print("\n== 3. the minimum-validation rule ==")
sparse = [True] * n
for b in list(surface.guarded_train_bins()[0]) + surface.test_bins:
    sparse[b] = False
for b in surface.val_bins[:rt.MIN_VAL_SCORED - 1]:
    sparse[b] = False
sel_s = rt.select_hyper_masked(surface, key, sparse, "lofc")
check(f"fewer than {rt.MIN_VAL_SCORED} observed validation bins makes every model "
      f"unselectable", set(rt.unselectable(sel_s)) == set(rt.TUNED),
      f"{sel_s['n_val_observed']} observed; unselectable {rt.unselectable(sel_s)}")
p = rt.tuned_preds(surface, key, sparse, "lofc", base, sel_s)
check("an unselectable model makes no test predictions",
      all(not p[m] for m in rt.TUNED), "no fallback to the complete-data choice")
check("models without hyperparameters are unaffected by the rule",
      all(p[m] for m in ("persistence", "seasonal_naive", "drift")), "")

# =====================================================================================
print("\n== 4. scoring is Part B's scoring ==")
refp = ladder.reference_predictions(surface, key, base)
want = ladder.score_condition(surface, key, msk, "lofc", base, refp)
got = rt.score(util, surface.test_bins,
               ladder.predict_all(surface, key, msk, "lofc", base,
                                  ladder.model_specs(base["ar_order"])), refp)
check("rt.score reproduces pb_ladder.score_condition exactly",
      all(want[m][k] == got[m][k] for m in ladder.MODEL_ORDER
          for k in ("n_pred", "coverage", "mae", "mae_ref", "delta_mae")),
      "n_pred, coverage, mae, mae_ref, delta_mae for all 8 models")

# =====================================================================================
print("\n" + "=" * 86)
print(f"TESTS: {'PASS' if not FAIL else 'FAIL'} ({len(PASS)}/{len(PASS) + len(FAIL)})")
if FAIL:
    for f in FAIL:
        print("  FAILED:", f)
print("=" * 86)
sys.exit(1 if FAIL else 0)
