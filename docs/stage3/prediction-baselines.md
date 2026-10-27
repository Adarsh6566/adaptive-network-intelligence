# Stage 3 Part B — Prediction Baselines

**Status:** Checkpoint B complete. 75/75 tests pass.
**Canonical dataset:** `experiments/runs/s3pilot_workload_v1_20261005T092544Z`
**Headline finding:** on this workload, at a one-step 10-second horizon, **no model in
the ladder beats persistence by a margin the dataset can resolve.**

---

## 1. Prediction objective

Establish how predictable directed core-link utilization is one step ahead, under
complete observability and a single network regime, before any missing telemetry,
behavioural drift or adaptive machinery is introduced. The result is intended as the
reference point that later observability-degradation and drift experiments are measured
against, so its value lies in being trustworthy rather than in being impressive.

## 2. Target definition

    u_link(b)   given observations at indices <= b - H

`u` is `pcap_utilization_total` from the canonical derived telemetry: the physical link
load including probe ICMP and ARP, which is the quantity the kernel counter also sees
and which the two observers agree on to 0.0055 %. Control traffic is 8.5e-05 to
1.67e-04 of bytes on the loaded links, so the choice of `_total` over `_workload`
changes the target negligibly while keeping it a physical quantity rather than a
derived subset.

Supervised rows are indexed by their **target** bin `b`, not by the forecast origin
`t = b - H`. That makes the forbidden region a single comparison, `index < b`, which is
asserted for every feature of every row and re-checked independently by corrupting the
future and requiring the features not to move.

## 3. Forecast horizon

**H = 1 bin = 10 s.** One horizon only. Longer horizons shift every lag by H and are a
later change.

## 4. Dataset

| | |
|---|---|
| Source | `s3pilot_workload_v1_20261005T092544Z` (30/30 validation PASS, clock skew −7 µs) |
| Bin width | 10 s |
| Complete bins | **180** (1800 s); the final short bin of each series is excluded |
| Directed series | 12 |
| Missing cells | **0** — the loader raises rather than imputing or dropping |
| Master seed | 20261003 |

The twelve series are **not twelve comparable targets**:

| class | n | series | mean util | sd |
|---|---|---|---:|---:|
| loaded | 4 | c1 R1→R2, c2 R2→R4, c3 R1→R3, c4 R3→R4 | 0.416–0.470 | 0.123–0.181 |
| reverse | 4 | the acknowledgement directions | 0.004–0.006 | ~0.001 |
| idle | 4 | c5 ×2, c6 ×2 | 0 in 177/180 bins, max 2.8e-06 | ~0 |

c5/c6 carry a single ~70-byte frame in three bins each — ARP; nothing routes over them
under `primary_r2`. The classification threshold is `Series.IDLE_MAX_UTIL = 1e-4`,
chosen because the idle and reverse groups are separated by three orders of magnitude
and 1e-4 sits in the gap. An earlier version used exact equality and wrongly called
c5/c6 "loaded" because three stray frames made max ≠ min.

**c1 ≡ c2.** They are consecutive hops of one path, so every packet counted on c1 is
counted again on c2 and their measured correlation is 1.0000. Their model results agree
to four decimal places. That is routing, not a finding.

## 5. Chronological split

```
train [  0, 108)  108 bins     0–1080 s   0.60
val   [108, 144)   36 bins  1080–1440 s   0.20
test  [144, 180)   36 bins  1440–1800 s   0.20
```

Half-open on `bin_index`; no bin is shared; each part is a contiguous increasing range.
No shuffling anywhere.

**Scope is declared as full-workload, not stable-regime, and the reason is arithmetic.**
The ×1.6 intensity event fires in bin 90 — the exact midpoint — and the configured
diurnal period is 60 bins, so a seasonal feature costs a full cycle of warm-in:

    pre-event bins             0..89    ->  90 bins
    60 % of them for training  0..53    ->  54 bins
    usable after a 60-bin lag            ->   0 rows

The post-event half is barely better (89 bins, ~29 usable, not splittable three ways).
What the chosen split does give is a clean headline: the event lands in **training**,
and the test range lies **wholly after** it — 0 pre-event bins and 0 event-affected
bins — so test metrics are measured inside one regime, the post-event steady state.
Regime masks (±3-bin guard → bins 87–93 affected, 173 stable) are recorded and the
event is studied in a separate fold.

## 6. Leakage controls

Five independent mechanisms, each tested rather than asserted:

1. **Structural.** Every feature row reports the largest series index it read; `index <= b - H` is asserted for all 167 (`short`) and 120 (`full`) rows.
2. **Behavioural.** Rows are rebuilt against a series with every value at index ≥ b replaced by −999. All sampled rows are byte-identical. This catches a wrong rolling-window bound that the bookkeeping alone could miss.
3. **Spatial.** The same corruption applied to **all twelve series** leaves the cross-link rows unchanged — the test that a neighbour's simultaneous value has not crept in.
4. **Fitting.** AR coefficients and Ridge `beta`, `y_mean` and scaler parameters are unchanged when all post-training data is corrupted.
5. **Selection.** The AR order, EWMA α and Ridge λ chosen are unchanged when the **test range** is corrupted, so selection demonstrably does not see it.

Scaler mean and sd are fitted on training rows only (48 of 120 usable for `full`).
`y` is centred on the training mean so the intercept is never penalised.

**Deliberately excluded as inputs:** the run's own `offered_load.csv` and
`workload_schedule.json` (intended demand is a near-perfect predictor and is future
knowledge a deployed forecaster would not hold), the event label and its timing, and —
for the local baselines — every other link's series.

## 7. Metrics

MAE is primary. Also RMSE, nRMSE normalised by the evaluation window's own standard
deviation, MASE scaled by the in-sample mean absolute one-step difference of the
**training** series, and skill as the fractional MAE reduction against persistence.
Every one returns `None` rather than a number when undefined.

**MAPE is not used:** reverse-direction utilization is ~0.004 and idle is exactly 0, so
a percentage error would divide by something arbitrarily close to zero.

**No sign or t test is reported.** One-step errors on a series with lag-1
autocorrelation of 0.73–0.78 are not independent draws, so a nominal p-value would
overstate the evidence on 36 points. Instead: effect size, per-timestamp win counts,
and a **moving-block bootstrap** 95 % interval on the MAE difference (block length 6
bins = 60 s, 2000 resamples, seed 20261003) which widens to reflect the serial
dependence rather than ignoring it.

## 8. Baseline models

All eight models predict the **identical** 36 validation and 36 test timestamps, so
every paired comparison is exact. Every hyperparameter is chosen by validation MAE from
a small pre-declared set and then frozen; test is scored once.

| model | nature | selected from |
|---|---|---|
| persistence | `u(b-1)` | untuned, by definition |
| seasonal_naive_60 | `u(b-60)` | untuned; lag from the **configured** 600 s |
| window_mean_6 | mean of previous 6 bins | untuned |
| EWMA | simple exponential smoothing | α ∈ {0.1, 0.2, 0.3, 0.5, 0.7, 0.9, 1.0} |
| AR(p) by OLS | classical temporal | p ∈ {3, 6, 12} |
| ridge_short | 8 local features | λ ∈ {0.001, 0.01, 0.1, 1, 10} |
| ridge_full | 14 local features incl. seasonal | λ, same set |
| ridge_cross_short | 8 local + 4 neighbour lags | λ, same set |

**Why AR(p) and not ARIMA/SARIMA/VAR.** The series has no trend over the window and its
diurnal component is a bounded oscillation rather than a unit root, so differencing has
nothing to remove and an integrated model would add a parameter the data does not ask
for. MA terms need iterative maximum likelihood and there is no optimiser available
without scipy. AR by OLS is closed-form and every step is inspectable. VAR was rejected
because the cross-link question is answered more directly, and with far fewer
parameters, by the pre-declared `ridge_cross_short` variant.

**Environment constraint.** Nothing is installed but PyYAML — no numpy, pandas, scipy,
scikit-learn, statsmodels, matplotlib, lightgbm, xgboost or torch, because this host has
no outbound TCP from WSL. Ridge uses a hand-written Cholesky solve on the ridge normal
equations; AR uses Gaussian elimination with partial pivoting and reports a
reciprocal-condition estimate; plots are hand-written SVG. No attempt is made to
reimplement scikit-learn or statsmodels beyond these models.

## 9. Feature definitions

| spec | columns | max lag | train rows | rows/feature |
|---|---|---:|---:|---:|
| `short` | lag1–4, lag7, lag13, roll_mean_6, roll_sd_6 | 13 | 95 | 11.9 |
| `full` | `short` + lag31, roll_mean_30, roll_sd_30, seasonal_lag60, cycle_sin, cycle_cos | 60 | **48** | **3.4** |
| `cross_short` | `short` + 4 neighbour lags | 13 | 95 | 7.9 |

Lags are relative to the target `b`, so lag1 is `u(t)` and is exactly the persistence
prediction. The seasonal lag is 60 bins from the **configured** 600 s period, not the
measured 560–590 s: measured periods differ per link (c3 560 s, c1/c2/c4 590 s) and are
estimated from the very series being predicted, which would make the feature definition
a function of the target.

Cross-link neighbours are pre-declared: for each headline link, the other two **loaded**
links at lags 1 and 2. c2 is excluded as a neighbour of c1 because it is the same path's
second hop — `c2(b-1)` is `c1(b-1)` measured one hop later, which the local model
already has as lag1, so including it would manufacture an apparent gain from a duplicate
column. Reverse and idle directions are excluded for the same reason in reverse: they
carry acknowledgements to traffic already in the feature set, or nothing at all.

## 10. Results

### Test window, three headline loaded links, bins [144,180)

| link | model | MAE | RMSE | nRMSE_sd | MASE₁ | skill | wins | bootstrap CI₉₅ of MAE gain | verdict |
|---|---|---:|---:|---:|---:|---:|---:|---:|---|
| **c1** | persistence | 0.07214 | 0.09177 | 0.723 | 1.330 | — | — | — | reference |
| | seasonal_naive_60 | 0.09514 | 0.12159 | 0.959 | 1.755 | −0.319 | 13/36 | [−0.0515, +0.0089] | does not beat |
| | window_mean_6 | 0.06933 | 0.09198 | 0.725 | 1.279 | +0.039 | 20/36 | [−0.0094, +0.0237] | sign unresolved |
| | ewma (α 0.5) | 0.06611 | 0.08635 | 0.681 | 1.219 | +0.084 | 16/36 | [−0.0010, +0.0175] | inconsistent |
| | ar_ols AR(6) | 0.06692 | 0.08615 | 0.679 | 1.234 | +0.072 | 25/36 | [−0.0027, +0.0152] | sign unresolved |
| | ridge_short (λ 10) | 0.06418 | 0.08845 | 0.697 | 1.184 | +0.110 | 23/36 | [−0.0024, +0.0210] | sign unresolved |
| | ridge_full (λ 10) | **0.06313** | 0.08281 | 0.653 | 1.164 | **+0.125** | 23/36 | [−0.0012, +0.0212] | sign unresolved |
| | ridge_cross_short | 0.06731 | 0.08623 | 0.680 | 1.241 | +0.067 | 19/36 | [−0.0172, +0.0269] | sign unresolved |
| **c3** | persistence | **0.06815** | 0.08877 | 0.551 | 1.217 | — | — | — | reference |
| | seasonal_naive_60 | 0.10916 | 0.13760 | 0.854 | 1.949 | −0.602 | 17/36 | [−0.1015, +0.0081] | does not beat |
| | window_mean_6 | 0.09292 | 0.11922 | 0.740 | 1.659 | −0.364 | 14/36 | [−0.0660, +0.0048] | does not beat |
| | ewma (α 0.3) | 0.08273 | 0.10625 | 0.660 | 1.477 | −0.214 | 14/36 | [−0.0494, +0.0085] | does not beat |
| | ar_ols AR(12) | 0.08838 | 0.10832 | 0.673 | 1.578 | −0.297 | 15/36 | [−0.0493, +0.0034] | does not beat |
| | ridge_short (λ 1) | 0.07563 | 0.09881 | 0.614 | 1.350 | −0.110 | 20/36 | [−0.0389, +0.0133] | does not beat |
| | ridge_full (λ 10) | 0.10539 | 0.12424 | 0.771 | 1.881 | −0.546 | 13/36 | [−0.0832, **−0.0013**] | **worse, resolved** |
| | ridge_cross_short | 0.09117 | 0.11758 | 0.730 | 1.628 | −0.338 | 16/36 | [−0.0803, +0.0151] | does not beat |
| **c4** | persistence | 0.10399 | 0.13504 | 0.752 | 1.195 | — | — | — | reference |
| | seasonal_naive_60 | 0.14489 | 0.17913 | 0.998 | 1.666 | −0.393 | 13/36 | [−0.0801, **−0.0035**] | **worse, resolved** |
| | window_mean_6 | 0.11197 | 0.13403 | 0.747 | 1.287 | −0.077 | 18/36 | [−0.0500, +0.0219] | does not beat |
| | ewma (α 0.3) | 0.10267 | 0.12570 | 0.700 | 1.180 | +0.013 | 20/36 | [−0.0317, +0.0251] | sign unresolved |
| | ar_ols AR(6) | 0.10771 | 0.13172 | 0.734 | 1.238 | −0.036 | 16/36 | [−0.0277, +0.0095] | does not beat |
| | ridge_short (λ 10) | 0.10108 | 0.12382 | 0.690 | 1.162 | +0.028 | 17/36 | [−0.0224, +0.0217] | inconsistent |
| | ridge_full (λ 10) | 0.09896 | 0.11789 | 0.657 | 1.138 | +0.048 | 21/36 | [−0.0297, +0.0303] | sign unresolved |
| | ridge_cross_short | **0.09882** | 0.12071 | 0.673 | 1.136 | **+0.050** | 19/36 | [−0.0141, +0.0208] | sign unresolved |

**Every bootstrap interval that excludes zero does so on the losing side.** Not one
model achieves a resolved improvement over persistence on any headline link.

### Loaded-link macro average (unweighted mean over c1, c3, c4)

| model | macro MAE | macro RMSE | macro skill | links improved |
|---|---:|---:|---:|---:|
| persistence | 0.08143 | 0.10519 | 0.0000 | — |
| **ridge_short** | **0.08029** | 0.10369 | **+0.0096** | 2/3 |
| ewma | 0.08383 | 0.10610 | −0.0392 | 2/3 |
| ridge_cross_short | 0.08577 | 0.10817 | −0.0737 | 2/3 |
| ar_ols | 0.08767 | 0.10873 | −0.0867 | 1/3 |
| ridge_full | 0.08916 | 0.10831 | −0.1244 | 2/3 |
| window_mean_6 | 0.09141 | 0.11508 | −0.1338 | 1/3 |
| seasonal_naive_60 | 0.11640 | 0.14610 | −0.4380 | 0/3 |

Only `ridge_short` has positive macro skill, at **+0.96 %**. No model improves all three
links.

### Rolling-origin robustness — five windows, per-fold re-selection

Each fold fits on `[0, k-24)`, selects hyperparameters on `[k-24, k)` and is scored on
`[k, k+12)`, so selection always precedes evaluation. Origins k ∈ {120, 132, 144, 156,
168}.

| model | c1 | c3 | c4 | folds beaten | mean skill | skill range |
|---|---:|---:|---:|---:|---:|---:|
| **ewma** | 4 | 3 | 4 | **11/15** | **+0.0335** | [−0.268, +0.282] |
| **ridge_short** | 4 | 3 | 4 | **11/15** | **+0.0250** | [−0.566, +0.284] |
| ridge_cross_short | 4 | 3 | 4 | 11/15 | −0.0057 | [−0.807, +0.268] |
| ar_ols | 4 | 3 | 3 | 10/15 | +0.0042 | [−0.543, +0.268] |
| window_mean_6 | 3 | 2 | 3 | 8/15 | −0.0758 | [−0.882, +0.263] |
| ridge_full | 2 | 0 | 2 | **4/15** | **−0.4535** | [−2.376, +0.263] |
| seasonal_naive_60 | 1 | 1 | 1 | 3/15 | −0.3848 | [−0.967, +0.077] |

This **overturns the single-split reading of `ridge_full`**, which had the best MAE on
c1 and the second best on c4 but wins only 4 of 15 windows with a mean skill of −0.45
and a worst case of −2.38. With 48 training rows for 14 features (3.4 rows per feature)
that is what overfitting looks like, and a single test window could not have shown it.

### Event transition — separate out-of-sample fold

The event is in bin 90, inside training for the primary split, so the headline metrics
say nothing about it. A separate fold — train `[0,84)`, evaluate `[84,96)` — makes the
event bins genuinely out-of-sample. Persistence MAE by segment:

| link | pre (84–86) | event (87–93) | post (94–95) | event/pre |
|---|---:|---:|---:|---:|
| c1 R1→R2 | 0.0491 | 0.0572 | 0.0242 | **1.17** |
| c3 R1→R3 | 0.0262 | 0.0469 | 0.0611 | **1.79** |
| c4 R3→R4 | 0.0652 | 0.0801 | 0.0327 | **1.23** |

Error rises through the regime change on all three links — by 17–79 % for persistence —
and falls back afterwards. The effect is real but modest, and seven bins is far too few
to characterise it; this is a baseline for Stage 5 to improve on, not a drift result.
`ridge_full`'s event/pre ratio is the largest of the eight models on c4 (2.89) and the
second largest on c1 (2.41, behind `seasonal_naive_60` at 3.90), consistent with its
overfitting. On c3 it does not degrade at all (0.98). *(Corrected 2026-10-27; this line
previously read "degrades worst here (ratio 2.4–2.9)", which `event_analysis.csv` does
not support for c1 or c3.)*

## 11. Per-link behaviour

**Improvements are concentrated, not general.** On c1 (and therefore c2) several models
beat persistence by 4–12 %. On **c3 nothing beats persistence at all** — every model
loses, the best by only 11 %. On c4 the best gains are ~5 %.

c3 is the hardest link to beat precisely because persistence is strongest there:
nRMSE_sd of 0.551 versus 0.723 on c1 and 0.752 on c4. Its one-step autocorrelation is
the highest of the three (0.782) while its error relative to its own variability is the
lowest, so there is least room left over.

**c4 does behave differently as the bottleneck**, but not by being less predictable in
relative terms. It has the largest absolute MAE (0.104 versus 0.068–0.072) because it
has the largest variability (sd 0.181 versus 0.123–0.135) and the only bins above 90 %
utilization. In *relative* terms its nRMSE_sd of 0.752 is close to c1's 0.723. The
bottleneck is harder in absolute utilization error, which is what matters operationally,
without being qualitatively different in structure.

**c2 is reported separately** and tracks c1 to four decimal places (persistence 0.07214
vs 0.07214; ridge_full 0.06311 vs 0.06313). Counting both would double-weight one piece
of evidence.

**Low-information directions** are kept out of every aggregate. Reverse-direction
persistence MAE is 0.0006–0.0015 — two orders of magnitude below the loaded links — and
the idle directions are predicted exactly by everything. Including them would halve the
headline number without anything being predicted better.

## 12. Stable versus event-affected performance

The primary test range contains no event-affected bins, so the headline numbers are a
pure post-event steady-state measurement and were not adjusted in any way for the event.
The event is analysed only in the separate fold above. No special event handling,
detection or retraining exists anywhere in this stage.

## 13. Limitations

1. **180 bins is very few.** After a 60-bin seasonal warm-in the `full` spec has 48 training rows for 14 features. The clearest finding about `ridge_full` is that this is not enough.
2. **One 36-point test window, one run.** No replication across independent workload runs. Rolling-origin folds share training data, so they measure consistency, not independent replication.
3. **Three distinct loaded series.** c1≡c2, four reverse directions near zero, four idle. The effective sample of *links* is 3, which is why no claim is made about generalising across topologies.
4. **No significance test.** Deliberate: serially correlated errors violate the independence assumption of the available tests. The bootstrap intervals are approximate on 36 points.
5. **Single horizon.** H=1 only. A model that loses at 10 s may win at 60 s, where persistence decays and seasonal structure has more to contribute — untested.
6. **Stable-regime-only training was impossible**, so training straddles the event. The test range does not.
7. **Provenance gap.** The corrected Stage 3 implementation is uncommitted, so artifacts record commit `485395b`, which predates it. Code SHA-256 hashes pin what actually ran.
8. **`pcap_utilization_total` includes probe and ARP traffic** (~1e-4 of bytes). Negligible, but the target is link load rather than workload load.

## 14. Answers to the stage questions

1. **How predictable one 10 s step ahead?** Moderately, and mostly through inertia. Persistence achieves MAE 0.068–0.104 with nRMSE_sd 0.55–0.75, i.e. 25–45 % better than predicting the window mean. Persistence MASE₁ exceeds 1 on all three links (1.20–1.33), meaning the test period is more volatile than training.
2. **How strong is persistence?** Strong enough that nothing in a seven-model ladder beats it by a resolvable margin. Best macro improvement +0.96 %; best per-link +12.5 % on c1, unresolved; on c3 nothing beats it.
3. **Does seasonal information help?** **No, not at this horizon.** `seasonal_naive_60` is the worst model tested (macro skill −0.44, 3/15 folds, resolved-worse on c4). The 600 s cycle is real and validated — ACF +0.27 to +0.33 at lag 60 — but lag 1 carries ACF 0.73–0.78, so replacing the most recent observation with one from a full cycle earlier discards far more than it adds. Adding the seasonal lag *as a feature* (`ridge_full`) also fails, for a different reason: it costs 47 training rows and overfits.
4. **Does AR help?** No. AR(6)/AR(12) gives macro skill −0.087 and 10/15 folds, within noise of persistence and below EWMA on the same data. The selected orders differ by link (6, 12, 6), itself a sign the order is not well determined.
5. **Does Ridge help?** Marginally and inconsistently. `ridge_short` is the only model with positive macro skill (+0.96 %) and wins 11/15 folds, but every bootstrap interval includes zero. `ridge_full` is worse than persistence once evaluated across windows.
6. **Does neighbouring-link history help?** **No evidence that it does.** `ridge_cross_short` improves on `ridge_short` on c4 only (0.0988 vs 0.1011) and is worse on c1 (0.0673 vs 0.0642) and c3 (0.0912 vs 0.0756). It wins 11/15 folds but with a *negative* mean skill of −0.006 — it wins narrowly and loses badly. At fixed base features and fixed training rows, four neighbour lags add nothing reliable.
7. **Consistent or concentrated?** Concentrated. Gains exist on c1 (and its duplicate c2), are absent on c3, and are small on c4. No model improves all three links on the test split.
8. **How large are the improvements?** Between +1 % and +12.5 % in MAE on individual links, +0.96 % at macro level, with bootstrap intervals spanning zero in every case. The honest summary is "indistinguishable from persistence on this amount of data".
9. **What remains unexplained?** With persistence at nRMSE_sd ≈ 0.55–0.75, roughly half the variance of the series is not captured by its own immediate past. The workload's design says where it comes from: Pareto ON/OFF bursts with no deterministic timing, Poisson short-TCP arrivals, and bounded diurnal noise. None of that is recoverable from local lags, and some of it is not recoverable at all.
10. **What baseline should Stage 4 use?** See below.

## 15. Recommendation for Stage 4

**Use persistence as the primary baseline, with `ridge_short` as the secondary.**

The reasoning is the finding itself. Persistence is untuned, has no hyperparameters to
re-select when telemetry goes missing, requires exactly one prior observation, and was
not beaten by a resolvable margin by anything tried here. That makes it the correct
reference against which to measure the *cost of incomplete observability*: any
degradation seen under missing telemetry will be attributable to the missingness rather
than confounded with a model's own instability.

`ridge_short` should be carried alongside because it is the only model with positive
macro skill and 11/15 fold wins, and because it has a property Stage 4 will specifically
stress: it depends on eight lags and two rolling windows, so gaps in telemetry degrade
it in a way persistence's single-lag dependence does not. The contrast between a
one-lag and a ten-feature predictor under identical missingness is the measurement
Stage 4 is for.

**Do not carry `ridge_full` forward** as a baseline. On this dataset it is overfit
(4/15 folds, mean skill −0.45) and would confound Stage 4's results with its own
variance. Reconsider it only if a longer run makes 14 features defensible.

**Do not carry `seasonal_naive_60`** as a competitive baseline, though it is worth
retaining as a diagnostic: if a longer horizon is introduced, the seasonal structure
should start to matter and this is the model that will show it.

A note on what this stage does **not** establish. That a flat feature model marginally
edges persistence, and that neighbour lags do not help, says nothing about whether a
spatial or graph-structured model would help. The cross-link probe used two lags of two
neighbours on three links over 180 bins; it is a null result at that scale and nothing
more. Stage 2's c1-failure event remains the stronger argument that graph-wide state
carries information local history does not — and that argument is about an abrupt
topology change, not about steady-state forecasting.
