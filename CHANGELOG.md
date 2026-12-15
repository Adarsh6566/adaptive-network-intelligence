# Changelog

Every change to this project, newest first. Each entry records what changed, why, and what evidence closed it.

Convention: bugs are recorded **with their wrong hypotheses**, not just their fixes. A wrong first guess that the data overturned is the most useful thing in an engineering log.

---

## 2026-12-15 - Documentation: newcomer tour; interview guide renamed and refreshed

`UNDERSTANDING_THE_PROJECT.md` (new), `interview.md` (was `INTERVIEW-PREP.md`, renamed with `git mv` so history follows), `README.md` (links).

The newcomer tour explains the project in plain language (problem, testbed, the life of one run, prediction experiments, how to run each stage, exercises, a seven-day plan) and complements the interview guide.
The interview guide's header was stale (it named `d15b5f9`, before the Stage 4 Part B correction); it now names `11e3797`, and two sections were added: how complete the project is (per hypothesis) and how the documents fit together. No code, configuration, experiment output or result changed.

## 2026-10-27 - Stage 4 Part B follow-up: per-condition re-tuning

`code/stage4b/pb_retune.py`, `code/stage4b/test_retune.py` (8/8),
`experiments/prediction_degraded_retuned/`, `docs/stage4/retuning-under-missingness.md`.
Protocol and decision rule committed before the first run (`c4921e3`).

**Question.** Part B selects hyperparameters once on complete rate-0 validation data. Is
the fitted models' fragility under forward-fill real, or an artifact of that choice?

**Method.** Re-select every hyperparameter per (series, rate, replicate, strategy). Fitting
uses degraded training inputs and observed labels. Scoring uses observed validation
targets only. The test window is never read, and there is no fallback when nothing is
selectable. The fixed configuration recomputed on the same masks reproduced all 5,784
committed Part B rows exactly.

**Result.** Pre-declared verdict SUPPORTS, narrowly: the most fragile model at 80 %
`lofc` is `ridge_full` on every link, and it is worse than persistence on c3 and c4. But
the size does not survive.
- The worst case falls from +57–83 % to +14–25 %.
- `ridge_short` improves by −0.043 to −0.080 MAE at 80 % and is above persistence on every
  link. Its complete-data λ = 100 was the problem; retuned it mostly picks λ = 10.
- `window_mean` gets resolvably worse after retuning on c3 and c4, which is consistent with
  noisy selection on about 72 observed validation bins.
- The Part B report's limitation 5 now points here.

---

## 2026-10-27 - Stage 4 Part B corrected: fitted models trained on hidden labels

Commit `b8aeccf` (fix and tests) and the commit that adds this entry (regenerated
results and documents). Found by the final research-readiness audit.

### The defect

The fitted models (`ar_ols`, `ridge_short`, `ridge_full`) were trained on rows whose
**label** came from the complete series even when the mask had removed that bin.
`pb_core.build_rows` appended `util[b]` for every target bin, with the comment "ground
truth, for scoring only", and `pb_ladder.predict_all` used those same targets to fit. The
features were observed-only, and the Part B leakage tests checked exactly that -- so the
tests passed while the labels leaked. At 80 % missingness about 80 % of training labels
were values the collector never delivered, and the standardiser was fitted on those rows.

### Wrong hypothesis it produced

The 2026-10-06 entry below concluded "the best model on complete telemetry is the most
fragile": `ewma` degrading +15.3 % and falling 1st -> 5th on c4 while the fitted models
barely moved (+2-4 %). The fitted models' apparent robustness was the leak. **Withdrawn.**

### The fix

`build_rows(..., target_mask=None)`: with a mask, a removed target makes the row unusable
(`target_unobserved`) and its value is never read. `pb_ladder.training_rows` is now the
only source of training data for fitted models and always passes the mask; under `lofc`
a missing label is not forward-filled either. Test rows keep canonical targets, used only
for scoring.

Tests, `test_stage4b.py` section 8b (6 new, 45/45): no training row has a removed target;
rewriting every hidden value while keeping every observed one leaves the training design,
the fitted coefficients and all eight models' test predictions bit-identical; a positive
control shows an observed-label change does move the fit. Run against the previous code,
the same rewrite changes the fitted models' predictions.

### Results, regenerated from `b8aeccf`

- **Unchanged, byte for byte:** every row for persistence, seasonal_naive, drift, ewma and
  window_mean; every rate-0 row; the selected hyperparameters; point-lag coverage.
- **Changed:** the fitted models at every rate above 0. `lofc`, 80 %, c4: `ar_ols`
  +0.00572 -> +0.02412, `ridge_short` +0.00375 -> +0.04790, `ridge_full` +0.00658 ->
  +0.10066. Under `strict`, `ridge_full` coverage at 30 % fell 0.046 -> 0.032 (8 of 20
  replicates now have too few labelled rows to fit, against 3).
- **New headline:** under forward-fill the fitted models are the most fragile -- on every
  link the most fragile model is a ridge model (+83 % c1, +61 % c3, +57 % c4) and
  `ridge_short` ends below persistence on all three -- while `window_mean` is the
  least-degraded non-naive model everywhere (+3-8 %). `ewma` falls 1st -> 2nd on c4, not
  5th. The ladder's spread on c4 widens 0.04720 -> 0.10502 instead of narrowing to 0.03420.
- Two errors independent of the leak are also corrected in the record: `window_mean` at
  80 % was 0.17256, not 0.17252, and the list of resolvable degradations omitted several
  intervals that excluded zero.

The superseded outputs are kept unchanged in `experiments/prediction_degraded_v1_label_leak/`
with a `SUPERSEDED.md`. Regeneration is deterministic: two independent recomputes
produced byte-identical `results_aggregated.csv` and `results_raw.csv`.

Still open, and stated in the Part B limitations: hyperparameters are selected on
complete rate-0 validation data and never re-tuned per rate.

---

## 2026-10-27 - Milestone 2: run provenance, enforced validation gates, streamed pcap reader, re-validation

Commits `24526bc`, `d9d4355`, `b4f2919`, `5a0c043`, `1c5f15a`, `538c201`. Full record:
`docs/stage2/milestone2-provenance-and-validation.md`. No apparatus behaviour, topology,
traffic, capture or threshold changed.

### Provenance (`24526bc`)

Every run before this date recorded `"not a git repository"` in `env.json`, with status
`ok`, including the frozen Run 1, Run 2 and the Stage 3 pilots. The harness runs as root
against a checkout owned by the working user; git refuses that ("dubious ownership"), and
`env_record._git_state` read any non-zero exit as "not a repository". The commit is now
read with a per-command `safe.directory`, and a genuine refusal is recorded as
*unavailable* with git's own error. Derived datasets were never affected, because
`derive_run.py` already passed `safe.directory`. Also recorded: the CPU model and
clock-synchronisation state. Historical runs cannot be repaired.

### Enforced validation gates (`d9d4355`, `538c201`)

`code/run0/gates.py` replaces drifted copies in the three validators.
- A missing drop statistic is *unavailable*, not zero drops.
- The "sustained > 70 %" half of the Stage 2 CPU criterion (A.5 #4) is now enforced. It
  measures elapsed time (≥ 10 s in the measurement window), after a review found that the
  first version counted samples and passed a 15 s sampler stall.
- `manifest.sha256` is verified against the file, for both checksum generations.
- A missing input or an exception becomes an explicit failed check instead of a crash.
- The Run 0 validator now requires sender = sink and checks every flow packet's exact
  wire size.

No threshold was loosened. Tests: `code/run0/test_validation.py`, 50/50.

### Streamed pcap reader (`b4f2919`, `538c201`)

`read()` and `iter_packets()` stream in 8 MB chunks instead of loading whole files: peak
memory on a 312 MB capture went from 406 MB to 53 MB at the same speed. A partial final
record is now reported (`complete`, `trailing_bytes`, `scan()`) and fails validation.
Reads are capped at the bytes left in the file, so a corrupt length field cannot trigger
a multi-gigabyte allocation. Old and new readers agree on every on-disk capture of Runs
0–2 and the canonical Stage 3 pilot (481 captures), and re-deriving the pilot's telemetry
is byte-identical.

### Re-validation of history (`5a0c043`)

Every run directory was re-validated through a read-only overlay; all 2,711 historical
files are byte-identical before and after. Compared with the pre-Milestone-2 validators
on the same data, no check that exists in both changed status. The frozen reference runs
still pass. Results: `docs/stage2/revalidation/`.

### First run with recorded provenance (`1c5f15a`)

`run0_smoke_20261027T071842Z`, from a clean tree at `5a0c043`: 41/41.
- sender = sink = 9,000, and tcpdump's own count matches on every interface;
- 0 kernel drops; PCAP vs counters byte-exact on 4/4 interfaces;
- the final counter sample lands 0.269 s after the last tcpdump stop.

---

## 2026-10-06 - Stage 4 Part B: prediction under incomplete observability

`code/stage4b/` (5 modules), `docs/stage4/prediction-under-missingness.md`,
`docs/stage4/part-b-design-decisions.md`, `experiments/prediction_degraded/` (13 files).
39/39 Part B tests pass; Part A 36/36 and Stage 3 35/35 and 40/40 re-verified. Runtime
127 s for 7 rates x 20 replicates x 3 series x 2 strategies x 8 models.

### The result

Missing telemetry degrades prediction in two different currencies, and which one is paid
is a design choice rather than a property of the data.

Under `strict` -- predict only when every required input was observed -- the paired MAE
change is **exactly 0.00e+00** at every rate for every point-lag model. That is an
identity, not a null result: a strict lag either reads the true observed value, giving a
prediction bit-identical to the complete-telemetry one, or it abstains. All of the damage
lands on availability, and it lands exactly where the required-input count predicts.
Persistence needs one bin and covers `1-p` (measured 0.899/0.799/0.608/0.199 against
0.900/0.800/0.600/0.200). Drift needs two and covers `(1-p)^2` (0.808/0.637/0.369/0.040
against 0.810/0.640/0.360/0.040). The selected AR order for c4 is 45, needing 45
CONSECUTIVE observed bins, so at 10 % removal it already covers 0 of 360 test bins: a
dense-lag model under MCAR does not degrade gracefully, it stops.

Under `lofc` -- last observation carried forward, staleness recorded -- coverage stays at
1.000 everywhere and the error moves instead. The degradation is resolvable (95 % CI
excludes zero) for `ewma` from 20 %, `window_mean` from 40 %, and `ar_ols`, `ridge_full`
and `drift` at 80 %. For `persistence`, `seasonal_naive` and `ridge_short` every interval
straddles zero at every rate.

### The finding worth keeping

**The model chosen on complete telemetry is not the model that should have been chosen
under heavy missingness.** `ewma` is the most accurate model at 0 % (MAE 0.16383) and the
most fragile: +15.3 % by 80 %, which drops it from 1st to 5th. `window_mean` was 2nd at
0.16398 -- a 0.09 % difference from `ewma`, far below anything Stage 3 could resolve -- and
barely degrades, so it is 1st at 80 % (0.17252 against `ewma`'s 0.18891). Two models that
look interchangeable on complete data are not interchangeable under degraded
observability. The ladder also converges: spread narrows from 0.04720 to 0.03420.

Forward-filled persistence, meanwhile, loses nothing measurable; its 80 % point estimate
is NEGATIVE, because carrying a stale value forward is itself a crude smoother and this
series benefits from smoothing. That also means Part A's worry was the wrong shape:
forward-fill does not wreck persistence, it quietly turns it into a different model.

### Design decisions recorded before any code was written

Delta = 1 s telemetry with the horizon held at 10 s, because the 180-bin 10 s series
cannot support the high-missingness conditions. Everything Stage 3 expressed as a bin
count is re-expressed in SECONDS and converted, since copying bin indices across a 10x
resolution change would have shrunk every model's temporal reach tenfold: lags 10-130 s
rather than bins 1-13, bootstrap blocks of 60 s, a 600 s seasonal lag, a +/-30 s event
guard, and splits on wall-clock boundaries (1080/360/360 s) so train/val/test cover the
same stretches of the run as Stage 3's 108/36/36 bins.

Part A left one question open -- persistence under missingness IS forward-fill -- and Part
B answers it by promoting the missingness-handling strategy to an explicit experimental
factor instead of choosing one silently. Both strategies are index maps satisfying
`src[i] <= i`, so causality is a property of the map rather than of each model's good
behaviour.

### Two things the measurement had to get right

**The paired comparison.** Coverage shrinks as the rate rises, so comparing each
condition's own MAE across rates would compare different evaluation sets and confuse
"worse predictions" with "different surviving bins". Every degradation number is instead
one model against ITSELF over the SAME covered bins, with complete inputs as the
reference. The rate-0 case is a test: every model's paired delta must be exactly zero,
and is.

**Scoring on a fixed window.** Predictions are scored against canonical ground truth on
all 360 test bins at every rate. Part A's report had framed the power problem as needing
"input and target present"; that framing is superseded, because requiring the target to be
observed would shrink the test set from 360 to ~72 bins at 80 % and confound degradation
with selection. Only inputs are degraded. Ground truth is never a model input, which the
leakage tests check directly rather than by convention.

### Corrections made before publishing the numbers

Three claims computed by hand for the stage record were wrong and were corrected against
the artifact: the ladder was said to compress "without reordering" when `ewma` in fact
falls from 1st to 5th; the spread was given as 0.0393 -> 0.0206 against a measured
0.04720 -> 0.03420; and "three of eight models" at 40 % strict was five of eight. Also
fixed: a `source_fingerprint` key read as `sha256` instead of `source_sha256`, which made
an integrity test pass vacuously, and a grid-edge test written with an `or` that
short-circuited before checking AR order.

### Limitations left standing

MCAR only, so nothing here speaks to a collector that drops polls when load is highest.
Three distinct loaded series. The 1 s surface is noisier than the 10 s one, so these MAEs
are not comparable to Stage 3's. `ar_ols` order selection for c3 chose 90, still the top
of its grid after two widenings. Hyperparameters are not re-tuned per rate, deliberately,
so the operationally realistic variant is not measured. `ewma` and `window_mean` are
strategy-invariant by construction and reported once. One run, one workload, one topology.

---

## 2026-10-06 - Stage 4 Part A: deterministic MCAR observability degradation engine

`code/observability/` (7 modules), `docs/stage4/observability-engine.md`,
`experiments/observability/` (166 files, 2.4 MB). 36/36 engine tests pass; Stage 3
suites re-run at 35/35, 40/40 and derivation unit checks 15/15.

Builds and validates the degradation mechanism only. No prediction is performed, no
conclusion about degradation is drawn, and there is no imputation of any kind: a removed
observation stays removed.

### Design decisions, with the reason each was forced

- **Value-blindness enforced by signature, not by convention.** `mcar_mask(n_bins, rate,
  rng)` is never handed the utilization values, so conditioning on what it is about to
  hide is impossible rather than merely unintended. Re-checked behaviourally: sorting c4
  descending leaves the mask bit-identical.
- **Bernoulli per bin, not a fixed-count subsample.** Realized rates therefore scatter
  (10% -> 10.028%, 80% -> 79.417% over 20 reps x 3 links) and both are reported. Removing
  exactly round(p*n) bins would read tidier and be the wrong mechanism: a fixed count
  induces negative dependence between bins.
- **A separate seed tree.** Degradation master 48260106 against the workload's 20261003,
  under its own `obsv1:` domain prefix, so even an identical master integer could not
  reproduce the workload's sub-seeds. Keyed by name, so adding a rate later cannot
  disturb masks already generated.
- **`bins_since_last_observed` recorded per bin.** Because Stage 3 recommended
  persistence as the primary baseline and persistence under missingness *is*
  forward-fill. Part A does not resolve that collision, but staleness is a function of
  the mask alone and carries nothing about hidden values, so Part B can state how stale
  an input was instead of quietly imputing.
- **20 replicates per condition, and a delta-agnostic engine.** The mask is this stage's
  stochastic component, so replication is the cheapest route to error bars; and the
  engine runs unchanged against `link_telemetry_1s.csv` because 180 bins will not carry
  an 80% condition.

### The integrity bug this commit also fixes

`.gitattributes` covered `experiments/runs/**` and `experiments/prediction/**` with
`-text` but not `experiments/observability/**`, so the catch-all `* text=auto eol=lf`
still applied to it. The degraded CSVs are CRLF. Committing them under that rule would
have normalized every one, and the reported determinism digest -- sha256 `d168c042...`
at 110,068 bytes -- would not have reproduced from a clone. The same defect cost
`experiments/prediction/` a 56,913-byte file becoming a 56,738-byte blob on 2026-10-05;
this time it was caught before the first commit rather than after.

### Verified before commit

Requested vs realized across all 7 rates consistent with the Bernoulli sd (2.24-3.65
points). Measured mean missing-run length tracks the geometric 1/(1-p) expectation
(40%: 1.659 against 1.607; 80%: 4.303 against 4.737). Independence diagnostic flat at
every rate, max |z| 0.58-2.18, all consistent with independence. Determinism:
regenerating 40% twice gave byte-identical output. Source integrity: all 8 fingerprint
fields on the canonical `link_telemetry_10s.csv` unchanged, and the 0% control is
byte-identical to the complete telemetry rendered in the same schema -- produced by the
same function with an all-False mask, not a parallel code path that could drift.

### Limitations left standing

MCAR only. Independent per-series masks, so no correlated collector outage. Degrading
c5/c6 is vacuous (zero in 177 of 180 bins). Three distinct loaded series, not twelve.
180 bins at delta = 10 s. And the independence diagnostic can only fail to contradict
MCAR, never prove it.

---

## 2026-10-05 — Full-apparatus audit: 29 defects fixed, 2 false claims corrected, 3 limitations left standing

All 7,173 lines across 30 modules read end to end, looking for anything that makes two
parts of the measurement chain disagree. Every finding below was verified against a real
artifact before being called a bug, and every fix was verified after.

Three things were found and deliberately **not** changed, and they are listed at the end
so the count is honest: the counter/pcap bin alignment (issue #17), the half-open vs
closed window convention between `pcap_reader.read()` and `bin_pcap_egress()`, and the
absence of any artifact checksum manifest (new issue #23).

**Nothing previously reported changed.** Re-deriving all 12 runs that have a derived
table produced **26 of 26 CSVs byte-identical**. Re-running the Stage 3 analysis
compared 1,794 leaf values: **0 changed, 0 keys removed**, 2,822 added. Run 2 still
50/50, Run 1 derivation still PASS including the byte-exact validator reconciliation,
derivation unit checks 15/15, and a fresh 2-minute workload shakeout **PASS 30/30**.

### Three defects that put a wrong number into an artifact

**1. Every RTT sample carried the parse time instead of its own.** `PingProbe.parse()`
reconstructed `t_run_s` from (probe start, seq, interval) — correctly — and then set
`t_wall_utc` to `datetime.now()` *inside the parser*, i.e. after the run had finished.
Evidence: the pilot's `ping_rtt.csv` holds **3,604 rows with 2 distinct wall
timestamps**, both milliseconds after the measurement window *closed*. By wall clock,
**0 of 3,604 RTT samples fall inside the window they measure**; joining them to time
bins by wall time puts all of them in one bin outside it. `t_run_s` was right and
`t_wall_utc` was not a timestamp at all, while the two columns looked like a matched
pair. The wall anchor was available all along — it just had to be taken at probe start
rather than at parse time. After: 204/204 rows inside the window, wall span 101.000 s
matching the `t_run_s` span to the microsecond.

**2. UDP generator fidelity was a rounding artifact.** `intended_packets` summed the
*fractional* per-step rate; the sender can only emit `round(pps × step_s)` whole
packets. So fidelity divided what was sent by a number nobody could have sent.
Evidence in the pilot: `bg2` reported **1.000096** — "delivered more than the schedule
asked for", impossible for a replayer with no RNG — and `bg1` reported **0.999745**
while having sent **every single packet it was asked for** (recomputed: 1.000000). The
reported "worst UDP fidelity 0.999745" in the Stage 3 Part A report was this artifact,
not a generator shortfall; the real worst was 0.999955 on bg3. Now measured against the
quantised target, with the continuous sum reported beside it. The new shakeout reports
fidelity **exactly 1.0 on all 12 streams**.

**3. The long-TCP start jitter was never a start.** The schedule records a `t_start_s`
per long flow. `workload.py` passed only `duration_s = traffic_dur − t_start_s`, and
`run_long()` connected immediately — so the jitter *shortened* each flow instead of
delaying it, the four flows started together, and they *stopped* staggered 14.6–21.9 s
before traffic end. That is 6.8 Mbps of offered load draining away inside the
measurement window. Measured consequence in the pilot, against the same diurnal phase
one 600 s period earlier: c1/c2 bin 178 at **0.605×** and bin 179 at **0.456×**, c4 bin
179 at **0.674×**. A plain z-score against the whole-run mean understates this (−1.57)
because those bins happen to sit near a diurnal peak. Fixed by sleeping the delay and
keeping the common end; verified in the new shakeout, where all four flows now go silent
at 100.0–100.1 s of a 100 s measurement period and the last complete bin moved from
**0.943× to 1.026×** of the body mean.

### A metric that could not measure what it claimed — the second time

`dominant_period` has now been wrong twice, in different ways, and both are recorded
because its failure mode is to return a plausible number. The first version took the
global ACF maximum and therefore always returned the smallest lag searched. The
replacement searched for *local* maxima, and the docstring called it "the first local
maximum past the decay" — but the code took the *largest* candidate. On the pilot the
first local maximum past the decay sits at **lag 33 with ACF −0.318**: a local maximum
of a trough, where the series is anti-correlated with itself. Had the code done what its
own docstring said, it would have reported **330 s** for a configured 600 s cycle. It
only avoided that by silently doing something else. Now restricted to candidates with
*positive* autocorrelation, with the docstring matching the code and the rejected
negative candidates listed in the output. The reported periods are unchanged (560–610 s).

### The cross-check that was missing for every Stage 3 run

`validate_workload.py` ran 27 checks and **none of them compared the capture against the
kernel counters** — the project's central cross-check, which `validate_run1.py` has
carried since Run 1. Each existing check interrogated one observer at a time. A workload
run was therefore being declared valid without the two independent observers ever being
asked to agree. Added at the **same 0.5 % bar**, not loosened, and it derives first if
`derived/` is absent (following `validate_run2.py`, which already does this).

First measurement, pilot: worst disagreement **0.0080 %** across 8 loaded directions,
counters consistently 0.003–0.008 % above pcap. Shakeout: worst 0.0887 %. A companion
check confirms every bin has a counter measurement at all.

### `manifest.sha256` was not the checksum of `manifest.yaml`

It contained the SHA-256 of a canonical-JSON rendering of the manifest dict, formatted
as `<digest>  manifest.yaml` — i.e. exactly like a `sha256sum` line for a file it was
not the digest of. Verified on the pilot: recorded `7e943e60…`, actual file digest
`6698a4c0…`. `sha256sum -c manifest.sha256` failed in every run directory ever produced,
and the obvious reading of the file was that the manifest had been tampered with.

`manifest.sha256` is now the file's checksum and verifies with standard tools. The
canonical digest is still produced — it is the stable content identity, independent of
YAML formatting — and now lives in `manifest_digest.json`, labelled, together with an
explicit note that **neither digest covers `raw/` or `derived/`**. Older artifacts hold
the canonical digest in `manifest.sha256`; the two generations are distinguished by
whether `manifest_digest.json` exists.

### Silent-failure modes: the same bug, left unfixed in three places

The Run 0 UDP sink was SIGTERM'd with no handler and wrote no stats; `udp_sink.py` was
fixed with a handler plus an unconditional `finally` write. `tcp_server.py` hit the
identical failure in Stage 3 and got the identical fix. But **`workload_udp.py`,
`tcp_client.py` and `udp_sender.py` were all still missing it** — so a run stopped early
would have lost every generator record it had, and "no measurement" would have been
indistinguishable from "sent nothing". All three now carry the same two-line pattern.
Verified by SIGTERM'ing a long flow and a UDP stream mid-schedule: both now leave a
record saying `stopped_by: signal`, with `fidelity_of_attempted` separating a truncated
stream from one that under-delivered.

`WorkloadRunner.read_stats()` had the inverse problem: it built a dict of only the
streams that *had* written stats and then replaced the whole mapping with it, so a stream
that died before writing disappeared from `generator_stats.json` entirely — deleting
exactly the evidence that something had gone wrong.

### Latent defects fixed before they could bite

- **`workload.step_s` was recorded but ignored.** Five places treat the step index as
  seconds (the diurnal argument, the ON/OFF countdown, the arrival horizon, the event
  step, the offered-bps denominator). Any value but 1.0 would have been written into the
  artifact while the diurnal period was silently wrong by that factor. Now refused with
  an explanation rather than half-honoured. Verified: `build()` still reproduces the
  pilot's recorded schedule **byte-identically**.
- **`derivation.json` was overwritten by each `--delta`.** The pilot's copy claimed
  `aggregation_interval_s: 1` while `link_telemetry_10s.csv` sat beside it undescribed.
  Per-delta provenance is now written as well. Relatedly, `link_telemetry_{int(delta)}s`
  collided — 1.0 and 1.5 both became `1` — so two derivations would have overwritten each
  other's table while each wrote its own provenance.
- **`counter_series()` filtered on interface name alone** although the table carries a
  `node` column. Names are unique in every topology used so far, so this has always
  worked; interfaces live in separate namespaces and need not be unique, and
  interleaving two namespaces' cumulative counters would produce arbitrary rates with
  nothing to flag them.
- **A counter going backwards became a negative rate.** Now reported as no measurement
  with a stated anomaly.
- **Later IP fragments were read as carrying a transport header.** Both classifiers took
  the two bytes at the port offset as ports. No current configuration can fragment
  (largest payload 1400 B against a 1500 B MTU), so this is a guard on a configuration
  change — and it returns a distinct `ip_fragment` kind rather than folding into `other`.
- **`load_series()` relied on implicit CSV row order**, and `cross_link` paired two
  series by *list position*. Everything downstream reads consecutive elements as
  consecutive time steps. The file does arrive in order, so the results were correct — by
  coincidence. One bin dropped for an empty utilization would have offset every
  subsequent pair and reported a correlation between different instants, with nothing to
  indicate it. Now sorted explicitly, correlated on shared `bin_index`, with contiguity
  and alignment recorded in the output.
- **`validate_derived.py` asserted "exactly one incomplete bin, and it is the last"** —
  which fails on a window that happens to be an exact multiple of the aggregation
  interval. Correct data, rejected for being tidy. Now "at most one", with the
  position requirement unchanged.
- Crash-on-edge-case fixes: `min(gaps)` formatted eagerly in `validate_workload`
  (fewer than two counter samples), `r["acf"]["lag10"]` indexed directly in the analysis
  CSV writer (series shorter than 11 bins), `pstdev` on a one-element series in
  `cross_link`.
- **Offered load mixed application and wire bytes in one dict.** The UDP layers reported
  wire bps; short TCP reported raw application bytes with no headers and no handshake,
  under the same `mean_offered_bps_in_window` name. They are now named separately, with
  a stated wire estimate (+3.8 % on the pilot). This mattered: the "raise the long-flow
  targets" proposal in the Stage 3 report was reasoned about with these two quantities
  treated as comparable.
- **Two different percentile conventions** in one project — the schedule summary used
  `sorted[int(0.95·n) − 1]`, the analysis used `sorted[round(0.95·(n−1))]` — so p95
  columns printed side by side in the write-up were not comparable. Unified.
- **`EventScheduler` recorded the instant an intervention was *requested*** under a
  comment claiming it was the instant the intervention *happened*. `fail_link()` issues
  two `ip link set down` calls in two namespaces, so the event occupies an interval.
  `actual_offset_s` keeps its meaning so Run 2 stays comparable; `completed_offset_s`
  and `action_duration_ms` now make the width of that interval explicit.

### Two documentation claims that were simply false

- `counters.py` said the recorded timestamp is "the ACTUAL read time". It is taken once
  per tick, before that tick's `/proc` reads, so every interface in a `sample_index`
  shares it. That is the right design — the cadence checks in two validators difference
  the *distinct* `t_run_s` values — but it is not what the docstring claimed.
- `README.md` §9 and this changelog's 2026-09-30 entry both said that normalising the
  artifact CSVs' line endings would "silently invalidate `manifest.sha256`". It would
  not: that digest only ever covered the resolved manifest, never the artifacts, and no
  artifact checksum manifest is written at all. The `-text` decision was still right —
  a recorded artifact has to be byte-exact in its own right — but the stated reason was
  wrong, and it described an integrity guarantee the project does not have.

### Found, understood, and left alone

Three defects are real but were not changed, because changing them costs more than it
buys and the honest move is to state them rather than quietly re-base frozen results:

- **Counter bins are bounded by the last sample at or before each edge.**
  `bin_counters()` uses `at_or_before` for both the start and the end of a bin, so the
  counter interval is the pcap interval shifted back by up to one 100 ms sample at each
  end. For a steady rate this cancels; across a ramp it does not, which is part of why the
  Run 2 transition bin behaves differently from steady state (issue #17). Nearest-sample
  or interpolated edges would halve the expected misalignment — at the cost of changing
  every number already published. Left characterised, not re-based.
- **Two window conventions coexist.** `pcap_reader.read()` treats the window as closed
  `[t0, t1]`; `bin_pcap_egress()` treats it as half-open `[t0, t1)`. They can therefore
  disagree about a packet landing exactly on the closing microsecond. None ever has, and
  re-deriving over the validator's own window still reproduces its bytes to 0.0000 %, so
  the convention is documented rather than unified — unifying it would touch the reference
  parser that three stages of results rest on.
- **No artifact checksum manifest exists** (new issue #23). `manifest.sha256` and
  `manifest_digest.json` both cover the resolved manifest only; nothing detects a modified
  pcap or telemetry CSV. Now stated in `manifest_digest.json` instead of left implied.

### What was deliberately not done

The **Stage 3 pilot was not re-run**. Its statistics are unchanged (0 of 1,794 values
moved) and it remains usable. The tail defect touches the last 2 of 180 bins: excluding
them moves c1's mean by +0.24 % (0.4591 → 0.4602) and MAE/sd by −2 % (0.5147 → 0.5044),
which changes no conclusion. Whether to spend 31 minutes re-running it for a clean tail
is a judgement call, not a correctness requirement.

Nothing committed or pushed.

---

## 2026-09-30 — Stage 2 closed; apparatus frozen for version control

Controlled-event stage complete. `run2_c1_failure_20260930T095742Z` is the authoritative artifact: **PASS 50/50**.

**Result.** c1 fails at +153.7 s; A and B reroute R1→R3→R4. Measured c1 0.312600 → 0, c2 0.312600 → 0, c3 0 → 0.312600, **c4 0.312600 → 0.937800**, standard deviation 0 over 14 pre / 13 post complete bins. Events fired within **0.167 ms** of schedule; configured convergence delay measured 1.999978 s. Clock integrity: realtime 303.000189 s vs monotonic 303.000193 s, skew **−4 µs**. Flow attribution confirms C stayed on c4 throughout, so the c4 rise is rerouted A+B rather than a rate change.

**Reconciliation.** 28–29 of 30 complete bins byte-exact per link; residual ~15 packets concentrated in the transition bin, whole-run 0.0139 % worst against the unchanged 0.5 % gate. Recorded as a **distinct regime** from Run 1 steady-state skew, where the difference oscillated 0–2 packets and returned to exactly zero.

**Apparatus defects found and fixed during Stage 2**, each with a preserved failed artifact as evidence: a realtime clock step that every existing check passed (now detected two redundant ways); a phase origin anchored to a proxy rather than observed transmission (now anchored to kernel `tx_packets`); and `iproute2` ANSI escapes recurring in a second parser.

**Row-granularity evidence.** c4's local history is 14 bins of 0.312600, variance 0 — nothing in it predicts the 3× step. The contemporaneous graph-wide state does contain the cause. This establishes an information-availability difference only; it does **not** establish that a GNN is required, that a graph representation is optimal, or that this generalises. Model selection stays open for Stage 3.

**Documentation.** New: `docs/STAGE_2_CLOSURE.md` (the canonical Stage 2 record), `docs/stage2/run2-results.md`, `docs/stage2/run2-final-summary.json` (machine-readable, measured values).

**Corrections to Stage 1 design docs**, both real errors rather than style:
- `stage1/03` Rule 1 said "use `CLOCK_REALTIME` consistently". Necessary but not sufficient — phase durations are monotonic, and the two diverge when realtime steps. Corrected in place with the mechanism and the fix.
- `stage1/04` Event D predicted "loss and RTT spike on c4". Measured: **zero congestion loss**, mean RTT +0.106 ms. The prediction assumed a bursty workload; the calibration workload is CBR and approximates D/D/1. Recorded as an outstanding prediction, not a confirmed result.

**`.gitignore` rewritten on measured grounds.** Across 35 runs: every run's record (manifest, env, validation, events, ground truth, derived telemetry) totals **3.87 MB**; the packet captures total **2,264 MB**. The default is now to track the record and exclude captures, counters, logs and scratch; captures for a cited run are added deliberately with `git add -f`. Verified: `git add -A` would stage 238 files / 3.56 MB with no captures. Note that `.gitignore` does not affect the 81 `.pcap` files already tracked from the 2026-09-25 commit.

Nothing committed or pushed. No new experiment was started.

---

## 2026-09-30 — Run 2: first controlled behavioural event ✅ PASS 50/50

`run2_c1_failure_20260930T095742Z`. c1 fails at t=153.7 s inside an otherwise unchanged Run 1 workload; A and B reroute R1→R3→R4 and land on the 10 Mbps c4 that already carries C.

**Every prediction met exactly.** Pre-event c1/c2/c4 all `0.312600`; post-event c1/c2 `0.000000`, c3 `0.312600`, c4 **`0.937800`** — the predicted 93.78 % — over 14 pre and 13 post complete bins, standard deviation 0. Events fired within **0.17 ms** of schedule; convergence delay 1.999978 s.

### New files
- `configs/run2_c1_failure.yaml`, `configs/run2_shakeout.yaml` — the event schedule with predictions and expectations written *before* the run.
- `code/run0/validate_run2.py` — pre/post steady states measured separately, transition bins, flow movement per phase, probe-loss reconciliation.

### Modified
- `events.py` — added `EventScheduler`. Deadlines are absolute monotonic instants computed once from window open, not accumulated per tick, so a 300 s run cannot drift an event into the wrong bin. Added `event_type` mirroring `event`; the original key stays because existing artifacts' validators read it.
- `topology_diamond.py` — `fail_link()` takes both interfaces of a core link down in their own namespaces (a real failure: the kernel withdraws the connected /30 and the static route stops being usable); `apply_profile()` installs a different profile on a running network with `ip route replace`, which is atomic per prefix.
- `run0.py` — scheduler fires from inside the existing wait loop, which shortens its sleep to land on the next event deadline; `ground_truth_events.json` written as labels, explicitly not observations.
- `validate_run1.py` — added `events_expected` flag. It weakens no threshold; it disables four checks whose *premise* fails once the network changes mid-run. Verified by re-validating an existing artifact: 33/33, output byte-identical to the stored `validation.txt`.

### Three failed attempts, three distinct defects

**1. The host suspended mid-run.** `CLOCK_MONOTONIC` froze, `CLOCK_REALTIME` jumped +9505 s then +207 s. Since pcap timestamps are realtime, the window recorded 10,016 s containing 303 s of traffic — ~970 phantom empty bins that diluted the post-event mean from 0.9378 to 0.0121. The data was intact; c3 and c4 maxima were exactly 0.312600 and 0.937800.

*Every existing check passed on that artifact.* "Window recorded" only asks `close > open`; "counters monotonic" tests `t_run_s`, which is monotonic by construction and therefore structurally blind to a realtime step. Now recorded both ways with `clock_skew_s`, detected two redundant ways (the window field, and an independent scan of the counter series for realtime/monotonic divergence — the second path works on artifacts predating the field, and is what caught this one). Not repairable: libpcap timestamps cannot be un-stepped, so such a run is made loudly invalid rather than silently averaged.

**2. Generator startup delay under CPU contention — the same fault a third time.** Warm-up exclusion came up short by an identical 2.77 s across all three flows. Host CPU peaked at 37.5 % against 3.9 % on a quiet run, and the generators took 2.77 s to emit their first packet while `t_traffic` was stamped the instant `start_sender()` *returned*.

The lineage: `t0 + 0.5 s` (a nominal guess) → "when `start_sender` returned" (a proxy) → **when packets are observed leaving a sender**, read from the kernel's own `tx_packets`. Each version looked right until something stressed it. Now emits `traffic_observed` carrying the measured startup delay, warns above 1 s, and on timeout falls back to *now* and says so. Measured 25–28 ms when idle. Warm-up exclusion afterwards: **2500/2500 and 1875/1875** — exact, and better than every prior run, which had been quietly absorbing tens of milliseconds of the same error.

**3. Stopped by the user mid-run.** Teardown was clean — zero namespaces, veths, tcpdumps, processes. The 194 MB partial artifact is kept, unedited.

### Measured behaviour worth recording

**The transition bin matches fractional-occupancy arithmetic.** Bin 15 spans 150–160 s with the failure at 153.7 s: c1 carried A+B for 3.7 s of it, predicting 0.37 × 0.3126 = **0.115662**, and measured **0.115662** — six decimal places. c3's rise lags its own event by ~12 ms, which is the cost of executing four `ip route replace` commands and forwarding the first packet. That is a *measured* convergence cost, not an assumed one.

**93.78 % utilization produced almost no queueing.** h1→h3 RTT: pre mean 44.140 ms, post mean 44.246 ms — **+0.106 ms**. p95 44.200 → 44.700, max 44.300 → 45.500. Minimum stayed at exactly 44.100 both sides, confirming the nominal path delay really is unchanged. Zero congestion loss: flow C lost 0 packets throughout.

The reason matters for interpretation: queue growth at high utilization is a property of **burstiness**, not of utilization alone. Three constant-rate flows arrive almost periodically, which is close to D/D/1, where the queue stays near empty even at 94 %. A real network at 94 % with bursty traffic would look nothing like this. **Do not generalise this to "94 % is harmless".**

**PCAP/counter skew concentrates at the link-state change.** 28–29 of 30 complete bins byte-exact on every core link, but bin 15 — the transition bin — carries ~15 packets of skew (c1 −16672 B, c2 −15630 B, c3 +15630 B, c4 +15630 B). Unlike Run 1, the whole-run sum does **not** cancel to zero; it is ±15630 B, ~0.0067 % of the link's traffic and far inside the 0.5 % gate. The signs are consistent: links losing traffic under-capture relative to the counter, links gaining traffic over-capture. A link state change is exactly where the two observation points diverge, so this is expected — but it is a different regime from steady-state skew and is recorded as such rather than folded into the same sentence.

### Row-granularity evidence (issue #14), stated without a verdict
c4's own pre-event history is 14 bins of `0.312600` with **variance exactly 0**. Nothing in it anticipates a 3× step, because the cause is not in c4's past. A graph snapshot at the same instant contains it: c1 → 0 and c3 rising in the *same bin*, c3 and c4 adjacent through R3, the routing profile changed.

This establishes only that the information exists in one view and not the other. It does **not** establish that a graph model would exploit it, that a GNN is required, or that the effect generalises to real networks. Whether a model can use it is a separate experiment.

### Correction to earlier storage guidance
`.git` is **39 MB** while holding the 362 MB of committed captures — header-only captures of near-identical CBR packets compress roughly **9:1** in git. The earlier advice that "every run adds its full size to history permanently" was wrong about magnitude: at this ratio a full run costs ~30 MB of history, not ~300 MB. The delta-compression point still stands (pcaps do not delta well between versions), but the practical cost is an order of magnitude lower than stated.

Nothing committed or pushed — Git policy is still an open decision.

---

## 2026-09-30 — Documentation brought up to date

### `README.md`
Five days and two stages stale — it still claimed Run 1 at 33/33 and listed the derivation pipeline as the next step rather than a completed one. Updated: status table (Part B, the reproducibility rerun, link identification), the Part B results and reconciliation, **the derived schema and why each column exists**, the `derive_run.py` / `validate_derived.py` commands, repository layout (21 modules / 4,478 lines, `derived/`, `.vscode/`), artifact structure with `raw/` vs `derived/` separation, and an editing/version-control section covering the WSL-remote requirement and the `-text` attribute on artifact CSVs.

Known issues gained #12 and #13 as **CLOSED** (direction resolution, phase-deadline anchoring) and #14 as **OPEN and deliberate** (row granularity, with the three options and the reason the decision is being bought with an experiment rather than guessed). Issue #9 was corrected: artifact volume is now 999 MB of PCAP across 191 files, and the captures are in git, so every future run adds its full size to history permanently.

### `INTERVIEW-PREP.md`
Had zero mentions of Part B, the derivation layer or the link sweep. Added section 4b covering the derivation flow, the `orig_len` distinction, why direction must be derived rather than assumed, why capacity is metadata, and the byte-exact reconciliation against an independent implementation.

War stories went from four to seven: the ANSI-escape bug recurring in a second place, the sweep that corrupted the run it was meant to fix, and the latent `t0 + 0.5 s` deadline bias it exposed. The last two are the most useful additions — one is "I broke a passing measurement with my own instrumentation and a pre-change artifact caught it", the other is "a bias survived every gate in four passing runs because nothing had stressed the assumption".

Numbers table refreshed to the current run. Added a hard question on the deliberately-unmade row-granularity decision, and three new entries to "things not to say" — including not describing a zero-variance series as evidence of stability, and not overclaiming byte-exactness without the per-complete-bin qualifier.

Corrected while writing: a claim that the ANSI bug recurred "months later" when the changelog dates show four days.

### `CHANGELOG.md`
Already current — the two 2026-09-29 entries were written alongside the work they describe.

---

## 2026-09-29 — Warm-up link identification: direction no longer depends on luck

Part B could derive direction for only 6 of 12 directed core links, because the MAC↔node binding is learned from ARP and c3/c5/c6 carried no ARP at all. This closes that by making the evidence deterministic instead of incidental.

### New: `probes.identify_links()`
Flushes the neighbour entry on every core-link interface, pings all 12 directed links **concurrently**, then reads each neighbour table back as evidence the exchange actually resolved. Config lives in `probes.link_identification` (`enabled`, `count`, `flush_neighbors`), defaulted in `manifest.py`, and is a no-op on topologies without `core_links`, so Run 0 and Run 0-TC are untouched.

Flushing is the whole point: a warm cache emits no ARP, so a link whose cache was populated during topology build — before tcpdump started — would still yield a capture with no binding in it.

### Two bugs introduced and fixed in the same session

**1. `iproute2` ANSI escapes, for the second time.** Ping reported 0% loss on all 12 links while every peer MAC came back `None`: `lladdr\s+<mac>` does not match when a colour escape sits between them. This is the same failure mode that once made the Diamond-plus path trace report a wrong path while the routing underneath was correct. Stripping ANSI before parsing is now done in both places.

**2. The sweep corrupted the run it was meant to make derivable.** Run sequentially inside warm-up it took **12.5 s against a 5 s warm-up**, delayed the measurement window, and put every per-link rate ~50% low. Parallelising cut it to 0.33 s — and the shakeout *still* failed at 2.3% where the same config passed at 0.409% without it.

The pre-change artifact settled it rather than argument: flow A had 166 more packets excluded than baseline, and 166 packets at 500 pps is 0.33 s — exactly the sweep duration. Cause: flushing neighbour entries **out from under flows already running** stalled forwarding while ARP re-resolved. Fixed by moving the sweep to before traffic starts, where there is nothing to stall and caches are warm before the first workload packet.

### Phase deadlines are now anchored to measured sender start
Found while fixing the above: warm-up and measurement deadlines were computed from `t0 + 0.5 s`, a nominal guess at when senders start. Any growth in setup silently shortened warm-up and moved the window boundary. They now use the measured sender-start time, which made the shakeout *more* accurate than it was before the sweep existed — c1 error 0.089% against a 0.409% baseline.

### Validation
`validate_run1.py` gains two checks, both guarded on the artifact so pre-sweep runs still validate: every directed core link resolved a peer MAC, and the sweep fits its warm-up budget. `validate_derived.py` now treats an unresolved direction as a **hard failure** when the manifest says the sweep ran.

### Results — full Run 1, `run1_diamond_20260929T062930Z` ✅ PASS 35/35
- **12/12 directed core links resolved a peer MAC in 0.329 s** of a 30 s warm-up.
- Derivation: `direction_unresolved: none` — all 12 directions derived from ARP evidence, against 6 of 12 before.
- Per-link error **0.007%** (0.021% on 25 Sept). Warm-up exclusion 14,992 against 15,000 expected. PCAP vs counters byte-exact on 12/12 over the validator's window, skew 0.00 packets.
- Derived workload utilization across all 30 complete bins: mean exactly **0.31260000** on c1, c2 and c4.

### One number that moved, and why
Declared-window PCAP-vs-counter difference rose from 9,378 B to 47,932 B (0.0204%, still far inside the 0.5% gate). It sits **entirely in the final partial bin**, and per-bin analysis explains it: complete bins differ by at most one packet and **sum to exactly 0 B**, the signature of non-atomic observer skew rather than loss. This run's counter cadence was jitterier (0.0395–0.1602 s against a tight 0.0976–0.1022 s), so sample instants fell further from bin edges.

A sample-alignment offset only matters where the rate is *changing*. Mid-run it cancels; at the traffic-stop boundary inside the final bin it does not. That bin is therefore invalid twice over — short, and spanning a rate transition — which is exactly what `bin_complete` exists to mark.

---

## 2026-09-29 — Run 1 reproduced, and Stage 2 Part B: the derivation pipeline

### Reproducibility rerun ✅ PASS 33/33
Re-ran the topology validator on all three routing profiles (14/14 each) and the full Run 1 calibration, four days and a reboot after the original. `run1_diamond_20260929T054658Z`. Per-link error 0.017% (was 0.021%); zero capture drops on 22 interfaces; zero residue.

Two differences worth recording. Counter cadence was *tighter* (0.0976–0.1022 s against 0.0193–0.1807 s). Host CPU was ~6× higher (mean 3.62%, peak 9.28%, against 0.59%/2.13%) — I read source files over the 9P mount while the run was in flight, so some of that is self-inflicted and the honest conclusion is that concurrent access during a measurement run is visible in the metric even when it stays far below the 90% gate.

### New: `code/run0/derive.py`, `derive_run.py`, `validate_derived.py`
First offline derivation pipeline: raw artifacts → directed core-link telemetry.

    PCAP → per-packet records → 10 s bins → rate → utilization
                                     ^
                     kernel counters -+  independent cross-check, not the source

- `pcap_reader.py` gained `iter_packets()`. `read()` is untouched — two validators depend on its exact accounting, so the ~15 lines of header handling are duplicated rather than refactored out from under working code.
- Capacity is read from `core_links[].bandwidth_mbps` and **carried in the output**, never folded away into a ratio. A later experiment changes capacity, and a capacity change must stay distinguishable from a traffic change.
- Direction is preserved: 6 links become 12 directed records, each measured at its **egress** interface so the PCAP figure and the kernel's `tx_bytes` describe the same thing.
- Output lands in `<run>/derived/`. `raw/` is never touched.

### Direction from evidence, and a guess that was removed
tcpdump on `R1-c1` captures both directions, so a per-interface byte total is not a directed measurement. Direction is established by matching each frame's source MAC against the capturing interface's, with the MAC↔node binding **learned from ARP** in the capture itself (sender-IP `10.100.1.1` is `R1-c1` per config).

The first version fell back, when ARP was absent, to picking whichever candidate MAC's packet count best matched the kernel's `tx_packets`. On the silent links that produced obvious nonsense — **both ends of c3 "resolved" to the same MAC**, which is physically impossible. The fallback was deleted rather than tuned. Those directions now report empty PCAP columns and an explicit `direction_unresolved` record; their counter columns are still populated, because `tx_bytes` is directional by construction. Confirmed cause: `arp_ips_seen: []` — c3/c5/c6 carry no ARP at all, because no traffic ever crossed them.

*Actionable consequence:* a future run should generate a probe across every core link during warm-up, so direction is always resolvable from evidence alone and every link has a non-zero baseline.

### Two schema faults the data exposed
1. `pcap_rate_bps` was the **total** physical rate, including probe ICMP, but its name read as the workload rate — an ~0.013% silent overstatement. Split into explicit `_total` and `_workload` pairs.
2. The final bin is short (3.08 s) **and falls after traffic stop**, so it reads near-zero. Added `bin_complete`. Flagged rather than dropped: dropping it would hide that the measurement window and the traffic interval are not the same thing.

### Results
- **41/41 checks pass on both Run 1 artifacts** (15 unit checks on synthetic captures with known lengths and timestamps, 26 known-answer checks).
- Across all 30 complete bins on c1, c2 and c4: workload utilization is **exactly 0.31260000**, standard deviation **0**, error **0.000000%** against theory.
- PCAP vs kernel counters: **30/30 bins byte-exact on every loaded link**, summed difference **0 B**. The whole-window 9,378 B discrepancy sits entirely in the final partial bin, where the counter's sample-aligned span does not coincide with the bin edges.
- Derivation is deterministic: repeated runs produce a byte-identical CSV.

### Reconciliation with the existing validator
The independent numbers differed from `link_attribution.json` by 0.0293%. Cause, found rather than assumed: the two use **different measurement windows**, both defensible. This pipeline uses the declared window in `measurement_window.json`; `validate_run1.py` narrows it to the first and last in-window *counter sample* — the Run 0-TC alignment fix.

Rather than widening a tolerance to absorb it, the validator now re-derives over the validator's own window. It reproduces its byte totals **exactly**: c1 234,401,026 vs 234,401,026, c2 234,409,362 vs 234,409,362, c4 117,202,076 vs 117,202,076, all 0.0000%. The window definition is proven to be the entire difference.

### Run 1 is a fixture, and the data says so
Across the 30 complete bins the c1 series is the same value 30 times. A persistence predictor has a mean absolute error of **exactly 0.0**. This is a unit test for the pipeline, not a forecasting dataset, and it is recorded here so no later reader mistakes a constant for a result.

---

## 2026-09-25 — Raw captures brought into version control (reversal)

### `.gitignore`
- Removed the `*.pcap` / `*.pcapng` exclusion added earlier the same day. All 81 captures — **362.4 MB** — are now tracked.
- **Why the reversal:** the exclusion optimised for clone size, which is the wrong thing to optimise for here. The captures are the project's ground truth. Every byte-accounting result, every per-link attribution, the entire non-atomic-observer-skew investigation — all of it is checkable *only* against the raw packets. Committing the conclusions while leaving out the evidence makes the record unfalsifiable, which for a measurement project is worse than a large repository.
- **Cost, accepted knowingly:** a full clone is now ~372 MB, and pcaps neither diff nor delta-compress, so every future run adds its full size to history permanently. Git LFS is the migration path if that becomes painful. Largest single file is 30.9 MB, inside GitHub's 100 MB hard limit and below the 50 MB warning threshold.
- `.gitattributes` already marked `*.pcap binary`, verified with `git check-attr` before pushing: `text: unset, binary: set`. Git performs no conversion on them.

---

## 2026-09-25 — Version control and editor configuration

The project had **no version control at all** — ~3,300 lines of working apparatus, five stages of documentation and 19 run artifacts living in exactly one place, on a virtual disk, on one machine. A single `wsl --unregister` would have ended it.

### New files
- `.vscode/settings.json` — pins the interpreter to `/usr/bin/python3` and adds `/usr/lib/python3/dist-packages` to the analysis path, because Mininet is installed system-wide via apt and *not* in a venv. Excludes `raw/pcap/**` and `raw/counters_100ms/**` from search (a project-wide find otherwise crawls 362 MB), while deliberately leaving `manifest.yaml`, `env.json`, `validation.txt` and `link_attribution.json` searchable — cross-run grep over those is how runs get compared.
- `.vscode/tasks.json` — the four run commands as tasks. The **default** build task is the cheap topology check, not a full run: a 6-minute run that writes a ~300 MB immutable directory should not be one keystroke away from an accidental Ctrl+Shift+B.
- `.vscode/extensions.json` — recommends `ms-vscode-remote.remote-wsl`. Without it VS Code opens the project over a `\\wsl.localhost` share, with Windows Python and a PowerShell terminal, and every `mininet` / `fcntl` / `pwd` import resolves as an error.
- `.gitignore` — excludes `*.pcap` only: 362 MB across 81 files, **97% of the tree**. The captures stay on disk and are never deleted; they are simply not in version control. Everything needed to *interpret* a run is committed — resolved manifest, `env.json`, validation output, link attribution, the 100 ms counter series, capture and window statistics.
- `.gitattributes` — see below. This one is load-bearing.

### Bug caught before the first commit: EOL normalisation would have rewritten the artifacts

The first `.gitattributes` used a blanket `* text=auto eol=lf`. Staging then printed 28 warnings of the form *"CRLF will be replaced by LF the next time Git touches it"* — all of them against files under `experiments/runs/`.

The artifact CSVs are written by Python's `csv` module, which terminates lines with **CRLF** per RFC 4180. Blanket normalisation would have stored LF blobs, so any clone would contain artifacts differing byte-for-byte from the run that produced them. The record would still *look* fine — which is what makes it dangerous. *(Corrected 2026-10-05: this entry originally added "and the digests in `manifest.sha256` would have stopped meaning anything". That was false. `manifest.sha256` covers only the resolved manifest and never covered the artifacts, so no digest would have detected the rewrite — which makes the case for `-text` stronger, not weaker: nothing else was watching.)*

Fixed with `experiments/runs/** -text`, disabling EOL conversion for that subtree while source and docs stay LF. Verified rather than assumed: SHA-256 of the staged blob compared against SHA-256 of the file on disk for 8 artifact CSVs — all identical — and the blob confirmed to still carry CRLF terminators while `run0.py` and `README.md` carry LF.

### Repository
`git init` (Linux git inside WSL, so file modes and line endings are native), 467 files, 10.1 MB staged. Pushed to **`Adarsh6566/adaptive-network-intelligence`**, private.

The push must be run by **Windows** git over `\\wsl.localhost`, not by git inside WSL: WSL still has no outbound TCP (confirmed again here — `/dev/tcp/github.com/443` times out), the same Trellix-related condition that forced the offline `.deb` install during environment setup. Commits are made inside WSL; only the network step crosses to Windows.

---

## 2026-09-25 — Documentation

### `README.md`, `CHANGELOG.md`, `INTERVIEW-PREP.md`
- Rewrote `README.md`: it still claimed "Stage 1, design only, no implementation", which was five stages stale.
- Added this changelog and an interview study guide.

---

## 2026-09-25 — Run 1: Diamond-plus calibration ✅ PASS 33/33

Three deterministic CBR UDP flows on the validated topology. **Per-link error ≤ 0.021%.**

### New files
- `configs/run1_diamond.yaml` — Run 1 config; `extends: diamond_plus.yaml` so the topology is defined once.
- `configs/run1_shakeout.yaml` — 5 s + 15 s variant; finds bugs in 25 s instead of 5.5 min.
- `code/run0/validate_run1.py` — per-link attribution validation (296 lines).

### Modified
- `manifest.py` — added `_derive_flows()` normalising traffic into a `flows` list (a bare `traffic:` block becomes a one-element list, so Run 0 configs keep working); derives per-flow expectations and a `link_expectations` map from each flow's *declared* `expected_core_links`. Added `_load_with_extends()` for config inheritance: mappings deep-merge, lists replace wholesale.
- `traffic.py` — multi-flow: one sender + one sink process per flow, per-flow stats files, offered-load rows tagged by flow. `sender_alive()` now means *every* sender is alive, because one dying mid-run would skew link accounting rather than merely reduce it. Added `_host_ip()` — a multi-interface node's `.IP()` is whichever interface Mininet happens to consider first.
- `run0.py` — topology class, expected interfaces and validator are now all selected from config, so one runner drives both Run 0 and Run 1. Multi-probe support. README builder made flow-aware.

### Bugs found by the 25-second shakeout
1. **tcpdump exited 1 on all 17 router interfaces.** `CaptureManager` was being handed `net.hosts`, which on Diamond-plus contains only h1–h5. Router interfaces fell through to a root-namespace `subprocess`, where `R1-c1` does not exist. Fixed by passing `net.node_lookup()`.
2. **`KeyError: 'sender'`** in the README builder, which still assumed a single `traffic` block.

### Investigation: PCAP vs counters, −1042 bytes on R2-c1
Two hypotheses were formed and **both were wrong**; the data settled it.

- *Hypothesis 1 — window boundary race.* Refuted: the last packet was 1.9 **seconds** before the window end, and the offset survived moving either boundary.
- *Hypothesis 2 — a packet captured but not counted.* Refuted: over the whole capture the two agreed **exactly** (diff = 0), with zero drops and zero errors on every interface.
- *Actual mechanism*, found by instrumenting the cumulative difference per counter sample: it **oscillates between 0, −1042 and −2084 throughout the run and returns to exactly 0**. The kernel counter increment and the libpcap timestamp for a packet are not atomic with respect to each other; at 750 pps a packet crosses c1 every 1.33 ms, so 0–2 packets always sit between "counted" and "captured". Whether a window boundary lands on a moment of zero skew is luck — Run 0-TC's byte-exact result was real but *fortunate* with only 4 interfaces.

**Validation change, stated openly:** the hard gate is the project's pre-existing Stage-1 rule (**≤ 0.5%**, unchanged) plus a **new** bound on skew in packets (≤ 3/interface; worst observed 0.07). Byte-exactness became a reported statistic. This removed an extra gate added in Run 0-TC that over-specified beyond both the project's own criterion and what non-atomic observers can guarantee. Not a threshold relaxed to force a pass — worst observed was 0.00006%.

### Results
| Link | Flows | Meas. packets | Meas. Mbps | Util | Error |
|---|---|---|---|---|---|
| c1 | A+B | 224,953 / 225,000 | 6.1908 | 0.3095 | 0.021% |
| c2 | A+B | 224,961 / 225,000 | 6.1911 | 0.3096 | 0.017% |
| c4 | C | 112,478 / 112,500 | 3.0955 | 0.3095 | 0.020% |

Per-flow on c1: A = 149,969, B = 74,984, **C = 0**. On c4: A = 0, B = 0, **C = 112,478**.
0 capture drops on 22 interfaces · CPU peak 2.128% · RTT min 44.083 / 24.069 ms.

---

## 2026-09-25 — Diamond-plus topology ✅ PASS 14/14 × 3 profiles

### New files
- `configs/diamond_plus.yaml` — 5 routers, 6 core links, 5 access links, full addressing table, three routing profiles, validation expectations.
- `code/run0/topology_diamond.py` — `DiamondPlusNet(Run0Net)` and `LinuxRouter(Node)`; static-route installation; `trace_path()` which walks `ip route get` hop by hop.
- `code/run0/topo_check.py` — topology-only runner with `--profile` and `--cli`.

### Modified
- `topology.py` — two one-line changes to make `Run0Net` subclass-friendly without altering its behaviour: a `node_lookup()` hook, and a `None`-guard on `switch_node` for switchless topologies.
- `manifest.py` — skip traffic-expectation derivation when a config has no traffic block.

### Design decisions
- **Subclass, not rewrite.** `discover_interfaces()`, `tc_config_snapshot()`, `verify_expected_interfaces()` and `stop()` are topology-agnostic and inherited unchanged.
- **Interface names are assigned** (`R1-c1`, `R4-a3`) rather than left to Mininet auto-numbering, then verified against the kernel. Better than Run 0's "discover, never assume" — the name now encodes its link id.
- **`trace_path()` over `traceroute`** — needs no extra package, does not depend on ICMP time-exceeded, and reads the actual FIB.
- **Static routes over OSPF** — protocol convergence timing is an uncontrolled variable, and inferring "when did the route change" from telemetry is circular for this project.

### Bug: path trace reported `h1 -> h3` instead of hopping through routers
**The routing was correct all along.** `iproute2` colourises when it believes it has a terminal, and Mininet's `node.cmd()` gives it one — so `raw.split()` produced `'\x1b[0mvia'` instead of `'via'` and the next-hop branch never matched. It was also littering `routing_tables.json` with escape codes. Fixed by stripping ANSI at the boundary.

> The topology-validation step earned its keep by catching a broken **instrument**, not a broken network.

### Also
- `ping_count` 3 → 6, and the validator now records min/avg/max RTT. A 3-probe average is dominated by first-packet ARP (`max ≈ 2 × min`); `min` is the clean propagation figure.

### Results
RTT minima matched theory exactly: `primary_r2` 44.201 ms (theory 44), `alt_r3` 44.287 (44), `alt_r5` 104.297 (104), h5→h3 24.17 (24), h1→h2 4.11 (4). 18 directed host pairs at 0% loss on every profile. `tc` confirmed on all 12 core interfaces.

### Known limitation left open
HTB prints `quantum of class ... is big. Consider r2q change.` on the 100 Mbps access links (default `r2q=10`). A warning, not an error; access links are deliberately non-bottleneck. Left untuned rather than changed blind.

---

## 2026-09-25 — Apparatus hardening ✅ both regressions PASS

Closed the two issues Run 0-TC left open.

### New files
- `code/run0/probes.py` — ping RTT collector. `raw/probes/` had existed as an **empty directory since Run 0**: created by `mkdir`, never written to. The delay verification depended on it.
- `code/run0/host_metrics.py` — CPU/memory sampler. `raw/host_metrics/` was empty for the same reason.

### Modified
- `udp_sender.py` — added `--src-port`; binds when non-zero. Previously the socket was never bound, so the kernel assigned an ephemeral port at first send and the 5-tuple changed every run (38631, 56215, 37811 observed). Configured **5101**, deliberately below the Linux ephemeral range (32768–60999) so it cannot collide.
- `udp_sink.py` — SIGTERM/SIGINT handler plus an unconditional `finally` write. It was being terminated at teardown with no handler, so `sink_stats.json` was never written and the receive-side cross-check was silently unavailable.
- `run0.py` — **`measurement_window_open` moved to after warm-up.** Traffic genuinely runs `warmup_s + duration_s`; `duration_s` now means the *measurement* duration. Added `warm_up_start`/`warm_up_end` events and a shared `_wait_until()` supervising both phases. The probe now starts at window open so every RTT sample is in-window.
- `traffic.py` — `offered_load.csv` records warm-up intervals too, with `phase` and `in_measurement_window` columns. Omitting them would misrepresent what the network was carrying.
- `manifest.py` — `warmup_s` default 30, `traffic.source_port` default 0.
- `validate.py` — new checks: source port read from the PCAP 5-tuple, and warm-up exclusion verified from packet **timestamps** rather than inferred from config.

### Evidence
Source port 5101 observed on all four interfaces. Warm-up exclusion: Run 0 9,000 → 6,001 in-window (2,999 excluded, 3,000 expected); Run 0-TC 45,000 → 29,972 (15,028 vs 15,000). Byte-exact PCAP/counter agreement **did not regress** — 0 diff on 4/4 in both runs.

### Known characteristic
The window-open instant is resolved by a 0.5 s supervision loop, so it can land tens of milliseconds past the nominal boundary — ~28 packets (0.09%) at 500 pps. Inside the ±2% check; the loop granularity is the knob if exact alignment is ever needed.

---

## 2026-09-25 — Run 0-TC: TCLink calibration ✅ PASS 41/41

### New files
- `configs/run0_tc.yaml` — TCLink at 20 Mbps / 10 ms, 500 pps.

### Modified
- `topology.py` — `link.type: tclink` selects `TCLink` with HTB bandwidth + netem delay/loss; `max_queue_size` set explicitly because netem's default limit of 1000 silently tail-drops. Added `tc_config_snapshot()`, which reads qdisc/class state back from the kernel — running below capacity cannot demonstrate a bandwidth cap, but reading `rate 20Mbit` off the HTB class can.
- `manifest.py` — `capacity_bps` as explicit ground-truth metadata, plus derived `expected_utilization` and `expected_rtt_ms`.
- `run0.py` — quiet period and explicit measurement window; **stop order reversed** (see below).
- `validate.py` — TCLink checks, RTT check, CPU validity, window-aligned comparison.
- `pcap_reader.py` — optional time-window filter; tracks max timestamp inversion.
- `configs/run0.yaml` — `output.root` still pointed at the old `/root/ani` path.

### Prediction made before running, and confirmed
TCLink applies its parameters to **both** interfaces of a link and netem acts on **egress**, so a packet crosses two shaped egress points per direction on `h1 — s1 — h2`. **Predicted RTT = 4 × 10 = 40 ms, not 20.** Measured **40.119 ms**. Had Mininet shaped only one interface per link it would have been ≈20 ms.

### Fix: stop ordering (issue #1 — CLOSED)
Run 0 stopped the counter sampler **before** tcpdump, so tcpdump kept capturing after the final counter read — the 110-byte mismatch on `s1-eth1`. Three changes together: stop order reversed to traffic → probe → **captures** → sampler; a 1.0 s quiet period so nothing is in flight across the boundary; and an explicit measurement window with the comparison aligned to actual counter-sample instants. Result: **0-byte agreement on 4/4**, verified twice.

### Diagnosed rather than tolerated
- **196-byte offset, identical on all four interfaces.** The first in-window counter sample landed 99.6 ms after `window_open` — just under one sampling interval — while the pcap window began at `window_open`. That sliver held exactly 2 × 98-byte ICMP packets. Fixed by aligning the pcap window to *actual counter sample timestamps*; verified against the recorded artifact before implementing: 196 → 0.
- **2 non-monotonic pcap timestamps**, both 1.0–1.2 µs, both on ICMP. Request and reply traverse different CPUs and are timestamped within the same microsecond, so ring-write order can invert. The check was binary when its real purpose is catching **clock steps**, which show as milliseconds; it now tests inversion *magnitude* against 1 ms.
- **Utilization 0.1988 vs 0.2084 theoretical** — fully explained: the window spans 62.900 s containing 60 s of traffic. `0.2084 × 60/62.900 = 0.1988`, matching to four decimals. The validator now compares against the duty-cycle-scaled expectation at ±3% instead of the raw figure at ±10%.

---

## 2026-09-25 — Run 0: plumbing validation ✅ PASS 30/30

First implementation. `h1 — s1 — h2` (LinuxBridge, no controller), one CBR UDP flow, 1000 B × 100 pps × 60 s.

### New files (13 modules)
`run0.py`, `manifest.py`, `env_record.py`, `topology.py`, `traffic.py`, `udp_sender.py`, `udp_sink.py`, `capture.py`, `counters.py`, `events.py`, `tabular.py`, `pcap_reader.py`, `validate.py`; `configs/run0.yaml`, `configs/run0_shakeout.yaml`.

### Design decisions
- **Counters via `/proc/<pid>/net/dev`**, not `/sys/class/net/` — namespace interfaces are invisible to root's sysfs, and this is a plain file read with no shell round-trip per sample. Matters far beyond Run 0: in Diamond-plus *every* monitored interface is in a namespace.
- **Never trust exit codes** — parse tcpdump stderr for capture/drop statistics, and validate from artifacts.
- **`tabular.write_table()` isolates the output format**, so the eventual Parquet swap is one function.
- **Output on WSL-native disk** — `/mnt/c` measured at 33 MB/s vs 1.2 GB/s, and slow writes cause tcpdump drops.

### Headline result
Predicted 1042 wire bytes/packet on paper; PCAP reported exactly **6,252,000 bytes** on all four interfaces, with kernel counters matching to **0 bytes** on three of four. Zero capture drops.

### Bugs found by the 10-second shakeout
1. **Sink never wrote its stats** — SIGTERM'd at teardown with no handler.
2. **Phantom residual process** — `pgrep -c -f 'mininet:'` reported 1 after a clean teardown; it was matching the `sh -c` wrapper running the check itself. Fixed with the bracket trick `[m]ininet:`.

---

## 2026-09-25 — Environment: offline package installation

WSL2 has **no outbound TCP** on this machine. Diagnosed systematically:

- ICMP works (ping 8.8.8.8, 0% loss); DNS resolves; loopback TCP works; **every** outbound TCP times out, including to a listener on the Windows host one hop away.
- No `iptables`/`nftables` inside WSL; no proxy env vars; no apt proxy config; Windows Defender and the Hyper-V firewall both default-Allow outbound.
- The same destination succeeds from Windows and fails from WSL simultaneously.
- The failure survived a full `mirrored` → `nat` networking-mode change, which replaced the entire virtual topology.
- **Trellix Endpoint Security** is the registered Windows FirewallProduct. Strong circumstantial evidence, stated as such — everything else was positively excluded, but the only way to prove it is to take it out of the path.

**Resolution:** download `.deb` files on Windows, verify SHA-256, copy to WSL-native disk, `dpkg -i`. Dependency closure resolved by parsing the real Ubuntu `Packages` indexes (74,521 binary packages) against the actual 544 installed + 193 virtual packages. **15 packages, 2.06 MB, zero unresolved.** Two transient 502s on first download, resolved on retry with hash verification proving byte-identical content.

### Corrections to earlier guidance
- **LinuxBridge is `lxbr`, not `lb`.** This build accepts only `['user','ovs','ovsbr','ovsk','ivs','lxbr','default']`.
- **`--controller none` is required** — Mininet's default controller lookup searches for a binary that ships with Open vSwitch, which was deliberately excluded.
- **`mn` returns exit code 0 even when it throws and aborts**, because its cleanup handler succeeds. Parse output for `*** Results: ... 0% dropped`; never trust `$?`.

Documented in `docs/environment/offline_packages.md`.

---

## 2026-09-25 — Stage 2 Part A: first controlled run design

`docs/stage2/A-first-controlled-run.md` — the framing that Run 0 is an **instrument-calibration run, not a data-collection run**. Its deliverable is three calibration constants (wire-overhead factor, PCAP-vs-counter offset, baseline capture-drop rate), not a dataset.

Key principle established: *you cannot debug a measurement pipeline against unknown data.* Calibration traffic is designed so different bugs fail differently — additivity (shared link), capacity normalisation (different-capacity links at equal utilization), routing (links that must read zero), direction (reverse must be small but non-zero).

---

## 2026-09-24 — Stage 1: testbed design

`STAGE1-DESIGN.md` plus five documents in `docs/stage1/`.

### Decisions
- **Mininet, chosen with its boundary stated** — not because it is realistic, but because it is the cheapest environment providing real protocol stacks, real tooling, total observability, a shared clock and scripted interventions at once. A simulator would force us to invent a model of how telemetry fails, and then findings about missingness would be findings about our invention.
- **Diamond-plus topology** designed: c4 at half capacity so a link failure congests a link that did not fail; h5 on R3 so transit and local traffic mix.
- **Core links at 20 Mbps, not 1 Gbps.** The target is *utilization*, a ratio — identical normalized dynamics at ~40× less data and far better Mininet fidelity.
- **Sample counters at 100 ms and treat Δ as a derived parameter** — cumulative counters aggregate losslessly, so one run supports Δ ∈ {1, 5, 10, 30, 60} s.
- **Inject a compressed diurnal cycle**, without which `seasonal-naive` has no period to exploit and half the baseline ladder is untestable.
- **Mininet is not bit-for-bit reproducible.** The claim is "statistically reproducible under a fixed configuration and seed", and the run-to-run noise floor must be *measured*.

---

## 2026-09-21 — Stage 0: conceptual foundation

`STAGE0-FOUNDATION.md` plus four documents in `docs/stage0/`.

### Framing corrections made to the original problem statement
- **"Future network state" was not a definition.** In the control-theory sense the true state includes every queue occupancy and congestion window — unobservable. Replaced with an *observed state* explicitly relative to a measurement configuration and time granularity.
- **Measured throughput is a closed-loop outcome, not demand.** TCP regulates its own rate; a saturated link reads ~100% whether offered load is 1.01× or 5× capacity.
- **The original research question was near-tautological.** "An adaptive model beats a static model under drift" is true by construction. Sharpened to the *masquerade* question, which can be answered no.
- **Missingness is not one thing.** MCAR / MAR / **MNAR** — the realistic case, where the collector drops polls precisely when load is highest, so the lost samples are systematically the high ones.
- **MAPE excluded.** Link utilization approaches zero at night, so percentage error degenerates. MASE and skill-vs-seasonal-naive instead.
- **Adaptation must be compared against periodic retraining at matched compute**, not against no adaptation.

### Outputs
Primary research question, 5 secondary questions, **5 falsifiable hypotheses** (H3 and H4 written so they may well come out false), definitions of state / behavior / observability / drift, candidate prediction targets with a recommendation, evaluation metrics, research landscape, scope boundaries, and a prioritised learning list.

**Explicitly flagged and still open:** the research-landscape section contains **no citations** and must be verified by a real survey.
