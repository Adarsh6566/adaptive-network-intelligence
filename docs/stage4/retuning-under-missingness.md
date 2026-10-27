# Stage 4 Part B follow-up — Is fitted-model fragility a tuning artifact?

**Date:** 2026-10-27. **Status:** complete; a separate experiment, not a change to Part B.
**Protocol:** fixed in `code/stage4b/pb_retune.py` and committed (`c4921e3`) **before the
first run**. **Evidence:** `experiments/prediction_degraded_retuned/`.
**Tests:** `code/stage4b/test_retune.py` 8/8.
**Compared against:** the corrected Part B results in `experiments/prediction_degraded/`
(`prediction-under-missingness.md`), which are read-only here and unchanged.

---

## 1. Question

Corrected Part B concludes that under forward-fill (`lofc`) the fitted models are the most
fragile: at 80 % MCAR the worst ridge model on each link has 57–83 % higher error than with
complete inputs, and `ridge_short` ends below persistence on every link. Part B selects
every hyperparameter once, on the **complete** rate-0 validation window, and reuses it at
every rate (its limitation 5). A practitioner facing missing telemetry would not have that
complete window, and a hyperparameter chosen on complete data may simply be wrong for
degraded inputs.

**Does the fragility persist when hyperparameters are selected for each missingness
condition, using only what that condition observed?**

## 2. Protocol

Everything is identical to Part B — canonical run, 1 s surface, 10 s horizon, splits, the
event guard, masks (`degrade.mask_for_series`, same seeds), rates 0–80 %, 20 replicates,
three series, two strategies, eight models, the grids, test scoring and the complete-input
reference — except where the hyperparameters come from.

| | fixed (Part B) | retuned (this follow-up) |
|---|---|---|
| selected | once per series | once per (series, rate, replicate, strategy): 723 selections of five models each |
| selection data | complete rate-0 validation window | the condition's own data: see below |
| tuned models | ewma (α), window_mean (width), ar_ols (order), ridge_short and ridge_full (λ) | the same five, same grids |
| test window | never read | never read |
| final fit | training window only | training window only |

**What retuned selection may read.** Candidates are fit on the training window
[0, 1080) s with degraded inputs (the condition's strategy map) and **observed labels only**
(`pb_ladder.training_rows`). They are scored on the validation window [1080, 1440) s with
degraded inputs, against validation targets that were **observed under the same mask**. A
removed validation bin is neither an input nor a score. At 80 % about 72 of the 360
validation bins remain.

**Rules fixed before running.**
- A candidate is valid only with predictions on ≥ 20 observed validation bins. Ties go to
  the earlier grid entry, as in Part B.
- No valid candidate → the model is **unselectable** for that condition and predicts
  nothing. There is no fallback to the complete-data choice, which uses information the
  condition does not have.
- The fixed configuration is recomputed on the same masks and must reproduce the committed
  Part B results before anything is written: **5,784 / 5,784 rows matched exactly**.
- At rate 0 nothing is hidden, so the two configurations must coincide: **24 / 24 rows
  identical**.

**Decision rule** for "under forward-fill the fitted models are the most fragile", read on
`lofc` at 80 %, retuned configuration:
- **SUPPORTS** if on every link the largest ΔMAE belongs to a fitted model, and on at
  least two links some ridge model has higher MAE than persistence;
- **WEAKENS** if on at least two links the largest ΔMAE belongs to a non-fitted model, or
  on no link does any ridge model have higher MAE than persistence;
- **UNRESOLVED** otherwise.

**Tests** (`test_retune.py`). Rate-0 masked selection equals Part B's selection.
Rewriting every test-window value, or every removed value, leaves every selection
unchanged. A positive control shows that changing observed validation values *can* change
a selection, so those two checks are not vacuous. The minimum-validation rule holds, with
no fallback. Scoring is identical to `pb_ladder.score_condition`.

## 3. Result

**Pre-declared verdict: SUPPORTS — but only through `ridge_full`, and with much smaller
magnitudes than Part B reports. Much of the fragility Part B attributes to the fitted
models comes from the fixed, complete-data hyperparameters.**

### ΔMAE at 80 % missingness, `lofc` (as % of each model's complete-input MAE)

Paired column: retuned minus fixed MAE on the same covered test bins, mean over 20
replicates with a 95 % bootstrap interval. Negative means retuning helped; † means the
interval excludes zero.

| link | model | fixed | retuned | retuned − fixed |
|---|---|---:|---:|---:|
| c1 | ewma | +12.3 % | +6.0 % | −0.0064 [−0.0084, −0.0042] † |
| | window_mean | +7.9 % | +2.0 % | −0.0063 [−0.0087, −0.0039] † |
| | ar_ols | +13.5 % | +12.6 % | −0.0008 [−0.0021, +0.0002] |
| | ridge_short | **+82.8 %** | +5.6 % | **−0.0804 [−0.0847, −0.0754] †** |
| | ridge_full | +19.7 % | **+25.2 %** | +0.0054 [−0.0007, +0.0115] |
| c3 | ewma | +27.9 % | +11.6 % | −0.0190 [−0.0258, −0.0121] † |
| | window_mean | +3.0 % | +10.3 % | +0.0085 [+0.0037, +0.0139] † |
| | ar_ols | +38.3 % | +15.8 % | −0.0278 [−0.0370, −0.0177] † |
| | ridge_short | **+61.1 %** | +8.0 % | **−0.0677 [−0.0733, −0.0618] †** |
| | ridge_full | +20.6 % | **+14.2 %** | −0.0097 [−0.0281, +0.0054] |
| c4 | ewma | +15.3 % | +5.8 % | −0.0157 [−0.0188, −0.0123] † |
| | window_mean | +5.2 % | +11.0 % | +0.0098 [+0.0056, +0.0141] † |
| | ar_ols | +14.2 % | +8.2 % | −0.0102 [−0.0141, −0.0064] † |
| | ridge_short | +27.3 % | +3.0 % | **−0.0427 [−0.0494, −0.0350] †** |
| | ridge_full | **+56.9 %** | **+19.4 %** | **−0.0663 [−0.0852, −0.0466] †** |

Persistence, seasonal_naive and drift have no hyperparameters and are identical under
both configurations. Persistence's ΔMAE is +2.9 % (c1), +4.3 % (c3) and −2.7 % (c4), with
the interval straddling zero on every link.

### What the decision rule saw

| link | most fragile, retuned (ΔMAE) | ridge model worse than persistence at 80 % |
|---|---|---|
| c1 | ridge_full (+0.0246) | none |
| c3 | ridge_full (+0.0215) | ridge_short, ridge_full |
| c4 | ridge_full (+0.0343) | ridge_full |

The largest ΔMAE belongs to a fitted model on all three links, and a ridge model is below
persistence on two of them, so the rule returns SUPPORTS. Measured as a percentage of the
complete-input MAE instead, the most fragile model on c3 becomes `ar_ols` (+15.8 %) rather
than `ridge_full` (+14.2 %). That is still a fitted model, so the verdict does not depend
on the choice of scale.

### Ranking at 80 %, `lofc`, by MAE

| link | fixed | retuned |
|---|---|---|
| c1 | ewma, ar_ols, window_mean, ridge_full, persistence, seasonal_naive, ridge_short, drift | ewma, window_mean, ridge_short, ar_ols, ridge_full, persistence, seasonal_naive, drift |
| c3 | window_mean, persistence, ewma, seasonal_naive, ar_ols, ridge_full, drift, ridge_short | persistence, window_mean, ewma, ridge_short, ar_ols, seasonal_naive, ridge_full, drift |
| c4 | window_mean, ewma, ar_ols, persistence, seasonal_naive, ridge_short, ridge_full, drift | ewma, ridge_short, window_mean, ar_ols, persistence, seasonal_naive, ridge_full, drift |

### What changes, claim by claim

| Part B claim (corrected, fixed hyperparameters) | Under per-condition re-tuning |
|---|---|
| The most fragile model on every link is a ridge model | **Holds**, now always `ridge_full` (c1 +25 %, c3 +14 %, c4 +19 %) |
| Worst ridge model +57–83 % | **Does not hold**: +14–25 % |
| `ridge_short` ends below persistence on all three links | **Does not hold**: `ridge_short` is above persistence on every link (3rd, 4th, 2nd) |
| Both ridge models below persistence on c4 | **Partly**: only `ridge_full` |
| `window_mean` is the least-degraded non-naive model everywhere | **Does not hold**: retuning makes it resolvably worse on c3 and c4, where the least-degraded non-naive model becomes `ridge_short` (c3 +8.0 %, c4 +3.0 %) |
| `ewma` loses its lead to `window_mean` on c4 | **Does not hold**: `ewma` is 1st at 80 % on c1 and c4 |

### Why `ridge_short` changes so much

Part B's complete-data selection gave `ridge_short` λ = 100 on all three links. Retuned at
80 %, it picks λ = 10 in 12, 17 and 12 of 20 replicates (c1, c3, c4), with smaller values
in most of the rest. A heavily regularised model that was right for complete inputs is
wrong for forward-filled ones. `ar_ols` similarly moves to much shorter orders: c4 fixed
45 → retuned mostly 6 or 20; c3 fixed 90 → mostly 3–20. `ewma` moves from α = 0.05 to
α = 0.1–0.3, reacting faster when observations are sparse.

### Across rates

Under `lofc`, retuning reduces `ridge_short`'s MAE resolvably from 20 % upward on c1 and
c4, and from 60 % on c3. For `ridge_full`, the gain is resolvable only on c4 at 60–80 % and
on c3 at 10–60 %; on c1 retuning is *worse* at 30 % and 60 %. `window_mean` is resolvably
worse after retuning at every rate from 20 % on c3 and c4, and better at every rate on c1.

### Under `strict`

Retuning lets `ar_ols` predict at all on c4 (coverage 0.000 → 0.391 at 10 %, 0.224 at
40 %), because it can pick short orders that need fewer consecutive observed bins. At 60 %
and above, the fitted models are unselectable in every replicate: too few validation rows
survive to score a candidate. `ridge_full` is unselectable in 19 of 20 replicates already
at 30 %.

## 4. Interpretation

- **Supported, narrowly.** Even with per-condition tuning, the model whose error grows
  most at 80 % forward-filled missingness is a fitted model on every link, and `ridge_full`
  is worse than persistence on c3 and c4. The qualitative ordering — the richest fitted
  model is the most fragile — survives.
- **Weakened in size and scope.** Part B's magnitudes, and its `ridge_short` and
  `window_mean` statements, depend on hyperparameters chosen with complete data. Retuning
  cuts the worst-case degradation by more than half and removes `ridge_short` from the
  fragile group entirely.
- **Retuning is not free.** With about 72 observed validation bins at 80 %, selection is
  noisy. It makes `window_mean` resolvably worse on two links and `ridge_full` slightly
  worse on c1. Under `strict` it often cannot select at all. Which configuration a
  practitioner should use is not settled by this experiment.

## 5. Limitations

1. **One workload realisation, one topology, three distinct series**, as in Part B. The
   intervals describe mask randomness only.
2. **Selection data is small.** At 80 % about 72 validation bins remain, and fewer under
   `strict`. The ≥ 20-bin threshold is a protocol choice made before running, not an
   optimised value.
3. **Validation and test are contiguous 6-minute windows.** Selection quality depends on
   how representative the validation window is of the test window. Not tested.
4. **No refit on train + validation** after selection, matching Part B.
5. **Same grids as Part B.** Selected values at the grid edge were not chased: `ridge_full`
   λ = 0.001 appears in some replicates.
6. **No multiple-comparison control** across the many paired intervals. Individual
   borderline intervals should not be read on their own.
7. **MCAR only.** Nothing here speaks to load-dependent (MNAR) missingness.

## 6. Reproduce

```
python3 code/stage4b/test_retune.py
python3 code/stage4b/pb_retune.py          # about 70 s with 6 workers
```

`pb_retune.py` refuses to write into a non-empty output directory, so the committed
evidence cannot be overwritten by a re-run.
