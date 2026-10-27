# Stage 4 Part B — Prediction under incomplete observability

**Status:** Checkpoint B complete, **corrected 2026-10-27** (§8). 45/45 Part B tests pass;
Part A 36/36 and Stage 3 35/35 and 40/40 re-verified.
**Surface:** `derived/link_telemetry_1s.csv` of the canonical run
`s3pilot_workload_v1_20261005T092544Z`, 1,804 complete bins, read-only.
**Horizon:** 10 s, unchanged from Stage 3. **Output:** `experiments/prediction_degraded/`
(produced at commit `b8aeccf`). The superseded first run is preserved in
`experiments/prediction_degraded_v1_label_leak/`.

---

## 1. The question, and what it is not

Stage 3 asked how predictable this network is with complete telemetry. Part B asks how
much that prediction degrades when the network is held fixed and the telemetry available
to the predictor is progressively removed. The independent variable is observability
quality; the dependent variable is prediction reliability.

Nothing about the network changed. Same canonical run, same packet captures, same
workload, same 10-second horizon. Only the telemetry resolution (Decision 3) and the
missingness rate differ. See `part-b-design-decisions.md` for why the surface is 1 s.

## 2. Two strategies, because "no imputation" and "use persistence" collide

Part A recorded the collision and deferred it: persistence under missingness *is*
forward-fill. Part B resolves it by promoting the missingness-handling strategy to an
explicit experimental factor rather than choosing one silently.

| | what it does | what it costs |
|---|---|---|
| `strict` | predicts only when every required input was actually observed | coverage |
| `lofc` | last observation carried forward, staleness recorded | accuracy |

Both are index maps, `src[i] -> the index actually read, or None`, and both satisfy
`src[i] <= i`. Causality is therefore a property of the map and not of each model's good
behaviour — no model, however it is written, can read past its forecast origin.

Fitted models are trained only on what was collected: a training row needs observed
inputs **and** an observed target. Neither strategy forward-fills a label.

## 3. The headline result

**Missing telemetry degrades prediction in two different currencies, and which one you
pay is a choice, not a property of the data. Under forward-fill, the models that are
fitted to training data are the most fragile, and window-averaging over what survived is
the most robust.**

Under `strict`, the paired MAE change is **exactly 0.00e+00** at every rate for every
point-lag model (persistence, seasonal_naive, drift). This is not a null result, it is an
identity: a strict lag either reads the true observed value — in which case the prediction
is bit-identical to the complete-telemetry one — or it abstains. For those models
degradation shows up entirely as lost coverage. Fitted models are different: they are
refit on fewer, degraded rows, so on the few bins they still cover their error grows
sharply (c4: `ridge_short` +0.041 at 20 % and +0.248 at 40 %; `ridge_full` +0.030 at
10 % and +0.149 at 20 %).

Under `lofc`, coverage stays at 1.000 everywhere and the error moves instead.

### Coverage under `strict` (c4 R3→R4, fraction of the 360-bin test window)

| model | 0 % | 10 % | 20 % | 30 % | 40 % | 60 % | 80 % | first < 0.5 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| persistence | 1.000 | 0.899 | 0.799 | 0.690 | 0.608 | 0.394 | 0.199 | 60 % |
| seasonal_naive | 1.000 | 0.896 | 0.804 | 0.697 | 0.604 | 0.390 | 0.195 | 60 % |
| drift | 1.000 | 0.808 | 0.637 | 0.476 | 0.369 | 0.150 | 0.040 | 30 % |
| ewma | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | never |
| window_mean | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 0.999 | never |
| ar_ols | 1.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 10 % |
| ridge_short | 1.000 | 0.521 | 0.260 | 0.106 | 0.046 | 0.000 | 0.000 | 20 % |
| ridge_full | 1.000 | 0.420 | 0.170 | 0.032 | 0.000 | 0.000 | 0.000 | 10 % |

The structure is what the number of required inputs predicts. Persistence needs one bin,
so its coverage is `1-p`: measured 0.899/0.799/0.608/0.199 against 0.900/0.800/0.600/0.200
at 10/20/40/80 %. Drift needs two, so it is `(1-p)^2`: measured 0.808/0.637/0.369/0.040
against 0.810/0.640/0.360/0.040. The selected AR order for c4 is 45, needing 45
*consecutive* observed bins, which is `0.9^45 = 0.009` at 10 % removal and rounds to zero
coverage. **A dense-lag model does not gracefully degrade under MCAR; it stops.** For the
fitted models coverage also depends on whether enough complete training rows remain to fit
at all; at 30 % that removes some `ridge_full` replicates (0.032, against 0.046 in the
superseded run).

The two models that never lose coverage are the two that aggregate over a window of
whatever survived rather than demanding particular bins.

### Accuracy under `lofc` (c4 R3→R4, ΔMAE against complete inputs, same bins)

| model | base MAE | 10 % | 20 % | 40 % | 80 % | 80 % as % of base |
|---|---:|---:|---:|---:|---:|---:|
| persistence | 0.20316 | −0.00089 | +0.00038 | −0.00253 | −0.00551 | −2.7 % |
| seasonal_naive | 0.21103 | −0.00048 | −0.00093 | +0.00083 | −0.00431 | −2.0 % |
| drift | 0.36050 | −0.00103 | +0.00285 | −0.00207 | −0.02640 | −7.3 % |
| ewma | 0.16383 | +0.00131 | +0.00329 | +0.00691 | +0.02508 | +15.3 % |
| window_mean | 0.16398 | +0.00017 | +0.00090 | +0.00171 | +0.00854 | +5.2 % |
| ar_ols | 0.16973 | +0.00039 | +0.00307 | +0.00324 | +0.02412 | +14.2 % |
| ridge_short | 0.17546 | +0.00073 | +0.00228 | +0.00546 | +0.04790 | **+27.3 %** |
| ridge_full | 0.17692 | +0.00201 | +0.00447 | +0.01315 | +0.10066 | **+56.9 %** |

With 95 % bootstrap CIs over the 20 replicates, the degradation is **resolvable** (CI
above zero) for `ewma`, `ridge_short` and `ridge_full` at every rate from 10 %, for
`ar_ols` from 20 %, and for `window_mean` from 40 %. Two intervals lie entirely *below*
zero — `seasonal_naive` at 60 % and `drift` at 80 % — i.e. forward-filling made those
predictions slightly better. Every `persistence` interval straddles zero.

### The finding inside that table

**The fitted models are the most fragile under forward-fill, and the gap is large enough
to reorder the ladder.** Ordering by MAE at 80 % under `lofc` (excluding drift, a clear
outlier at 0.334):

| rank at 80 % | model | MAE at 80 % | MAE at 0 % | rank at 0 % |
|---:|---|---:|---:|---:|
| 1 | window_mean | 0.17256 | 0.16398 | 2 |
| 2 | ewma | 0.18891 | 0.16383 | 1 |
| 3 | ar_ols | 0.19384 | 0.16973 | 3 |
| 4 | persistence | 0.19765 | 0.20316 | 6 |
| 5 | seasonal_naive | 0.20672 | 0.21103 | 7 |
| 6 | ridge_short | 0.22335 | 0.17546 | 4 |
| 7 | ridge_full | 0.27759 | 0.17692 | 5 |

At 80 % both ridge models fall **below persistence**. A fitted model trained on a series
that is 80 % forward-filled learns coefficients for inputs that are mostly stale copies,
from far fewer labelled rows, and then predicts from inputs that are stale in the same way.

`ewma` still loses its lead, to `window_mean`, which was second and barely degrades. The
two have nearly identical complete-telemetry accuracy (0.16383 against 0.16398, a 0.09 %
difference Stage 3 could never have resolved) and different robustness (+15.3 % against
+5.2 %), so the choice between them looks arbitrary on complete data and is not.

The spread across the ladder **widens** from 0.04720 at 0 % to 0.10502 at 80 %: under
missingness the choice of model matters more, not less.

Persistence loses nothing measurable: its point estimate at 80 % is slightly negative,
because carrying a stale value forward is itself a crude smoother and this series
benefits from smoothing.

### Does it hold on all three distinct loaded links?

ΔMAE under `lofc` at 80 % (in brackets: as % of that model's complete-input MAE; † = 95 % CI
excludes zero):

| model | c1 R1→R2 | c3 R1→R3 | c4 R3→R4 |
|---|---:|---:|---:|
| persistence | +0.00351 (+2.9 %) | +0.00523 (+4.3 %) | −0.00551 (−2.7 %) |
| window_mean | +0.00841 (+7.9 %) † | +0.00341 (+3.0 %) † | +0.00854 (+5.2 %) † |
| ewma | +0.01235 (+12.3 %) † | +0.03244 (+27.9 %) † | +0.02508 (+15.3 %) † |
| ar_ols | +0.01355 (+13.5 %) † | +0.04743 (+38.3 %) † | +0.02412 (+14.2 %) † |
| ridge_full | +0.01919 (+19.7 %) † | +0.03125 (+20.6 %) † | +0.10066 (+56.9 %) † |
| ridge_short | +0.08621 (+82.8 %) † | +0.07797 (+61.1 %) † | +0.04790 (+27.3 %) † |

| link | best at 0 % | best at 80 % | most fragile (largest ΔMAE) |
|---|---|---|---|
| c1 | ridge_full | ewma | ridge_short |
| c3 | window_mean | window_mean | ridge_short |
| c4 | ewma | window_mean | ridge_full |

What holds on all three links: every model that aggregates or fits degrades resolvably;
the most fragile model is a fitted ridge model on every link; `ridge_short` ends below
persistence on every link; `window_mean` is the least-degraded non-naive model on every
link. What does **not** hold: which model is best at 80 % (ewma on c1, window_mean on c3
and c4), and whether the complete-data winner loses its lead (it does on c1 and c4, not
on c3). Persistence is not consistent in sign — positive on c1 and c3, negative on c4 —
which is the honest reading of a quantity whose CI straddles zero on every link.

## 4. What is NOT claimed

- **Not that missingness is harmless.** Under `strict` it is catastrophic for
  availability: at 40 % only five of eight models can predict on more than 5 % of the
  window, and only two cover it fully.
- **Not that `lofc` is the right choice.** It buys coverage with staleness, and
  `bins_since_last_observed` is recorded per row precisely so that cost stays visible.
  Which currency matters is an operational question this stage does not answer.
- **Not that fitted models are inherently fragile.** These are linear models with
  hyperparameters fixed at their complete-data values and no mask or staleness input;
  per-rate re-tuning or mask-aware features might change the picture, and neither is
  tested.
- **Not a drift, adaptation or MNAR result.** None of those is implemented.
- **Not a claim about real Internet traffic.** This is a controlled synthetic workload
  with realistic traffic characteristics.

## 5. Method, briefly

Splits preserve Stage 3's wall-clock periods: TRAIN [0, 1080) s, VAL [1080, 1440) s,
TEST [1440, 1800) s, i.e. 1080/360/360 bins at Δ = 1 s against 108/36/36 at Δ = 10 s. The
event at bin 903 sits in the training period, as in Stage 3, with a ±30 s guard removing
61 training targets.

Every degradation number is a **paired** comparison of one model against itself:
`ΔMAE = MAE(condition) − MAE(complete inputs)`, over the same covered bins. This matters
because coverage shrinks with the rate, so comparing each condition's own MAE across
rates would compare different evaluation sets and confuse "worse predictions" with
"different surviving bins". Predictions are scored against canonical ground truth on the
full 360-bin window; ground truth is never a model input, and a removed value is never a
model input or a training label, which the leakage tests (§6 and §8b of
`test_stage4b.py`) check.

Hyperparameters are selected once on the rate-0 validation window and held fixed across
rates, so the curve reflects input degradation rather than re-tuning. Models are refit on
degraded training data — degraded inputs **and** only the labels that were observed —
because a practitioner at 40 % missingness trains on what was collected. The test window
is never used for selection.

Confidence intervals are ordinary percentile bootstraps over the 20 replicate values.
Stage 3 needed a moving-block bootstrap because its resampling unit was a per-bin error
with lag-1 autocorrelation around 0.75; a replicate-level MAE is an independent draw by
construction, so blocking it would be wrong rather than conservative. They describe mask
randomness only — one workload realisation, no correction for the many comparisons made.

## 6. Limitations

1. **MCAR only.** The easiest case. Real collectors fail when load is highest, which is
   MNAR, and nothing here speaks to it.
2. **Three distinct loaded series.** c1 ≡ c2 (r = 1.0000), four reverse directions near
   0.005 utilization, four idle.
3. **The 1 s surface is noisier than the 10 s one.** Stage 3's measured lag-1 ACF of
   0.73–0.78 describes 10 s bins and is not carried over; absolute MAEs here are not
   comparable to Stage 3's.
4. **`ar_ols` order selection for c3 chose 90, the top of the grid.** The grid was widened
   twice to clear earlier edges, and this one remains unresolved: AR(90) on 1,019 training
   rows is already borderline, so widening further trades one problem for another. c1 (20)
   and c4 (45) are interior.
5. **Hyperparameters are not re-tuned per rate**, and they are selected on *complete*
   validation data that a degraded practitioner would not have. Re-tuning on degraded
   validation data was rejected to keep one effect per curve; the comparison is not made,
   and it is the first thing to test before calling the fitted models' fragility general.
   **Tested since** in a separate follow-up (`retuning-under-missingness.md`): with
   hyperparameters re-selected per condition from that condition's observed data, a
   fitted model (`ridge_full`) is still the most fragile on every link, but the worst
   case falls from +57–83 % to +14–25 %, and `ridge_short` no longer ends below
   persistence anywhere. The magnitudes in §3 are specific to complete-data tuning.
6. **`ewma` and `window_mean` are strategy-invariant by construction** and reported once.
   Carrying an observed value forward and then averaging it in again would weight one
   measurement by the length of the outage after it — an artifact of the mask.
7. **One run, one workload, one topology.** Everything here is conditional on a single
   31-minute controlled run.
8. **Coverage under `strict` is largely a deterministic function of the required-input
   count.** That makes it predictable rather than empirical; the empirical content is in
   the `lofc` accuracy curves.
9. **No multiple-comparison control.** Roughly 300 per-condition intervals are reported;
   individual borderline intervals should not be read as findings on their own.

## 7. Reproduce

```
python3 code/stage4b/pb_run.py
python3 code/stage4b/pb_plots.py .
python3 code/stage4b/test_stage4b.py
```

Runtime about 85 s for 7 rates × 20 replicates × 3 series × 2 strategies × 8 models.
The output is deterministic: re-running reproduces `results_aggregated.csv` and
`results_raw.csv` byte for byte.

## 8. Correction (2026-10-27)

The first version of these results (2026-10-06, preserved in
`experiments/prediction_degraded_v1_label_leak/`) trained the fitted models on labels
taken from the complete series, including bins the mask had removed. Their inputs were
degraded; their labels were not. At 80 % missingness about 80 % of training labels were
values the collector never delivered. Found by the final research-readiness audit, fixed
in commit `b8aeccf`, and guarded by regression tests that rewrite every hidden value and
require the training design, fitted coefficients and all predictions to stay bit-identical.

**Unchanged by the fix:** every result for persistence, seasonal_naive, drift, ewma and
window_mean; every rate-0 result; the selected hyperparameters; all point-lag coverage.

**Changed:** `ar_ols`, `ridge_short` and `ridge_full` at every rate above 0. Under `lofc`
at 80 % on c4 their ΔMAE went from +0.00572 / +0.00375 / +0.00658 to
+0.02412 / +0.04790 / +0.10066.

**Withdrawn claims.** The first version's headline — "the best model on complete telemetry
is the most fragile", with `ewma` falling from first to fifth on c4 — was produced by the
leak: it held only because the fitted models looked far more robust than they are. With
the fix, `ewma` falls from first to second, the most fragile model on every link is a
fitted ridge model, and the ladder's spread widens under missingness rather than
narrowing. The first version also misstated two details independently of the leak:
`window_mean` at 80 % was 0.17256, not 0.17252, and its list of resolvable degradations
omitted several intervals that excluded zero.
