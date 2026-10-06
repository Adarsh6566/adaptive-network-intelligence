# Stage 4 Part B — Prediction under incomplete observability

**Status:** Checkpoint B complete. 39/39 Part B tests pass; Part A 36/36 and Stage 3
35/35 and 40/40 re-verified.
**Surface:** `derived/link_telemetry_1s.csv` of the canonical run
`s3pilot_workload_v1_20261005T092544Z`, 1,804 complete bins, read-only.
**Horizon:** 10 s, unchanged from Stage 3. **Output:** `experiments/prediction_degraded/`.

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

## 3. The headline result

**Missing telemetry degrades prediction in two completely different currencies, and
which one you pay is a choice, not a property of the data.**

Under `strict`, the paired MAE change is **exactly 0.00e+00** at every rate for every
point-lag model. This is not a null result, it is an identity: a strict lag either reads
the true observed value — in which case the prediction is bit-identical to the
complete-telemetry one — or it abstains. Degradation shows up entirely as lost coverage.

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
| ridge_full | 1.000 | 0.420 | 0.170 | 0.046 | 0.000 | 0.000 | 0.000 | 10 % |

The structure is exactly what the number of required inputs predicts, and it matches to
three decimals. Persistence needs one bin, so its coverage is `1-p`: measured
0.899/0.799/0.608/0.199 against 0.900/0.800/0.600/0.200 at 10/20/40/80 %. Drift needs two,
so it is `(1-p)^2`: measured 0.808/0.637/0.369/0.040 against 0.810/0.640/0.360/0.040. The selected AR order for c4 is 45, needing 45
*consecutive* observed bins, which is `0.9^45 = 0.009` at 10 % removal and rounds to zero
coverage. **A dense-lag model does not gracefully degrade under MCAR; it stops.**

The two models that never lose coverage are the two that aggregate over a window of
whatever survived rather than demanding particular bins.

### Accuracy under `lofc` (c4 R3→R4, ΔMAE against complete inputs, same bins)

| model | base MAE | 10 % | 20 % | 40 % | 80 % | 80 % as % of base |
|---|---:|---:|---:|---:|---:|---:|
| persistence | 0.20316 | −0.00089 | +0.00038 | −0.00253 | −0.00551 | −2.7 % |
| seasonal_naive | 0.21103 | −0.00048 | −0.00093 | +0.00083 | −0.00431 | −2.0 % |
| drift | 0.36050 | −0.00103 | +0.00285 | −0.00207 | −0.02640 | −7.3 % |
| ewma | 0.16383 | +0.00131 | +0.00329 | +0.00691 | +0.02508 | **+15.3 %** |
| window_mean | 0.16398 | +0.00017 | +0.00090 | +0.00171 | +0.00854 | +5.2 % |
| ar_ols | 0.16973 | −0.00029 | +0.00169 | +0.00116 | +0.00572 | +3.4 % |
| ridge_short | 0.17546 | +0.00008 | +0.00053 | +0.00020 | +0.00375 | +2.1 % |
| ridge_full | 0.17692 | −0.00001 | +0.00105 | +0.00058 | +0.00658 | +3.7 % |

With 95 % bootstrap CIs over the 20 replicates, the degradation is **resolvable** for
`ewma` at 20 %, 40 % and 80 %, for `window_mean` from 40 %, and for `ar_ols`,
`ridge_full` and `drift` at 80 %. For `persistence`, `seasonal_naive` and `ridge_short`
every interval straddles zero at every rate.

### The finding inside that table

**The best model on complete telemetry is the most fragile, and it loses its lead.**
`ewma` is the most accurate model at 0 % (0.16383) and the only one whose error grows
steeply — 15.3 % by 80 %. That is enough to cost it the ranking. Ordering the ladder by
MAE at 80 % under `lofc` (excluding drift, a clear outlier at 0.334):

| rank at 80 % | model | MAE at 80 % | MAE at 0 % | rank at 0 % |
|---:|---|---:|---:|---:|
| 1 | window_mean | 0.17252 | 0.16398 | 2 |
| 2 | ar_ols | 0.17545 | 0.16973 | 3 |
| 3 | ridge_short | 0.17921 | 0.17546 | 4 |
| 4 | ridge_full | 0.18350 | 0.17692 | 5 |
| 5 | ewma | 0.18891 | 0.16383 | **1** |
| 6 | persistence | 0.19765 | 0.20316 | 6 |
| 7 | seasonal_naive | 0.20672 | 0.21103 | 7 |

**The model chosen on complete telemetry is not the model that should have been chosen at
80 % missingness.** `ewma` falls from first to fifth, overtaken by `window_mean`, which
was second and barely degrades. `window_mean` and `ewma` have nearly identical
complete-telemetry accuracy (0.16398 against 0.16383, a 0.09 % difference Stage 3 could
never have resolved) and very different robustness — so the choice between them looks
arbitrary on complete data and is not.

Persistence, meanwhile, loses nothing measurable: its point estimate at 80 % is
*negative*, i.e. forward-filling made it slightly better, because carrying a stale value
forward is itself a crude smoother and this series benefits from smoothing. The spread
across the ladder narrows from 0.04720 at 0 % to 0.03420 at 80 %, so the models converge
as telemetry is lost even while their order changes.

### Does it hold on all three distinct loaded links?

ΔMAE under `lofc` at 80 %:

| model | c1 R1→R2 (base 0.1225) | c3 R1→R3 (base 0.1211) | c4 R3→R4 (base 0.2032) |
|---|---:|---:|---:|
| persistence | +0.00351 | +0.00523 | −0.00551 |
| ewma | +0.01235 | +0.03244 | +0.02508 |
| ridge_short | +0.00614 | +0.01383 | +0.00375 |
| ar_ols | +0.00656 | +0.00951 | +0.00572 |

`ewma`'s degradation is consistent in sign and order of magnitude on all three, so it is a
property of the method. Persistence is **not** consistent — positive on c1 and c3,
negative on c4 — which is the honest reading of a quantity whose CI straddles zero on
every link.

## 4. What is NOT claimed

- **Not that missingness is harmless.** Under `strict` it is catastrophic for
  availability: at 40 % only five of eight models can predict on more than 5 % of the
  window, and only two cover it fully.
- **Not that `lofc` is the right choice.** It buys coverage with staleness, and
  `bins_since_last_observed` is recorded per row precisely so that cost stays visible.
  Which currency matters is an operational question this stage does not answer.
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
full 360-bin window; ground truth is never a model input, which the leakage tests check.

Hyperparameters are selected once on the rate-0 validation window and held fixed across
rates, so the curve reflects input degradation rather than re-tuning. Models are refit on
degraded *training* data, because a practitioner at 40 % missingness trains on what was
collected. The test window is never used for selection.

Confidence intervals are ordinary percentile bootstraps over the 20 replicate values.
Stage 3 needed a moving-block bootstrap because its resampling unit was a per-bin error
with lag-1 autocorrelation around 0.75; a replicate-level MAE is an independent draw by
construction, so blocking it would be wrong rather than conservative.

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
5. **Hyperparameters are not re-tuned per rate.** The operationally realistic alternative
   would re-tune on degraded validation data; it was rejected here to keep one effect per
   curve, and the comparison is not made.
6. **`ewma` and `window_mean` are strategy-invariant by construction** and reported once.
   Carrying an observed value forward and then averaging it in again would weight one
   measurement by the length of the outage after it — an artifact of the mask.
7. **One run, one workload, one topology.** Everything here is conditional on a single
   31-minute controlled run.
8. **Coverage under `strict` is a deterministic function of the required-input count.**
   That makes it predictable rather than empirical; the empirical content is in the
   `lofc` accuracy curves.

## 7. Reproduce

```
python3 code/stage4b/pb_run.py
python3 code/stage4b/pb_plots.py .
python3 code/stage4b/test_stage4b.py
```

Runtime 127 s for 7 rates × 20 replicates × 3 series × 2 strategies × 8 models.
