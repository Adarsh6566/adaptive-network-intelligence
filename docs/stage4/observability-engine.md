# Stage 4 Part A — Incomplete Observability Engine (MCAR)

**Status:** Checkpoint A complete. 36/36 engine tests pass; Stage 3 suites re-run at
35/35, 40/40 and 15/15.
**Canonical source:** `experiments/runs/s3pilot_workload_v1_20261005T092544Z`,
`derived/link_telemetry_10s.csv`, sha256 `d8238ac9e7112e39…`, unchanged.
**Output:** `experiments/observability/` — 166 files, 2.4 MB.

---

## 1. What this stage is and is not

Stage 3 asked how predictable the network is with complete telemetry. Stage 4 asks how
prediction reliability changes when the network behaviour is held fixed and the
telemetry available to the predictor becomes incomplete. The independent variable is
observability quality; the dependent variable is prediction reliability, and it is
**not measured in Part A**.

Part A builds and validates the degradation mechanism only. It performs no prediction,
draws no conclusion about degradation, and contains no imputation of any kind. A removed
observation stays removed.

## 2. Mechanism: MCAR

Each telemetry bin is independently marked unavailable with probability *p*. The
timestamp remains known; the value is absent. It is not zero, and the interval is not
reinterpreted as idle.

**One missing observation = one unavailable 10-second telemetry bin.**

Rates: **0, 10, 20, 30, 40, 60, 80 %**, with 0 % as the complete-observability control.
**20 independent replicates per rate**, because the mask is the stochastic component of
this stage and replication is therefore the cheapest route to error bars in Part B.

### Value-blindness is enforced by signature, not by promise

```python
mcar_mask(n_bins, rate, rng) -> list[bool]
```

The generator receives a count, a probability and a random stream. It is never given
the utilization values, so conditioning on the value it is about to hide is impossible
rather than merely unintended. The test suite re-checks this behaviourally: sorting c4's
values descending leaves the mask bit-for-bit identical.

### Bernoulli per bin, not a fixed-size sample

Realized rates therefore differ from requested rates, and both are reported. Removing
exactly `round(p·n)` bins would produce a tidier table and a wrong mechanism: a fixed
count induces negative dependence between bins, because learning that one bin survived
raises the chance another was taken. On 180 bins the independent draw costs a realized
fraction that scatters with sd √(p(1−p)/180) ≈ 3.7 points at *p* = 0.4.

| requested | mean realized (20 reps × 3 primary links) | min | max | expected sd of one draw |
|---:|---:|---:|---:|---:|
| 0 % | 0.000 % | 0.000 % | 0.000 % | — |
| 10 % | 10.028 % | 6.111 % | 14.444 % | 2.236 % |
| 20 % | 18.824 % | 12.778 % | 25.556 % | 2.981 % |
| 30 % | 29.982 % | 23.333 % | 38.333 % | 3.416 % |
| 40 % | 41.009 % | 34.444 % | 47.778 % | 3.651 % |
| 60 % | 60.213 % | 53.333 % | 70.000 % | 3.651 % |
| 80 % | 79.417 % | 75.000 % | 86.111 % | 2.981 % |

Observed spreads are consistent with the Bernoulli expectation. No realized rate is
forced to its target.

## 3. Seeds, independent of the workload

```
obs_sub_seed = BLAKE2b-64("obsv1:<master>:<mechanism>:<rate>:<series>:<replicate>")
master degradation seed = 48260106      (workload master = 20261003)
```

The two trees share no state and use different domain prefixes, so even an identical
master integer could not reproduce the workload's sub-seeds. Keying by name rather than
position means adding a mechanism or a rate later cannot disturb masks already
generated. Every mask file records its own seed and the exact descriptor string that
produced it.

## 4. Temporal structure, because the percentage is not enough

40 % missing as isolated bins and 40 % missing as two long outages are the same number
and different problems. Measured on c4, replicate 0:

| rate | removed | runs | longest run | mean run | MCAR expectation 1/(1−p) | max gap | mean staleness | max staleness |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 10 % | 21 | 20 | 2 | 1.050 | 1.132 | 20 s | 0.12 | 2 |
| 20 % | 36 | 26 | 5 | 1.385 | 1.250 | 50 s | 0.30 | 5 |
| 30 % | 54 | 40 | 3 | 1.350 | 1.429 | 30 s | 0.39 | 3 |
| 40 % | 68 | 41 | 4 | 1.659 | 1.607 | 40 s | 0.61 | 4 |
| 60 % | 111 | 40 | 9 | 2.775 | 2.609 | 90 s | 1.66 | 9 |
| 80 % | 142 | 33 | 11 | 4.303 | 4.737 | 110 s | 2.98 | 11 |

Measured mean run length tracks the geometric expectation, which is the intended
result: at this stage clustering should arise only from chance. Structured or
correlated outages are a later mechanism, deliberately absent here.

**Staleness** — bins since the most recent observed value — is recorded per bin as
`bins_since_last_observed`. It is a function of the mask alone and carries no
information about hidden values, so exposing it is not leakage. It exists because of a
collision Part B must resolve: see §7.

## 5. Independence diagnostic

P(missing | utilization quantile), pooled over non-constant series, five quantiles:

| rate | overall | spread across quantiles | spread in sd units | max \|z\| | consistent with independence |
|---:|---:|---:|---:|---:|---|
| 10 % | 0.1106 | 0.0116 | 0.77 | 0.58 | yes |
| 20 % | 0.1921 | 0.0347 | 1.83 | 1.10 | yes |
| 30 % | 0.3060 | 0.0463 | 2.09 | 1.23 | yes |
| 40 % | 0.4023 | 0.0926 | 3.92 | 2.18 | yes |
| 60 % | 0.6181 | 0.0532 | 2.28 | 1.19 | yes |
| 80 % | 0.8056 | 0.0370 | 1.95 | 1.22 | yes |

A flat profile is *consistent* with value-independent removal; it is not a proof, and
independence is guaranteed upstream by the signature rather than by this table. The
diagnostic exists to catch the failure that would otherwise be silent — a mask joined to
the wrong series, or a future mechanism that does condition on value and is mislabelled
MCAR. Note the 40 % row: a 3.92 sd spread looks alarming until compared with the range
of five independent draws, which is itself about 2.3 sd on average; max |z| of 2.18 is
the number that matters.

## 6. Leakage control and data representation

Model-facing columns, one row per series per bin:

```
link_id, direction, bin_index, bin_start_epoch, capacity_bps,
utilization_observed, is_missing, bins_since_last_observed
```

`utilization_observed` is empty when missing — never 0. **The canonical value of a
removed bin appears nowhere under `experiments/observability/`.** Ground truth is
obtained by joining to the canonical artifact, identified by sha256, so there is no copy
of the complete series for a model to read by accident.

The mask is the primitive artifact; the CSV is a convenience rendering of replicate 0.
Any replicate regenerates byte-identically from its mask file plus the canonical source.

## 7. Two findings Part B must confront

**Persistence under missingness *is* forward-fill.** The Stage 3 recommendation was
persistence as the primary baseline; this stage forbids forward-fill. Those collide:
using the last available observation when the current one is missing is forward-fill by
another name. Part A does not resolve it, but `bins_since_last_observed` is recorded so
Part B can state how stale each prediction's input was instead of quietly imputing.

**Power will bind before 80 % does.** With no imputation a predictor needs both its
input and its target present. On the Stage 3 test window of 36 bins that leaves roughly
0.6 × 0.6 × 36 ≈ 13 evaluable points at 40 %, and ≈ 1.4 at 80 %. Stage 3 could not
resolve a 1–12 % MAE difference with all 36. Two mitigations are already in place: 20
replicates per condition, and a delta-agnostic engine that runs unchanged against the
committed `link_telemetry_1s.csv` (1,804 bins) via `--delta 1`. Which surface Part B
uses is a decision, not an accident.

## 8. Limitations

1. **MCAR only.** The weakest and most tractable assumption. MAR and MNAR are later mechanisms and are not implemented.
2. **Independent per-series masks.** No shared collector failure, no correlated or topology-wide outage. Deliberate: the first question is what happens when streams independently lose observations.
3. **Degrading idle links is vacuous.** c5/c6 are zero in 177 of 180 bins, so a mask changes a value in at most three. Masks are generated for all 12 series because the engine must support the topology, but the diagnostics separate them and Part B should not average them in.
4. **Three distinct loaded series, not twelve.** c1 ≡ c2 (two hops of one path, r = 1.0000), four reverse directions at ~0.005 utilization, four idle.
5. **180 bins.** Every power concern from Stage 3 Part B carries over and is amplified by removal.
6. **The independence diagnostic is a diagnostic.** It cannot prove MCAR; it can only fail to contradict it.

## 9. Reproduce

```
python3 code/observability/generate_mcar.py --delta 10 --replicates 20
python3 code/observability/test_observability.py
```

Determinism verified: 40 % MCAR generated twice with identical config and seed produced
byte-identical output (sha256 `d168c0429387a01c…`, 110,068 bytes); switching only the
replicate index changed 92 of 180 bins on c4.
