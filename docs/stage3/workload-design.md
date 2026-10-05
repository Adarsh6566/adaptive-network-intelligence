# Stage 3 Part A — Workload Design

**Status:** pilot executed; measured characteristics in §7.
**Config:** `configs/workload_v1.yaml` (shakeout: `configs/workload_shakeout.yaml`)
**Apparatus:** Stage 1–2 frozen baseline, unchanged except where §9 states otherwise.

A **controlled synthetic workload with realistic traffic characteristics.** Not a
reproduction of Internet traffic, and not claimed to be representative of real
networks. Its generating process is fully specified, seeded and recorded.

---

## 1. Purpose

Produce traffic suitable for the prediction stage: temporal structure a model can
learn, burstiness, flow-level variability, closed-loop (TCP) behaviour, and enough
residual uncertainty that the trivial predictor is not already optimal — while
keeping the generating process known so that any later result can be attributed.

No model is built here. No model performance influenced any choice below.

## 2. Why the Stage 2 workload was insufficient

Stage 2 used three constant-rate UDP flows deliberately: the question was whether the
*instrument* worked, and constant demand is the only demand checkable by hand. It
succeeded completely, and that success is the problem.

| | Stage 2 (Run 1) | needed for prediction |
|---|---|---|
| Utilization per complete bin | exactly `0.31260000` | varies |
| Standard deviation | **0** | non-zero |
| Persistence MAE | **exactly 0.0** | non-trivial |
| Protocol | UDP only, open-loop | TCP present, closed-loop |
| Flow count | 3, fixed | many, varying |
| Periodicity | none | learnable, imperfectly |

A series with zero variance is predicted perfectly by a constant. Run 2 adds one
discontinuity — one more than zero, still not a forecasting problem.

## 3. Workload layers

Seven independently seeded layers on the **unchanged** Diamond-plus topology,
routing profile `primary_r2` fixed throughout.

| Layer | Mechanism | Purpose |
|---|---|---|
| **A** background | 4 low-rate UDP streams, seeded per-step jitter | non-empty network, a floor on every loaded link |
| **B** diurnal | per-step multiplier applied to A, C, F | periodic structure a seasonal baseline can learn |
| **C** burst | 5 ON/OFF UDP sources, Pareto ON, exponential OFF | clustered bursts of varying length |
| **D** short TCP | Poisson arrivals, lognormal sizes, real connections | flow-level variability, closed-loop behaviour |
| **E** long TCP | 4 persistent, application-paced connections | sustained load that competes with D |
| **F** controlled UDP | 3 CBR streams | a known-demand anchor that stays arithmetically checkable |
| **G** probes | existing 1 Hz ping, 2 paths | RTT, unchanged from Stage 2 |

### Link coverage, and a structural limit worth stating plainly

Under `primary_r2`: `h1/h2→h3/h4` crosses **c1,c2**; `h5→h3/h4` crosses **c4**;
`h1→h5` crosses **c3**. R5 hosts nothing, so **c5 and c6 cannot carry workload** —
4 of the 12 directed series are empty by construction, not by oversight.

Worse for analysis: **every flow crossing c1 also crosses c2**, so those two series
are identical by routing. Of four loaded links there are **three distinct demand
compositions** (c1≡c2, c3, c4), and a c1–c2 correlation near 1.0 is a property of the
routing rather than a finding about the workload. The layers are spread across those
three compositions precisely so the cross-link structure is not one common-mode
signal.

### Distribution choices, and why

**Pareto ON durations (α = 1.4, x_m = 3 s, truncated at 120 s).** Not chosen because
heavy tails sound realistic. The reason is mechanical: superposing ON/OFF sources with
heavy-tailed ON periods produces long-range-dependent aggregate traffic, which is how
burstiness survives aggregation instead of averaging away. α in (1, 2) gives a finite
mean and infinite variance — clustered bursts of widely varying length. Mean ON =
αx_m/(α−1) = 10.5 s.

Truncation is not cosmetic: with infinite variance a single untruncated draw can exceed
the run length and turn one source into a constant.

**With 5 sources over 1800 s this will not produce textbook self-similarity, and no
such claim is made.** Whether burstiness appears at this scale is measured in §7.

**Lognormal transfer sizes (median 60 kB, σ = 1.3, truncated 2 kB–4 MB).** Measured
web object sizes are approximately lognormal over the body; the real tail is often
heavier. A known simplification, not an oversight.

**Poisson arrivals (2.5/s).** The standard null model for independent session starts.
It gives no arrival clustering of its own — any clustering in the measured series comes
from layers B and C, which is the intended separation.

**Long TCP is application-paced, not greedy.** An unpaced bulk flow takes all spare
capacity and pins the link near 100%, which would destroy the middle-utilization
regime and make the artifact enormous. Paced, the flow is still closed-loop: when a
diurnal peak and a burst coincide it will not achieve its target, and TCP's response is
the behaviour worth capturing. Pacing is a byte budget per 100 ms window, so a stalled
flow cannot bank credit and then burst to catch up.

## 4. Seed architecture

The repository had **no** seed derivation convention: `run.seed` was one integer used
only for UDP payload bytes. A single shared RNG would make every layer's draws depend
on every other layer's call order, so changing one layer's flow count would silently
change an unrelated layer's burst pattern.

```
master_seed (run.seed = 20261003)
  └─ sub_seed(master, name) = BLAKE2b("<master>:<name>")[:8] & (2^63-1)
       background · diurnal · burst · short_tcp · long_tcp · udp · probe · event · payload
          └─ stream_seed(master, name, index)   per-stream, order-independent
```

Derivation is **by name, not position**, so adding or reordering layers cannot disturb
the others. BLAKE2b rather than `hash()` because `PYTHONHASHSEED` randomises str
hashing per process, and the senders are separate processes — a seed differing between
parent and child would be the worst kind of irreproducibility.

All sub-seeds are written to `raw/workload_schedule.json` so a run is reproducible from
the artifact alone.

**What is reproducible:** the schedule, exactly — identical per-second rates, transfer
sizes, start offsets, ON/OFF timelines. **What is not:** the packet stream.
Kernel scheduling, TCP's own timing and veth queueing vary between runs. Claiming
packet-level determinism would be false.

## 5. Pilot design

| | |
|---|---|
| Warm-up | 60 s (longer than Stage 2's 30 s: TCP needs to reach steady state) |
| Measured | 1800 s (30 min) |
| Diurnal period | 600 s → **3 cycles** in-window |
| Quiet period | 2 s (longer than Stage 2's 1 s: TCP must drain) |
| Processes | 12 UDP streams + 8 TCP servers + 3 short-TCP clients + 4 long flows |
| Topology intervention | **none** |

Three cycles is the minimum that lets a seasonal baseline see a repeat and still be
checked on a held-out cycle.

**Demand is precomputed.** The whole schedule is built from config + seeds *before* the
run and written to the artifact; the senders are dumb replayers. This keeps intended
demand a recorded **input** rather than something only knowable afterwards by
inspecting what happened — the same principle as Stage 2's `offered_load.csv`, extended
to a stochastic workload.

A 2-minute shakeout (`workload_shakeout.yaml`, diurnal period compressed to 30 s)
verifies the machinery before the pilot. It is explicitly **not** a statistical
characterisation: a 100 s window gives 10 bins at Δ=10 s.

## 6. Controlled workload event

One intervention: `workload_intensity_change` at **+903.5 s** after window open —
mid-window, deliberately off a 10 s bin boundary.

```
scale   1.6x
layers  background, burst, udp_controlled   (the open-loop layers)
fixed   topology · routing · capacities · delays · complete observability
```

TCP layers are **not** scaled: their rate is decided by the network, so scaling their
"demand" would conflate offered load with achieved throughput.

Realised by the precomputed schedule — every affected stream's per-step rate was
multiplied from the event step onward before the run began. The runtime action is
therefore a **label**, not a reconfiguration: nothing happens at that instant except
the recording of a timestamp on the same clock as the packets. Reconfiguring live
senders would make the offered-load record disagree with what was sent.

Expected qualitative effect, stated before the run: utilization steps up on c1, c2, c3
and c4; the TCP layers yield some throughput as queueing rises, so **total** link load
should increase by less than 1.6×. A prediction, not a measurement.

Deliberately **not** combined with the c1 failure. This isolates a demand change from
the structural change Run 2 already covered.

## 7. Measured workload characteristics

Measured by `code/run0/analyze_workload.py` from the derived telemetry and the
capture; written to `analysis/workload_summary.json` and `.csv`.

**Pilot:** `s3pilot_workload_v1_20261005T045156Z` · 3.1 GB · validation **PASS 27/27** ·
window 1804.000 s realtime vs 1804.000 s monotonic, clock skew **−4 µs** · 3.007
diurnal cycles in-window.

### Per-link utilization, Δ = 10 s (180 bins, loaded direction)

| Link | mean | sd | p05 | p50 | p95 | max | >50% | >70% | >90% |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| c1 R1→R2 | 0.4591 | 0.1237 | 0.2879 | 0.4402 | 0.6875 | 0.7713 | 30.6% | 3.9% | 0% |
| c2 R2→R4 | 0.4591 | 0.1237 | 0.2878 | 0.4402 | 0.6868 | 0.7707 | 30.6% | 3.9% | 0% |
| c3 R1→R3 | 0.4149 | 0.1340 | 0.2283 | 0.3863 | 0.7276 | 0.7790 | 21.1% | 5.6% | 0% |
| c4 R3→R4 | 0.4690 | 0.1814 | 0.2217 | 0.4226 | 0.8270 | 0.9540 | 35.6% | 12.2% | 2.8% |

No saturation anywhere; c4, the bottleneck, reaches 0.954 and spends 2.8% of bins
above 0.90.

### Temporal structure

| Link | acf1 | acf3 | acf5 | acf10 | acf30 (300 s) | acf60 (600 s) | acf90 (900 s) |
|---|---:|---:|---:|---:|---:|---:|---:|
| c1 R1→R2 | 0.769 | 0.644 | 0.593 | 0.389 | **−0.315** | **+0.313** | −0.291 |
| c3 R1→R3 | 0.787 | 0.734 | 0.595 | 0.361 | **−0.181** | **+0.316** | −0.283 |
| c4 R3→R4 | 0.733 | 0.672 | 0.601 | 0.325 | **−0.196** | **+0.264** | −0.264 |

Strong short-lag autocorrelation decaying smoothly, a trough near the half-period and
a **recurrence peak at 560–610 s against the configured 600 s** — recovered by a blind
local-maximum search, not by being told the period.

### Persistence — arithmetic, not a model

| Link | sd | persistence MAE | MAE / sd |
|---|---:|---:|---:|
| c1 R1→R2 | 0.1237 | 0.0636 | **0.515** |
| c3 R1→R3 | 0.1340 | 0.0672 | **0.502** |
| c4 R3→R4 | 0.1814 | 0.1012 | **0.558** |

At Δ=1 s: 0.42–0.56. The one-step change is about half a standard deviation, so
persistence is a **real but beatable** baseline — neither trivially optimal nor useless.

### Cross-link structure (reported, not targeted)

```
c1 ~ c2            +1.0000    STRUCTURAL: identical traffic under primary_r2
c1 ~ c3            +0.6921
c1 ~ c4            +0.6715
c3 ~ c4            +0.6656
forward ~ reverse  +0.27 to +0.38   (TCP ACKs tracking forward data)
```

The three distinct compositions correlate at 0.67–0.69: shared diurnal driver, distinct
burst and flow composition. Informative rather than degenerate.

### Protocol mix, from the capture

| Link | TCP bytes | UDP bytes | control | packets |
|---|---:|---:|---:|---:|
| c1 | 0.5332 | 0.4667 | 8.5e−05 | 1,297,903 |
| c3 | 0.3972 | 0.6028 | 0 | 1,407,629 |
| c4 | 0.3355 | 0.6643 | 1.7e−04 | 835,245 |

Probe traffic is 4–5 orders of magnitude below the workload, as intended for layer G.

### Flow level

- **4,569** short TCP transfers completed in-window. Sizes p05 7.5 kB, p50 58.3 kB,
  p95 521 kB, max 3.51 MB — lognormal body with the configured truncation.
- Durations p50 52 ms, p95 294 ms, max 4.36 s. Achieved rates p50 8.95 Mbps.
- UDP sender fidelity across 12 streams: **0.999745 – 1.000096**.
- Long TCP: all four achieved their target exactly, **fidelity 1.0, zero stalls** — see
  the gap recorded in §9.

### Adequacy

**Adequate for the first prediction-baseline experiment.** Against the brief's two
failure modes: persistence does not nearly solve it (MAE/sd ≈ 0.5), and it is not noise
(acf1 ≈ 0.77 with a recoverable 600 s period). Temporal structure, seasonal structure,
bursts, cross-link relationships and residual uncertainty are all present and measured.

## 8. Tuning decisions

Two changes were made **before** the pilot, from measuring the *intended* demand
(the schedule is a pure function, so this cost nothing to check):

1. **c3 and c4 were nearly idle.** First draft gave c3 mean 0.025 and c4 mean 0.145,
   so of four loaded links only one carried meaningful load and c1≡c2 was a duplicate.
   Background, burst, controlled-UDP and short/long TCP demand was redistributed so
   all three distinct compositions carry comparable load.
2. **c4 offered load exceeded capacity 9.4% of the time.** Over-capacity on the
   bottleneck is interesting, but it belongs to the separate open question (issue #8),
   it would breach this config's own UDP-loss expectation, and it would make
   offered ≠ achieved everywhere at once. c4-bound demand was trimmed ~20%.

Both are design decisions about offered load, taken before any model existed and
without reference to model performance. **No tuning was done to make any model look
better or worse** — see §10.

### A defect in the measurement, found and fixed

`dominant_period` originally took the **global** ACF maximum over its search range.
ACF decays monotonically at short lags, so the global maximum is always the smallest
lag searched: it reported "20 s" for a series with a configured 600 s cycle. That was
not a weak seasonal signal — it was a metric structurally incapable of detecting one.

Replaced with a search for the first **local** maximum past the initial decay (the
search starts after the ACF first turns negative, i.e. past the P/2 trough), plus the
ACF at the known period reported alongside. The corrected metric recovers 560–610 s
against the configured 600 s. The lag set was also widened to 60/90/120 so the
recurrence peak is visible in the table rather than off the end of it.

Worth recording because the broken version would have supported the conclusion "no
seasonal structure" from data that plainly contains it.

## 9. Known limitations

- **Not representative of real networks.** A synthetic process with chosen
  distributions on an emulated 5-router topology.
- **c5 and c6 carry no workload**, and **c1 ≡ c2** by routing. Three distinct demand
  compositions, not six.
- **No textbook self-similarity.** 5 ON/OFF sources over 1800 s is far short of the
  aggregation needed; the Pareto construction is present but its asymptotic property
  is not claimed to be realised.
- **Lognormal sizes understate the real tail.**
- **Layer E did not do its stated job, and this is the pilot's one real shortfall.**
  All four long TCP flows achieved their target rate exactly — fidelity 1.0, **zero
  send stalls**. They never encountered enough queueing to back off, so they behaved
  as constant-rate sources and TCP's closed-loop adaptation was **not exercised**.
  Layer E's stated purpose was to "expose TCP adaptation to changing
  capacity/congestion", and it did not.

  This is a consequence of the §8 tuning: trimming c4 and pacing the flows kept
  utilization in the middle regime, and the cost is that nothing ever had to yield.
  Short TCP (layer D) still provides closed-loop behaviour — 4,569 real connections
  with slow-start and variable achieved rates — so the dataset is not devoid of it,
  but the persistent-competition mechanism is absent.

  Proposed change if closed-loop behaviour is wanted: raise long-flow targets so their
  sum plus the open-loop layers exceeds capacity during diurnal peaks, accepting more
  time above 90% on c4. **Not done**, because it trades away the middle-utilization
  regime this pilot was for, and that trade is a decision rather than a fix.
- **Long TCP is paced**, so it is less aggressive than real bulk transfer. This was a
  deliberate trade against pinning the link at saturation.
- **One routing profile, no topology change, complete observability.** Missingness and
  structural change are later stages.
- **TCP congestion control is `cubic`**; only `reno` and `cubic` are available in this
  kernel, so no comparison across algorithms is possible here.
- Over-capacity behaviour remains untested (issue #8).

## 10. Independence from model performance

The workload was specified before any model exists, and nothing in it was chosen to
make a GNN, an LSTM, or a drift detector look better or worse, or to make persistence
look worse. The two tuning changes in §8 were about demand reaching the links at all
and about not saturating the bottleneck. The measured statistics in §7 are reported as
found.

## 11. Dataset structure

```
experiments/runs/<run_id>/
    manifest.yaml  manifest.sha256  env.json  README.md
    validation.txt  validation.json
    raw/
        pcap/                        22 header-only captures (ground truth)
        counters_100ms/              raw cumulative kernel counters
        probes/  host_metrics/  logs/
        events.jsonl                 phase markers + the workload event
        workload_schedule.json       THE GENERATING PROCESS: seeds + per-step demand
        workload_intended.json       intended-demand summary
        offered_load.csv             per UDP stream per step
        link_identification.json  measurement_window.json  tc_config.json
        capture_stats.json  generator_stats.json
    derived/
        link_telemetry_10s.csv       model bins
        link_telemetry_1s.csv        finer grid, for burst structure
        flow_attribution.csv  derivation.json
    analysis/
        workload_summary.json        measured characteristics
        workload_summary.csv
```

This reuses the Stage 2 layout rather than inventing a second one. The Stage 3 brief
sketched `derived/links_100ms/`, `flows_ipfix/` and `counters_snmp_model/`; those are
**telemetry models** (IPFIX flow export, SNMP-style polling) and belong to the
observability-degradation stage, not to workload generation. They are deliberately not
created here, and the existing `link_telemetry_<Δ>s.csv` naming is kept.

**Ground truth philosophy unchanged:** capture once, derive offline, never alter the
PCAP. Any future sampling or missingness is applied downstream to derived telemetry.
No incomplete observability is introduced in this stage.

---

## 12. Post-pilot apparatus audit (2026-10-05)

A line-by-line audit of all 30 modules after the pilot. Recorded here because three of
its findings change how numbers in §7 should be read, and one changes what a future
pilot will produce.

**§7 is otherwise unchanged.** Re-running `analyze_workload.py` on the same artifact
after every fix compared 1,794 leaf values: **0 changed, 0 removed**. The derived
telemetry re-derived byte-identically. Every statistic in §7 stands as printed.

### Read the UDP fidelity figures differently

§7 reported UDP stream fidelity 0.999745–1.000096. That range was an arithmetic
artifact, not a measurement of the generators. `intended_packets` summed the
*fractional* per-step rate, while a sender can only emit `round(pps × step_s)` whole
packets — so the divisor was a count nobody could have sent. The giveaway was in the
data all along: a fidelity of **1.000096** means "delivered more than the schedule
asked for", which a replayer containing no RNG cannot do.

Recomputed against the quantised target:

| stream | reported | actual |
|---|---|---|
| bg1 | 0.999745 | **1.000000** |
| bg2 | 1.000096 | **1.000000** |
| bg3 | 0.999980 | 0.999955 |
| bg4 | 0.999951 | 0.999959 |
| udp2 | 0.999977 | 0.999995 |
| the other 7 | 0.99993–1.00002 | **1.000000** |

So the correct statement is: **nine of twelve streams delivered their schedule exactly,
and the worst real shortfall was 0.999955 on bg3** — 11 packets out of 245,075. The
fresh shakeout reports 1.0 on all twelve.

### The last two complete bins are contaminated, and the cause was a bug

Layer E's `start_jitter_s` was recorded in the schedule as a per-flow start offset but
implemented as a *duration reduction*: `workload.py` passed `duration_s = traffic_dur −
t_start_s` and the client connected immediately. The four long flows therefore started
together and **stopped** staggered, going silent 14.6–21.9 s before traffic end — 6.8
Mbps of offered load draining out of the measurement window.

Measured against the same diurnal phase one 600 s period earlier:

| link | bin 178 | bin 179 |
|---|---|---|
| c1 R1→R2 | 0.605× | **0.456×** |
| c2 R2→R4 | 0.604× | **0.456×** |
| c4 R3→R4 | 0.889× | 0.674× |
| c3 R1→R3 | 1.016× | 1.001× |

A z-score against the whole-run mean understates this at −1.57, because bins 176–179
happen to sit near a diurnal peak; the phase-matched comparison is the honest one. c3 is
unaffected because the long flows do not traverse it.

**Effect on the §7 statistics, dropping the last two bins:** c1 mean 0.4591 → 0.4602
(+0.24 %), sd 0.1237 → 0.1235, persistence MAE/sd 0.5147 → 0.5044 (−2 %), p95/max and
`frac_above_0.90` unchanged. No conclusion in §7 moves. The pilot was therefore **not
re-run**; it remains usable with this caveat, and a future pilot will not have the
defect. Layer F (UDP) and layer D (short TCP) are clean: the UDP schedules run to exactly
1800.0 s and the last short-TCP arrival lands at 1799.4 s.

### The pilot's two observers do agree — now measured

`validate_workload.py` ran 27 checks and none of them compared the capture against the
kernel counters. The pilot's **PASS 27/27** therefore said nothing about whether the two
independent observers agreed, which is the project's central cross-check and has been in
`validate_run1.py` since Run 1.

Added at the unchanged 0.5 % bar. Measured on this pilot, whole window per direction:

| direction | pcap bytes | counter bytes | diff | % |
|---|---|---|---|---|
| c1 R1→R2 | 2,065,902,415 | 2,065,966,663 | −64,248 | 0.0031 |
| c2 R2→R4 | 2,065,905,541 | 2,065,968,747 | −63,206 | 0.0031 |
| c3 R1→R3 | 1,867,250,353 | 1,867,309,329 | −58,976 | 0.0032 |
| c4 R3→R4 | 1,055,332,740 | 1,055,384,212 | −51,472 | 0.0049 |
| c4 R4→R3 | 10,559,664 | 10,560,510 | −846 | **0.0080** |

Worst **0.0080 %** against a 0.5 % bar, with the counters consistently a few thousand
bytes *above* pcap on every direction — a systematic sign, consistent with the counter
window being bounded by samples at or before each window edge rather than exactly on it.
Not a new finding, but the first time it has been quantified for a workload run. The
pilot's validation is now **29/29**.

### The periodicity metric, corrected again

§7's dominant-period figures (560–610 s) are unchanged, but the method described in the
Stage 3 Part A report was not the method used. `dominant_period`'s docstring said "first
local maximum past the decay"; the code took the *largest* local maximum. On this data
the first local maximum past the decay is at **lag 33 with ACF −0.318** — the bottom of
the half-period trough. Had the code matched its description it would have reported
**330 s** for a 600 s cycle. The search is now restricted to candidates with positive
autocorrelation and the rejected negative ones are listed in the output, so "no period
found" and "a period at an anti-correlated lag" are no longer confusable.

### Offered load: app bytes and wire bytes were mixed

`workload_intended.json` reported the UDP layers in **wire** bps and short TCP in raw
**application** bytes under the same `mean_offered_bps_in_window` key — no segment
headers, no handshake, no reverse ACKs. On this pilot the wire figure is 3.8 % higher
(2.796 → 2.903 Mbps estimated). This matters for §9's proposal to raise the long-flow
targets until "their sum plus the open-loop layers exceeds capacity": that sum was being
taken across two different quantities. The keys are now named separately and the wire
figure is labelled as an estimate with its assumptions stated.

---

## 13. Canonical run (2026-10-05)

**Canonical artifact: `experiments/runs/s3pilot_workload_v1_20261005T092544Z`**
3.1 GB &middot; validation **30/30 PASS** &middot; adequacy **ADEQUATE**

This is the dataset to use. It supersedes the pilot characterised in §7, which was
generated before the corrections in §12 and is retained unchanged for comparison.

Nothing in the workload design changed: same `configs/workload_v1.yaml`
(sha256 `bec47d5e3520c027…`), same master seed 20261003 and the same nine derived
sub-seeds, same topology, capacities, routing, layers, 600 s diurnal period, ×1.6
intensity event at +903.5 s, and the same 60 s warm-up + 1800 s measurement window at
10 s derived bins. Only the implementation differs.

It remains a **controlled synthetic workload with realistic traffic characteristics** —
temporal autocorrelation, a seasonal cycle, heavy-tailed burst structure, lognormal
transfer sizes and mixed TCP/UDP. It is not a sample of real Internet traffic and no
claim of that kind is made.

### 13.1 One invalidated attempt first

The first attempt at this run, `s3pilot_workload_v1_20261005T064335Z`, is preserved with
an `INVALID.md` explaining it. The host suspended **twice** mid-run; realtime stepped
+7412.807 s while monotonic advanced its correct 1804.003 s, so the recorded window
spanned 9,216.8 s of realtime containing 1,804.0 s of running time. Derivation produced
922 bins per direction instead of 181, 740 of them (80.3 %) phantom empties.

It is listed here because of what it demonstrates about the apparatus. `clock_skew_s`
caught it (**28 PASS / 2 FAIL**), which is the second time that check has earned its
place — it was added after an identical, undetected failure on 2026-09-30. And the
PCAP-vs-counter reconciliation **passed** on that invalid run: every byte was present,
only its timestamp was wrong. Byte totals survive a clock step; time alignment does not.
That is why the clock check has to be separate from the reconciliation check, and why
neither substitutes for the other.

The canonical run was then launched with a host keep-awake hold and a live
realtime-vs-monotonic watch sampling every 20 s. Final skew: **−7 &micro;s**
(realtime 1804.00403 s vs monotonic 1804.004037 s).

### 13.2 Validation: 30/30

| | |
|---|---|
| Clock integrity | `clock_skew_s = -7e-06` |
| Warm-up exclusion | window opens 60.0004 s after observed traffic (configured 60 s); at the sender, 3,178 excluded vs 3,176 scheduled (0.063 %), 94,655 in-window vs 94,657 (0.002 %) |
| Capture | 22/22 pcaps, **0 kernel drops**, none exited early |
| Counters | 18,689 samples/iface, median gap 0.1000 s, monotonic |
| Host | CPU mean 2.74 %, max 16.25 % |
| Event | fired within **0.261 ms** of +903.5 s; schedule and log agree |
| PCAP vs counters | worst **0.0055 %** across 8 loaded directions, against the unchanged 0.5 % bar; every bin has a counter measurement |
| Residue | none |

### 13.3 The three corrected behaviours, verified independently

**RTT timestamps.** Checked against libpcap's own timestamp for each echo request,
matched by `icmp_seq` — not against `t_run_s`, which is reconstructed the same way and
would make the check circular.

| | corrected | previous |
|---|---:|---:|
| median error vs true send instant | **−4.1 ms** | +908,237 ms |
| error range | −6.2 … +1.2 ms | +7.2 s … +1,808 s |
| in the correct 10 s bin | **1802/1802** | 1/1802 |
| wall time inside the window | 1802/1802 | 0/1802 |

The −4.1 ms median offset is the probe's own send latency: the anchor is taken at probe
start, just before the first echo leaves. Three orders of magnitude below the bin width.

**UDP fidelity.** All 12 streams measured against an integer intended-packet count,
independently recomputed from `workload_schedule.json`. **8 of 12 exactly 1.000000**;
worst 0.999944 (udp2, 34 packets of 610,880). No value exceeds 1.0 — the previous
pilot's 1.000096 on bg2 was the fractional divisor, not an over-delivery.

**Long-TCP scheduling.** Start instants taken from the sender-side capture, not from
generator self-reports:

| flow | configured offset | slept | first packet | last packet | active |
|---|---:|---:|---:|---:|---:|
| long1 | 12.689 s | 12.689 s | 12.740 s | 1800.2 s | 1847.5 s |
| long2 | 16.994 s | 16.994 s | 17.057 s | 1800.2 s | 1843.2 s |
| long3 | 14.489 s | 14.489 s | 14.543 s | 1800.2 s | 1845.7 s |
| long4 | 19.925 s | 19.925 s | 19.983 s | 1800.2 s | 1840.2 s |

Observed first-packet spread **7.243 s** against a configured 7.236 s; per-flow error
51–63 ms, which is socket setup. End spread **0.05 s** — staggered starts, common end at
traffic end. The previous pilot started them together and ended them staggered 14.6–21.9
s early.

### 13.4 Tail behaviour: the artifact is gone

Established by **per-layer byte accounting** on c1 R1→R2, not by a global z-score. A
ratio against the same diurnal phase one period earlier cannot separate "a layer stopped
early" from "the Pareto burst layer happened to be quiet"; per-layer accounting can.

Long-TCP contribution to utilization, final five complete bins:

| bin | previous | ratio | corrected | ratio |
|---|---:|---:|---:|---:|
| 175 | 0.1792 | 1.000 | 0.1792 | 1.000 |
| 176 | 0.1792 | 1.000 | 0.1791 | 0.999 |
| 177 | 0.1792 | 1.000 | 0.1793 | 1.001 |
| 178 | 0.0996 | **0.556** | 0.1792 | **1.000** |
| 179 | 0.0000 | **0.000** | 0.1792 | **1.000** |

The previous pilot lost the layer entirely in its last bin. The corrected run holds it
flat at its configured 0.1792 throughout. Residual variation in those bins is the burst
layer (ratio 0.396 at bin 179) with background and udp_controlled steady at ~1.60× the
body mean, i.e. the ×1.6 event — stochastic workload variance, not a scheduling defect.

Incidentally, the two pilots' per-layer body means agree to four decimals (long_tcp
0.1792, short_tcp 0.0674, background 0.0200, burst 0.0827, udp_controlled 0.1077,
total 0.4572). The seeded schedule is byte-reproducible at 10 s granularity across
independent runs; only sub-second timing differs.

### 13.5 Measured characteristics

Per-link utilization, Δ = 10 s, 180 complete bins, loaded direction:

| link | mean | sd | p50 | p95 | max | >70 % | >90 % |
|---|---:|---:|---:|---:|---:|---:|---:|
| c1 R1→R2 | 0.4605 | 0.1229 | 0.4411 | 0.6878 | 0.7718 | 3.9 % | 0 % |
| c2 R2→R4 | 0.4605 | 0.1229 | 0.4414 | 0.6875 | 0.7716 | 3.9 % | 0 % |
| c3 R1→R3 | 0.4160 | 0.1348 | 0.3857 | 0.7277 | 0.7790 | 5.6 % | 0 % |
| c4 R3→R4 | 0.4699 | 0.1814 | 0.4278 | 0.8283 | 0.9523 | 12.2 % | 2.8 % |

Temporal structure:

| link | acf1 | acf3 | acf10 | acf30 (300 s) | acf60 (600 s) | blind period |
|---|---:|---:|---:|---:|---:|---:|
| c1 R1→R2 | 0.783 | 0.668 | 0.403 | **−0.330** | **+0.333** | 590 s |
| c3 R1→R3 | 0.782 | 0.731 | 0.377 | −0.183 | +0.315 | 560 s |
| c4 R3→R4 | 0.735 | 0.677 | 0.335 | −0.202 | +0.266 | 590 s |

The trough at the half-period and the recurrence peak at the full period are both
present, and a blind local-maximum search restricted to positive autocorrelation
recovers 560–590 s against the configured 600 s.

Persistence (arithmetic, not a model): MAE/sd **0.502–0.555** at Δ = 10 s and
0.424–0.560 at Δ = 1 s.

Cross-link, aligned on shared `bin_index`: **c1~c2 = +1.0000, which is structural** —
c1 and c2 are the two hops of one path under `primary_r2`, so every packet on c1
traverses c2 and the correlation is 1.0 by construction, not an empirical finding. The
three distinct demand compositions correlate at **+0.6977 (c1~c3), +0.6731 (c1~c4),
+0.6638 (c3~c4)** — informative without being degenerate.

Flow and protocol level: **4,569** short TCP transfers completed in-window, sizes
p05 7,545 B / p50 58,342 B / p95 521,430 B / max 3,514,504 B, durations p50 51.6 ms /
max 4.67 s. Long TCP fidelity 1.0, 1.0, 0.999946, 1.0 with **zero stalls**. Protocol
mix TCP/UDP 0.5347/0.4652 on c1, 0.3988/0.6012 on c3, 0.3368/0.6630 on c4; probe and ARP
control traffic 8.5e-05 to 1.67e-04 of bytes, and the four fractions sum to 1.0000 with
no unaccounted residual.

### 13.6 Adequacy: ADEQUATE

- **Not too easy.** Persistence MAE/sd ≈ 0.50–0.56. The trivial lag-1 predictor is real
  but leaves about half the series' own standard deviation unexplained.
- **Not noise.** acf1 0.735–0.783 decaying smoothly, with a half-period trough and a
  full-period peak, and the configured cycle recoverable by blind search.
- **Useful structure.** Autocorrelation, seasonality, burstiness (above-median runs up to
  35 bins; c4 sd 0.1814 against c1 0.1229), cross-link relationships at 0.66–0.70, and
  residual uncertainty from `noise_sigma` 0.06 plus a second harmonic that prevent exact
  period-fitting.

Suitable for Stage 3 Part B prediction baselines. None of these metrics was tuned; they
are what the configured workload produced.

### 13.7 Layer E limitation, unchanged and deliberately not addressed

All four long flows achieved their targets with **zero stalls and zero forfeited bytes**,
so TCP's closed-loop adaptation was again not exercised. This run fixed Layer E's
*scheduling semantics*, which is what it set out to do; it did not and was not meant to
create competition for capacity. The limitation in §9 stands unchanged, and whether a
short targeted stress test is worthwhile is a separate decision.
