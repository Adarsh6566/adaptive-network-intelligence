# Interview Guide — Adaptive Network Intelligence

A study guide for defending this project in an interview. Everything here is **true to what
was built and measured**, with the number and its source. Where something was not done,
this guide says so; the honest answer always beats a confident guess, and this project
gives you plenty of real material.

**Up to date with:** the repository at commit `11e3797` (2026-10-27): Stage 4 Part B **as corrected** for the training-label leak, plus the per-condition re-tuning follow-up; reviewed 2026-12-15. (This file was `INTERVIEW-PREP.md`; it is now `interview.md`.) Companion file: **[`UNDERSTANDING_THE_PROJECT.md`](UNDERSTANDING_THE_PROJECT.md)**, a plain-language tour for newcomers: read it first if the project is new to you.

---

## How to use this guide

Read it in three passes. Don't try to memorise it in one sitting.

| Pass | Read | Goal | Done when |
|---|---|---|---|
| **1. The story** | §0 Pitches, §1 Project map, §2 Whiteboard | Tell the whole project end to end in 2 minutes, without notes | You can say what each stage asked and what it found, in one sentence each |
| **2. The depth** | §3–§6 concepts, §7 results, §8 war stories | Answer "why?" for every design decision | You can explain any decision *and the alternative you rejected* |
| **3. The pressure** | §9 Hard questions, §10 Numbers, §11 Don'ts, §13 Self-test | Survive follow-ups and traps | You score 80%+ on §13 out loud, without peeking |

Before each interview: re-read §0, §10 and §11 (about 15 minutes).

**The one-sentence frame to carry into every answer:** *I built a measurement instrument
first, proved it was honest, and only then asked forecasting questions of it. The two
results so far are that nothing beats persistence on complete telemetry, and that losing
telemetry reorders which model you should pick.*

---

## 0. The pitches

### 30 seconds

> Network forecasting models run on telemetry. When telemetry degrades — missed polls,
> collector failures — the model's inputs change even if the network is perfectly stable.
> So *observability change looks exactly like behaviour change*, and an adaptive system
> will retrain in response to its own broken plumbing. I built a controlled emulated
> testbed where I can change network behaviour and telemetry quality **independently**,
> with exact packet-level ground truth. So far: on complete telemetry, no model in an
> eight-model ladder beats persistence by a margin the data can resolve; and under missing
> telemetry, a fitted model is the most fragile on every link. How fragile depends on how
> it is tuned. With complete-data hyperparameters the error grows 57–83%; re-tuned on
> what the degraded telemetry actually offers, it grows 14–25%.

### 2 minutes — add, in this order

1. **Why it's hard.** Forecasting under clean data is well studied. So are drift detection
   and missing-data imputation. Their *interaction* is under-examined, and that is where
   real systems fail.
2. **Why a testbed and not a public dataset.** You can't inject a controlled link failure
   into a historical trace. I need interventions *and* ground truth, which only an
   emulator gives.
3. **The key experimental-design move.** Capture packets once as immutable ground truth.
   Then generate every degraded telemetry view *offline*, as a seeded, reproducible mask.
   Ground truth survives degradation, so I always score against truth, even when the
   model's inputs are 80% missing. A whole factorial of missingness conditions costs
   **one** emulator run.
4. **The instrument is proven.** In the best Run 1 run, calibration error was ≤ 0.007% per
   link (0.004–0.021% across all three runs), with zero capture drops in every run.
   A controlled link failure produced every predicted value to six decimal places
   (c4: 31.26% → 93.78%).
5. **The first research results.**
   - **Stage 3:** on a realistic seven-layer workload, nothing beat persistence by a
     resolvable margin. The best macro gain was +0.96%, and every bootstrap interval
     crossed zero.
   - **Stage 4:** I degraded the telemetry with a validated MCAR engine. Missingness costs
     either *coverage* or *accuracy*, depending on how you handle gaps, and that is a
     design choice. Under forward-fill a fitted model degrades most on every link. With
     hyperparameters tuned on complete data, the worst ridge model's error at 80%
     missingness is 57–83% higher. A pre-registered follow-up re-tuned every model for
     each missingness condition from that condition's own observed data. The fitted model
     was still the most fragile, but by 14–25%: much of the size was the tuning. (Also say
     that the first version trained the fitted models on labels the mask had hidden, and
     an audit caught it.)

### 5-minute version (for "walk me through your project")

Tell it as five stages, each one sentence for the question and one for the answer:

| Stage | Question | Answer |
|---|---|---|
| 0–1 | What exactly should I study, and what instrument does that need? | Research question with 5 falsifiable hypotheses; Diamond-plus testbed with PCAP ground truth |
| 2 | Is the instrument honest? Can it record a controlled change? | Yes: ≤ 0.007% calibration error in the best Run 1 run (0.004–0.021% across all three), zero drops; c1 failure → c4 at 0.9378 exactly |
| 3 | How predictable is the network with *complete* telemetry? | Moderately, and mostly through inertia: nothing beats persistence resolvably |
| 4 | How does prediction degrade as telemetry goes missing (MCAR)? | Two currencies (coverage vs accuracy); a fitted model is most fragile, by 57–83% with complete-data tuning and 14–25% re-tuned |
| next | MNAR, drift, and telling them apart | Not started; that is the central question |

### If they hand you a whiteboard

See §2.

---

## 1. Project map — what was done, in order

| Date | Stage / commit | What it asked | What it found |
|---|---|---|---|
| 09-21 | **Stage 0** — foundation | What is the research question? | Primary RQ + 5 falsifiable hypotheses (H1–H5), metrics, scope boundaries |
| 09-24 | **Stage 1** — testbed design | What instrument answers it? | Diamond-plus topology, PCAP ground truth, counters as validator, offline degradation |
| 09-25 | **Run 0** | Does the plumbing work? | PASS 29/29 (`run0_smoke_20260925T054452Z`); two bugs found by a 10 s shakeout |
| 09-25 | **Run 0-TC** | Does link shaping (HTB + netem) behave? | PASS 43/43 (`run0tc_calib_20260925T062749Z`); RTT 40.119 ms vs predicted 40 |
| 09-25 | **Diamond-plus topology** | Do static routes do what the manifest says? | PASS 14/14 × 3 routing profiles |
| 09-25/29 | **Run 1** — calibration | Does the measurement chain report what happened? | PASS on all three runs: 09-25 31/31, then 09-29 31/31 and 33/33; per-link error 0.017–0.021%, 0.014–0.017% and 0.004–0.007%; zero drops in all three; reproduced 4 days later |
| 09-29 | **Stage 2 Part B** — derivation | Can I turn PCAP into a trustworthy link × time table? | PASS 41/41; byte-exact against an independent implementation |
| 09-30 | **Run 2** — first controlled event | Can I inject a behaviour change and record it faithfully? | PASS 50/50; c1 fails → c4 0.3126 → 0.9378, sd 0 |
| 10-05 | **Stage 3 Part A** — workload | Can I make traffic worth forecasting? | 7-layer seeded workload; canonical run 30/30; 29 apparatus defects fixed in an audit |
| 10-05 | **Stage 3 Part B** — baselines | How predictable is it with complete telemetry? | Nothing beats persistence resolvably (75/75 tests) |
| 10-06 | **Stage 4 Part A** — MCAR engine | Can I degrade telemetry reproducibly, without leakage? | Value-blind Bernoulli masks, 7 rates × 20 replicates, 36/36 tests |
| 10-06 | **Stage 4 Part B** — prediction under missingness | How does prediction degrade as telemetry is removed? | Coverage-vs-accuracy trade-off; fitted models most fragile under forward-fill (45/45 tests; corrected 10-27 for training-label leakage) |
| 10-27 | **Stage 4 Part B follow-up** — re-tuning | Is that fragility an artifact of complete-data tuning? | Partly. Re-tuned per condition, a fitted model is still most fragile on every link, but by 14–25% rather than 57–83% (pre-registered; 8/8 tests) |

**Not yet done (and you must say so):** MAR/MNAR masks, drift detection, adaptation,
uncertainty estimation, neural or graph models, multiple runs/topologies, and the
literature survey with citations.

---

## 2. Whiteboard: the testbed

```
        R2                  c1,c2: 20 Mbps / 10 ms   primary path
      /    \                c3:    20 Mbps / 10 ms   secondary, leg 1
    R1      R4              c4:    10 Mbps / 10 ms   <-- BOTTLENECK
      \    /                c5,c6: 20 Mbps / 25 ms   tertiary (long)
        R3
   R1 -- R5 -- R4     h1,h2 -> R1    h3,h4 -> R4    h5 -> R3
```

5 routers (namespaces with `ip_forward=1`), 5 hosts, 6 core links (12 directed series),
5 access links (100 Mbps / 1 ms), **22 captured interfaces, no switch.**

Say the two sentences that show you *designed* it rather than copied it:

- **"c4 is deliberately half capacity."** When c1 fails and traffic reroutes through R3,
  a link failure congests a link that *didn't* fail. That is a non-local, spatially
  structured change, the case where a per-link model should fail.
- **"h5 hangs off R3, which is also a transit router."** So c3/c4 carry two processes
  with different drivers. Without that, every link's load has one explanation and the
  cross-link correlation matrix is degenerate.

Then the pipeline:

```
 traffic (seeded) -> Mininet + TCLink -> tcpdump x22 (GROUND TRUTH) + counters @100 ms (VALIDATOR)
                                              |
                     raw/ (immutable) -> derived/ link x time table -> observability/ masks
                                                        |                      |
                                                 Stage 3 baselines     Stage 4 prediction
                                                                       under missingness
```

---

## 3. Networking fundamentals

### What is a network namespace? A veth pair?

A **network namespace** partitions the kernel's networking: its own interfaces, routing
table, ARP table, firewall rules and sockets. A Mininet "host" is a shell in its own
namespace — *not* a VM, *not* a container. They share the filesystem, CPUs and clock.

A **veth pair** is the virtual cable: two interfaces created together, where anything
transmitted into one end appears at the other. One Mininet link = one veth pair.

*Follow-up:* "What does sharing the clock buy you?" — **Timestamps from different
interfaces are directly comparable, with no NTP, PTP or skew correction.** On real
hardware, aligning timestamps across devices to millisecond accuracy is its own research
project.

### What are TCLink, HTB and netem?

`TCLink` is Mininet's shaped link. It attaches Linux queueing disciplines to the veths:
- **HTB** (Hierarchical Token Bucket) enforces a bandwidth cap, e.g. `rate 20Mbit`.
- **netem** adds delay, jitter and loss, e.g. `delay 10ms`.

I set `max_queue_size` explicitly, because **netem's default packet limit is 1000 and it
silently tail-drops** — a default you inherit rather than choose.

### Why is your measured RTT 40 ms when you configured 10 ms?

The best single question to be ready for: it shows you understand the tool rather than
trust it.

**TCLink applies its parameters to *both* interfaces of a link, and netem acts on
*egress*.** On `h1 — s1 — h2` a packet crosses two shaped egress points each way. So
one-way delay is 2 × 10 = 20 ms and RTT is 4 × 10 = **40 ms**. I stated that *before*
running and measured 40.119 ms. If only one end were shaped it would be ≈20 ms, so the
measurement tells the two cases apart. On Diamond-plus the same arithmetic gives 44 ms
for h1→h3 (1+10+10+1, doubled); measured min 44.083 ms.

*Why min and not mean?* The first probe also pays for ARP at every hop, so a short mean is
inflated. Min is the clean propagation figure.

### Why LinuxBridge and not Open vSwitch?

OVS on WSL2 needs a kernel datapath module and `ovs-vswitchd` under systemd: friction and
risk for a smoke test. LinuxBridge is a MAC-learning bridge that needs no controller.
**And Diamond-plus has no switches at all** — R1–R5 are routers with hosts attached
directly — so OVS was never needed. Gotcha: the switch name is `lxbr`, not `lb`, and
`--controller none` is required.

### Why static routes instead of OSPF?

**Protocol convergence timing is an uncontrolled variable.** With OSPF I wouldn't *know*
when routing changed; I'd infer it from telemetry. But **inferring change from telemetry
is exactly what this project evaluates**, so an inferred label would be circular.

Static routes also make convergence an *explicit parameter*. A failure is two logged
events: `link down` at T and `backup installed` at T + Δ (`convergence_delay_s`, measured
1.999978 s in Run 2). *Less realism, better science* — and I'd move to FRRouting if
convergence dynamics ever became the research question.

### Why disable ECMP?

**Hash-selected paths are not controlled paths.** ECMP hashes the 5-tuple; the hash is
opaque, kernel-dependent, and changes with the source port. Exactly one routing profile is
installed at a time.

### Addressing scheme?

Core links are point-to-point `/30`s (`10.100.<link>.0/30`, router_a `.1`, router_b
`.2`). Each host gets its **own `/24`** (`10.0.N.1`, gateway `10.0.N.254`), so no router
holds two interfaces in one subnet — h1 and h2 both attach to R1 over separate veths.

### Packet vs flow vs counter telemetry — what's lost at each step?

- **Packets → flows** loses intra-flow timing ("4 MB over 10 s" could be smooth or one
  50 ms burst), size distribution, ordering, retransmissions.
- **Flows → counters** loses attribution entirely: one elephant and a thousand mice look
  identical.
- **The direction is absolute.** Counters can be computed from packets; flows can never
  be recovered from counters. That is why ground truth is captured at the top of the
  ladder.

### Throughput, goodput, bandwidth, utilization?

Capacity = maximum rate (static). Throughput = achieved delivered rate. Goodput = useful
application bytes (no headers or retransmissions). **Utilization = bytes × 8 /
(capacity × Δ)**, dimensionless, in [0, 1] — the prediction target.

### Open-loop vs closed-loop traffic — why does it matter?

UDP is **open-loop**: you set the rate and that is what goes on the wire, so demand is
*known*. TCP is **closed-loop**: the rate is an outcome of the network's response, so
throughput is not demand. Calibration used CBR UDP because only known demand is checkable
by hand. The Stage 3 workload adds TCP deliberately, and the target is stated honestly as
a *closed-loop, capacity-truncated* quantity.

### Self-check

1. Why does a 10 ms link produce a 40 ms RTT on `h1 — s1 — h2`?
2. Name two reasons static routing is *better science* here, not just simpler.
3. Why can't you recover flow records from interface counters?

---

## 4. Measurement and ground truth

### What is "ground truth", and why not use the monitoring system?

Ground truth is what actually happened on the wire, obtained **independently of the
telemetry mechanism under study**. If ground truth were "what monitoring reported", then
degrading monitoring leaves no fixed reference. Concretely: score only on bins you
observed, and under MNAR those are the low-load, easy ones — **your error would *improve*
as missingness got worse.** Stage 4 Part B scores every rate against canonical ground
truth on the *full* test window for exactly this reason.

### Why is snaplen 96 enough? Doesn't truncation lose bytes?

No. **A pcap record stores both captured length and *original* length**, so truncating
the payload costs the payload, not the byte accounting. 96 bytes keeps every header
needed for the 5-tuple, sizes and protocol.

### How do you know tcpdump didn't miss packets?

Two independent ways, both used:
1. **tcpdump's own kernel-drop count**, recorded per interface; >0.1% rejects the run.
   Zero on all 22 interfaces in every Run 1.
2. **Cross-validation against kernel interface counters**, which the forwarding path
   increments regardless of whether tcpdump kept up. Σ(pcap orig lengths) should equal
   Δ(counter bytes). Gate: 0.5%. Run 1 worst: 0.00006%. Stage 3 canonical: 0.0055%.

### Why read `/proc/<pid>/net/dev` instead of `/sys/class/net/`?

**Namespace interfaces don't appear in root's `/sys/class/net/`.** Router interfaces live
in each router's namespace. `/proc/<pid>/net/dev` is a plain file read — no shell
round-trip per sample, which matters at 100 ms × 22 interfaces.

### Why record cumulative counters raw, not rates?

Because real SNMP counters are cumulative, and that reproduces the failure mode that
matters: **a missed poll corrupts two intervals, not one.** Generating rates directly
would make the missingness model easier than reality, in exactly the wrong direction.

### Why actual timestamps, not nominal `k × 0.1 s`?

Measured jitter is 0.019–0.181 s under 22-interface load. Dividing by the nominal
interval injects an error that **correlates with system load, and therefore with
traffic**: bias, not noise. (Precision point: the timestamp is taken once per *tick* and
shared by every interface in that tick, not per read. The 2026-10-05 audit corrected a
docstring that claimed otherwise.)

### Why must capacity be metadata, not inferred?

Utilization = rate ÷ capacity; inferring capacity from throughput is circular. And a
planned event halves a link's capacity: raw bytes barely change, utilization doubles. **If
the pipeline doesn't know capacity changed, a model sees a 100% traffic surge that never
happened** — an observability failure producing a phantom behaviour change. So
`capacity_bps` travels on every row.

### Warm-up, measurement window, quiet period, stop order?

- **Warm-up** (30 s in Run 1, 60 s for the TCP workload): traffic flows but is outside
  the window, so ARP, qdiscs and pacing settle. It bounds the window's **start**.
- **Quiet period** (1 s / 2 s): traffic stopped, capture still running, link drains. It
  bounds the window's **end**.
- **Stop order:** traffic → probes → **captures** → counters → host metrics. Captures stop
  *before* the sampler.
- Verified from timestamps: 45,000 packets generated, 15,028 excluded against 15,000
  expected; after re-anchoring, warm-up exclusion was exactly 2500/2500.

### Why record both clocks?

PCAP timestamps are **wall clock** (`CLOCK_REALTIME`); phase durations are **monotonic**.
They diverge when the host suspends. Every run now records both and a `clock_skew_s`
(Run 2: −4 µs; Stage 3 canonical: −7 µs). This caught two corrupted runs — see war story
(h).

### The derivation layer (Stage 2 Part B)

```
PCAP -> per-packet records -> 10 s bins -> rate -> utilization
          (orig_len)      (egress only)    x8/Δ    ÷ capacity (from config)
                                 |
      kernel counters -----------+-> independent cross-check, NOT the source
```

Five points to have ready:
1. **Bytes use `orig_len`**, the true on-wire size.
2. **Direction is derived, not assumed.** Each direction comes from its **egress**
   interface only (source MAC = capturing interface), so PCAP and `tx_bytes` measure the
   same quantity.
3. **Capacity comes from configuration** and is carried in every row.
4. **Counters are the cross-check, never the source.** Two independent observers
   agreeing is evidence; one agreeing with itself is not.
5. **An unmeasured field is empty, never zero.** A direction with no MAC binding reports
   `direction_unresolved`. *Explicitly missing beats confidently wrong* — the thesis of
   the whole project, applied to its own pipeline.

**The reconciliation is the result to lead with.** My independent numbers differed from
the original validator by 0.0293%: two different window definitions, both defensible.
Re-derived over the validator's own window, the byte totals matched **exactly**
(234,401,026 vs 234,401,026). And re-deriving all 12 runs during the 10-05 audit gave
**26 of 26 CSVs byte-identical** — derivation is a deterministic pure function of `raw/`.

### Self-check

1. Why does scoring only on observed bins flip the sign of a robustness result under MNAR?
2. Why is snaplen 96 not a byte-accounting problem?
3. Name the two clocks and what each one timestamps.
4. Why is a counter the cross-check and not the source?

---

## 5. Forecasting and evaluation (Stage 3)

### What exactly is being predicted?

`u_link(b)` — directed core-link utilization in bin b — given observations at indices
≤ b − H. **H = 1 bin = 10 s**, one step ahead. The target is `pcap_utilization_total`
(physical link load, including probes and ARP at ~1e-4 of bytes), because that is what
the two observers agree on.

### The workload — why seven layers?

Stage 2's workload was constant by design: every complete bin read exactly `0.31260000`,
sd 0, persistence MAE exactly 0. Perfect for calibration, useless for forecasting. Stage
3 built a **controlled synthetic workload with realistic traffic characteristics**:

| Layer | Mechanism | Purpose |
|---|---|---|
| A background | 4 low-rate UDP streams | floor on every loaded link |
| B diurnal | multiplier, 600 s period (3 cycles in 30 min) | learnable seasonality |
| C burst | 5 ON/OFF sources, **Pareto ON** (α 1.4, xₘ 3 s, truncated 120 s) | bursts that survive aggregation |
| D short TCP | **Poisson arrivals** (2.5/s), **lognormal sizes** (median 60 kB) | flow-level variability, closed loop |
| E long TCP | 4 paced connections | sustained competing load |
| F controlled UDP | 3 CBR streams | arithmetically checkable anchor |
| G probes | 1 Hz ping | RTT |

**Why Pareto?** Superposing ON/OFF sources with heavy-tailed ON periods gives
long-range-dependent traffic: burstiness survives aggregation instead of averaging away.
α ∈ (1, 2) means a finite mean and infinite variance. Truncation stops one draw from
exceeding the run. *With 5 sources over 1800 s this does not produce textbook
self-similarity, and no such claim is made.*

**Demand is precomputed** from config + seed before the run, and senders are dumb
replayers. Intended demand is therefore a recorded *input*. A 1.6× intensity event at
+903.5 s (bin 90) is a **label**, not a live reconfiguration.

**Seeds:** `sub_seed = BLAKE2b("<master>:<name>")`, keyed **by name, not position**, so
adding a layer can't disturb another. BLAKE2b and not `hash()`, because `PYTHONHASHSEED`
randomises string hashing per process and the senders are separate processes.
*Reproducible: the schedule, exactly. Not reproducible: the packet stream* (kernel
scheduling and TCP timing vary). Saying so is part of the answer.

**Measured, canonical run** `s3pilot_workload_v1_20261005T092544Z` (30/30 PASS):
- Mean utilization 0.42–0.47; c4 reaches 0.952 and is above 90% in 2.8% of bins.
- Lag-1 ACF 0.735–0.783; the period was recovered **blind** at 560–590 s, against 600 s
  configured.
- Cross-link correlation 0.664–0.698.
- Persistence MAE/sd ≈ 0.5: *real but beatable*.

### Why only three "real" series out of twelve?

Under `primary_r2`, **every flow on c1 also crosses c2**, so c1 ≡ c2 (r = 1.0000 — routing,
not a finding). R5 hosts nothing, so c5/c6 are idle. The four reverse directions carry
ACKs (~0.005). Effective sample: **three loaded series (c1, c3, c4).** Averaging in idle
links would halve the headline error without predicting anything better.

### The model ladder — and why no ARIMA, GNN or neural net?

Eight models, each with hyperparameters chosen on validation from a pre-declared set,
then frozen. Test is scored once.

`persistence` · `seasonal_naive_60` · `window_mean_6` · `ewma` · `ar_ols` (AR(p) by OLS)
· `ridge_short` (8 local features) · `ridge_full` (14, incl. seasonal) ·
`ridge_cross_short` (8 local + 4 neighbour lags)

- **No ARIMA:** no trend and no unit root, so differencing has nothing to remove; MA terms
  need iterative MLE.
- **No VAR:** the cross-link question is answered more cheaply by the pre-declared
  `ridge_cross_short`.
- **No neural or graph model:** Stage 0's rule is that each rung must earn its place
  against the simpler ones first. And there's a hard constraint: **nothing but PyYAML is
  installed** (WSL has no outbound TCP). So Ridge is a hand-written Cholesky solve, AR is
  Gaussian elimination with a condition estimate, and the plots are hand-written SVG.

### Split, and why the event lands in training

```
train [0,108) 0–1080 s    val [108,144) 1080–1440 s    test [144,180) 1440–1800 s
```

Chronological, half-open, no shuffling. The 1.6× event at bin 90 sits in **training**,
and the test window lies **wholly after it**. So test metrics measure one regime, the
post-event steady state. The event is studied in a separate fold.

### Leakage — five controls, each *tested*, not asserted

1. **Structural:** every row records the largest index it read, and `≤ b − H` is asserted.
2. **Behavioural:** set every value at index ≥ b to −999; the features must not move.
   This catches an off-by-one in a rolling window that bookkeeping misses.
3. **Spatial:** corrupt the future of **all twelve series**; cross-link rows unchanged.
4. **Fitting:** AR/Ridge coefficients and scaler parameters unchanged when post-training
   data is corrupted.
5. **Selection:** chosen hyperparameters unchanged when the **test range** is corrupted.

Also deliberately excluded as inputs: `offered_load.csv` / the schedule (intended demand
is near-perfect future knowledge no deployed forecaster has) and the event label.

### Metrics — and why no p-value

- **MAE** is primary. Also RMSE, nRMSE (÷ window sd), **MASE** (÷ in-sample one-step MAE
  of the training series), and **skill** = fractional MAE reduction vs persistence.
- **No MAPE:** reverse links sit at ~0.004 and idle ones at exactly 0.
- **No t-test or sign test:** one-step errors with lag-1 autocorrelation of 0.73–0.78 are
  not independent, so a nominal p-value overstates the evidence on 36 points.
- **Instead:** effect size, per-timestamp win counts, and a **moving-block bootstrap** 95%
  interval on the MAE difference (block 6 bins = 60 s, 2000 resamples). Blocks preserve
  the serial dependence that an ordinary bootstrap would destroy.
- **Rolling-origin robustness:** 5 folds, each re-selecting hyperparameters before
  scoring.

### The result

| model | macro MAE | macro skill | links improved | folds beaten |
|---|---:|---:|---:|---:|
| persistence | 0.08143 | 0.0000 | — | reference |
| **ridge_short** | **0.08029** | **+0.0096** | 2/3 | 11/15 |
| ewma | 0.08383 | −0.0392 | 2/3 | 11/15 |
| ridge_cross_short | 0.08577 | −0.0737 | 2/3 | 11/15 |
| ar_ols | 0.08767 | −0.0867 | 1/3 | 10/15 |
| ridge_full | 0.08916 | −0.1244 | 2/3 | **4/15** |
| window_mean_6 | 0.09141 | −0.1338 | 1/3 | 8/15 |
| seasonal_naive_60 | 0.11640 | −0.4380 | 0/3 | 3/15 |

**Headline: no model beats persistence by a margin the dataset can resolve.** Every
bootstrap interval that excludes zero does so on the *losing* side.

Five sub-findings, each a good interview answer:
1. **Seasonality doesn't help at a 10 s horizon.** The 600 s cycle is real (ACF +0.27 to
   +0.33 at lag 60), but lag 1 carries 0.73–0.78. Replacing the latest observation with
   one a cycle old throws away more than it adds.
2. **Rolling-origin overturned a single-split winner.** `ridge_full` had the best test MAE
   on c1, but wins only 4/15 windows, mean skill −0.45, worst −2.38. With **48 training
   rows for 14 features (3.4 per feature)**, that is overfitting, and one test window
   could not show it.
3. **Neighbour history doesn't help (at this scale).** `ridge_cross_short` wins 11/15
   folds with a *negative* mean skill: it wins narrowly and loses badly.
4. **Gains are concentrated, not general.** c1 gains 4–12%; on c3 *nothing* beats
   persistence (its nRMSE_sd 0.551 is lowest — least room left); c4 gains ~5%.
5. **The event is out-of-sample in its own fold.** Persistence error rises 17–79% through
   the regime change and recovers. Real but modest, and 7 bins can't characterise it.

**Recommendation carried forward:** persistence as primary baseline (untuned, one input,
nothing to re-select under missingness); `ridge_short` as secondary (many inputs, so
missingness will stress it differently).

### Self-check

1. Why is a moving-block bootstrap right here and an ordinary t-test wrong?
2. How did rolling-origin evaluation change your view of `ridge_full`, and why?
3. Why does seasonal-naive lose even though the seasonality is real?
4. What are the five leakage controls?

---

## 6. Incomplete observability (Stage 4)

### MCAR, MAR, MNAR — why the project cares

- **MCAR** — missingness independent of everything. The benign case.
- **MAR** — depends on *observed* variables. Recoverable by conditioning.
- **MNAR** — depends on the *unobserved value itself*. **The collector drops polls when
  the network is busiest, so the lost samples are systematically the high ones.** Not
  fixable by imputation in general, and the bias is invisible from inside the data.

Most simulated missingness in the literature is MCAR because it's easy. Real missingness
correlates with load. **This project has so far implemented MCAR only** — the easiest
case, done first deliberately, so later MNAR results have a reference.

### Part A — the degradation engine

- **One missing observation = one unavailable bin.** The timestamp stays known; the
  value is absent — empty, never zero.
- **Rates** 0, 10, 20, 30, 40, 60, 80%, with **20 replicate masks** per rate (the mask is
  the stochastic component, so replication is the cheapest route to error bars).
- **Value-blindness is enforced by signature, not by promise:**
  `mcar_mask(n_bins, rate, rng)` is never given the utilization values, so it *cannot*
  condition on what it hides. Re-checked behaviourally: sorting c4's values leaves the
  mask bit-identical.
- **Bernoulli per bin, not a fixed count.** Realized rates scatter (10% requested →
  6.1–14.4% realized) and both are reported. A fixed `round(p·n)` would look tidier but
  induce negative dependence between bins: learning one bin survived raises the chance
  another was taken.
- **Separate seed tree:** master 48260106, BLAKE2b with domain `obsv1:`, keyed by
  mechanism/rate/series/replicate. Adding a rate later can't disturb existing masks.
- **Temporal structure is reported**, because "40% missing" can mean isolated bins or two
  long outages. Mean missing-run length tracks the geometric 1/(1−p).
- **Independence diagnostic:** P(missing | utilization quintile) is flat, max |z| 2.18.
  *Consistent with* independence; it can't prove it. Its job is to catch a mask joined to
  the wrong series, or a future mechanism mislabelled as MCAR.
- **No copy of a hidden value exists** under `experiments/observability/`. Ground truth
  is joined from the canonical artifact by sha256.
- **`bins_since_last_observed`** (staleness) is recorded per bin. It is a function of the
  mask alone, so it leaks nothing.
- Determinism: 40% generated twice → byte-identical (110,068 bytes). 36/36 tests.

### The collision Part A exposed

**Persistence under missingness *is* forward-fill.** Stage 3 recommended persistence;
Stage 4 forbids silent imputation. Part A recorded the conflict instead of quietly
picking; Part B resolved it.

### Part B — design decisions (made *before* code)

- **Resolution changes, the question doesn't.** At Δ = 10 s the test window is 36 bins;
  at 40% MCAR only ~13 usable points remain, at 80% ~1–2. So Part B uses the **Δ = 1 s**
  surface (1,804 bins, same packets, same run) and keeps the **horizon at 10 s** (= 10
  bins ahead). Stage 1 chose 100 ms counters precisely so Δ would be a free parameter.
- **Everything is re-expressed in seconds, not copied as bin indices.** Lags of 1–13
  *bins* meant 10–130 s of reach; copying the indices would silently shrink it tenfold.
  Same for the 60 s bootstrap block, the 600 s seasonal lag, the ±30 s event guard, and
  splits on wall-clock boundaries (1080/360/360 s).
- **Missingness handling is an explicit experimental factor**, with two strategies:

| | rule | what you pay |
|---|---|---|
| `strict` | predict only if every required input was observed | **coverage** |
| `lofc` | last observation carried forward, staleness recorded | **accuracy** |

  Both are index maps satisfying `src[i] ≤ i`, so **causality is a property of the map,
  not of each model's good behaviour.**
- **Scored against ground truth on the full 360-bin test window at every rate.** At test
  time only inputs are degraded; requiring an observed *test* target would shrink the test
  set to ~72 at 80% and confound degradation with selection. (Training is different: a
  fitted model only ever learns from targets that were observed.)
- **Every degradation number is paired:** ΔMAE = one model vs *itself* over the *same*
  covered bins. Comparing each condition's own MAE would mix "worse predictions" with
  "different surviving bins". At rate 0, every paired delta must be exactly zero — it is.
- **Hyperparameters chosen once at rate 0 and frozen** (one effect per curve). Models are
  refit on degraded *training* data — degraded inputs and only the labels that were
  observed — because a practitioner trains on what was collected. (The first version took
  training labels from the complete series; see "the correction" below.)
- **CIs are plain percentile bootstraps over the 20 replicates.** A replicate-level MAE
  is an independent draw, so blocking (needed in Stage 3) would be *wrong* here, not
  conservative.

### Part B — results

**1. Two currencies, and which one you pay is a choice.** Under `strict`, the paired ΔMAE
is **exactly 0.00e+00** at every rate for every point-lag model. That is an identity, not
a null result: a strict lag either reads the true value (bit-identical prediction) or
abstains. All damage is to coverage, exactly as the input count predicts:
- persistence (1 input): coverage 0.899 / 0.799 / 0.608 / 0.199 vs theory 1−p at
  10 / 20 / 40 / 80%;
- drift (2 inputs): (1−p)², 0.808 / 0.637 / 0.369 / 0.040 vs 0.810 / 0.640 / 0.360 / 0.040;
- **AR on c4 selected order 45, needing 45 *consecutive* observed bins:** 0.9⁴⁵ ≈ 0.009,
  so **zero coverage at 10% removal**. *A dense-lag model doesn't degrade gracefully under
  MCAR; it stops.*
- Only window aggregators (`ewma`, `window_mean`) keep full coverage. At 40%, only five
  of eight models predict on more than 5% of the window.

**2. The fitted models are the most fragile** (`lofc`, c4; Part B's hyperparameters, chosen
once on *complete* validation data — see point 5 for what re-tuning does):

| rank at 80% | model | MAE at 80% | MAE at 0% | rank at 0% |
|---:|---|---:|---:|---:|
| 1 | window_mean | 0.17256 | 0.16398 | 2 |
| 2 | ewma | 0.18891 | 0.16383 | 1 |
| 3 | ar_ols | 0.19384 | 0.16973 | 3 |
| 4 | persistence | 0.19765 | 0.20316 | 6 |
| 5 | seasonal_naive | 0.20672 | 0.21103 | 7 |
| **6** | **ridge_short** | 0.22335 | 0.17546 | 4 |
| **7** | **ridge_full** | 0.27759 | 0.17692 | 5 |

Trained only on the labels that were collected, both ridge models end **below
persistence** at 80% (ridge_full +56.9%). On every link the most fragile model is a ridge
model (+83% c1, +61% c3, +57% c4), and `ridge_short` ends below persistence on all three.
`window_mean` is the least-degraded non-naive model everywhere (+3–8%). `ewma` is best at
0% by **0.09%** — far below anything Stage 3 could resolve — and loses its lead to
`window_mean` at 80%: **the choice between them looks arbitrary on complete data and
isn't.**

**The correction (say it before they find it).** The first version reported "the
complete-data winner is the most fragile, EWMA falls 1st → 5th". It came from a leak:
the fitted models' *training labels* were taken from the complete series, including bins
the mask had hidden, which made them look robust. The final readiness audit found it; the
fix trains only on observed labels, with tests that rewrite every hidden value and require
bit-identical fits. Non-fitted models and all rate-0 numbers were unaffected.

**3. Forward-filled persistence loses nothing measurable.** Its 80% point estimate is
*negative*: carrying a stale value forward is a crude smoother, and this series benefits
from smoothing. *Forward-fill doesn't wreck persistence; it quietly turns it into a
different model.* (Not consistent across links: + on c1/c3, − on c4. Its CI straddles
zero everywhere.)

**4. Model choice matters more as telemetry is lost:** on c4 the ladder's spread widens
from 0.04720 at 0% to 0.10502 at 80%.

Resolvable degradation (95% CI above zero, c4): `ewma`, `ridge_short`, `ridge_full` from
10%, `ar_ols` from 20%, `window_mean` from 40%; `seasonal_naive` (60%) and `drift` (80%)
resolvably *improve*. 45/45 tests; 7 rates × 20 replicates × 3 series × 2 strategies ×
8 models in about 85 s.

**5. Re-tuning per condition shrinks the effect but keeps its direction.** Points 2 and 4
use hyperparameters chosen once on complete data, which a practitioner facing missing
telemetry would not have.
- **Method.** A separate experiment re-selects every hyperparameter for each (link, rate,
  replicate, strategy), using only that condition's observed training labels and
  validation targets. The test window is never read during selection, and the protocol and
  decision rule were committed *before* the run. The fixed configuration, recomputed on
  the same masks, reproduced all 5,784 Part B rows exactly.
- **What holds.** A fitted model is still the most fragile on every link (`ridge_full`
  +25% c1, +14% c3, +19% c4), and still worse than persistence on c3 and c4. The
  pre-declared verdict is SUPPORTS.
- **What changes.** The worst case drops from 57–83% to 14–25%. `ridge_short` stops being
  worse than persistence anywhere: its complete-data λ = 100 was the problem, and re-tuned
  it mostly picks λ = 10. `window_mean` gets resolvably *worse* with re-tuning on c3 and
  c4, which is selection noise on ~72 observed validation bins.
- **Not re-measured.** The spread in point 4.

*How to say it:* "Under missing telemetry the fitted models are the most fragile. How
fragile is partly a tuning question, and I tested that rather than assuming it."
(`docs/stage4/retuning-under-missingness.md`)

### What is *not* claimed (say this before they ask)

- Not that missingness is harmless: under `strict` it is catastrophic for availability.
- Not that `lofc` is "right": it buys coverage with staleness, and which currency matters
  is an operational question.
- Not an MNAR, drift or adaptation result: none exists yet.
- Not a statement about real Internet traffic: one 31-minute controlled run, one topology,
  three distinct series.

### Self-check

1. Why does `strict` give ΔMAE of *exactly* zero, and why is that not a null result?
2. Why does AR(45) lose all coverage at 10% MCAR?
3. Why is the bootstrap blocked in Stage 3 but not in Stage 4?
4. Why was the surface changed to Δ = 1 s, and what had to be re-expressed in seconds?
5. Why does EWMA degrade more than window_mean under forward-fill?
   *(Reasoning: EWMA puts most weight on the latest point, which under `lofc` is often a
   stale repeat. A window mean spreads weight over many points. Present this as your
   interpretation; the artifact measures the effect, not the mechanism.)*

---

## 7. Research framing

### The research question

> Under controlled degradation of telemetry and controlled changes in network behaviour,
> can a forecasting system reliably distinguish a change in the network's behaviour from
> a change in its own observability — and does acting on that distinction yield better
> short-horizon link-utilization forecasts than observability-agnostic adaptation **at
> equal computational budget**?

**Point out that it can be answered *no*.** That is deliberate: "how can we build a
system that…" has no wrong answer.

### The hypotheses (Stage 0) — and where each stands

| # | Hypothesis (short) | Status |
|---|---|---|
| H1 | At matched rate, skill degrades faster under MNAR than MCAR | **MCAR half measured** (Stage 4B); MNAR not built |
| H2 | Input-distribution drift detectors' false alarms rise with missingness | Not started |
| H3 | Drift-triggered adaptation beats static *and* periodic retraining at matched compute | Not started |
| H4 | Graph models give no gain over flat models with neighbour features when topology is correct | Partial evidence: neighbour lags didn't help a flat model (Stage 3); no graph model built |
| H5 | Interval coverage falls below nominal as missingness rises | Not started |

### Why not "just train a GNN"?

1. **Naive baselines are brutally strong.** Stage 3 is the proof: nothing beat
   persistence resolvably. A GNN result with no ladder under it is uninterpretable.
2. **The question is comparative** — how families *degrade* — so the simple families are
   half the result.
3. **Simple models may win under exactly these conditions.** Stage 4B already shows the
   ranking changes with missingness.
4. **Scale.** 3 distinct loaded series, 180 bins at 10 s. A flat model can take every
   neighbour's lags as columns and has the same information. GNNs pay on large graphs or
   for inductive transfer to unseen topologies.
5. **Environment.** No torch or numpy is installable on this host. That is a constraint
   to state, not an excuse; the reasons above stand on their own.

### When *would* a graph model be justified?

(a) measurable spatial correlation exists (it does: 0.66–0.70); (b) a flat model with
neighbour features *can't* capture it (Stage 3: neighbour lags added nothing, but on 3
series and 180 bins — a null result at that scale only); or (c) you need inductive
transfer to unseen topologies. Run 2 gave the strongest argument: **c4's own history was
14 bins of variance exactly 0 before a 3× step; the contemporaneous graph state contained
the cause.** That shows the *information* exists in a graph view. It does **not** show a
graph model would exploit it.

### Concept drift vs covariate shift

- **Covariate shift:** P(X) changes, P(Y|X) doesn't — the model is still right.
- **Concept drift:** P(Y|X) changes — the model is now wrong.
- **Seasonality is not drift.** A detector that fires every evening peak is broken.
- Best example from the design: swap TCP-heavy for UDP-heavy at **constant offered
  bytes**. Utilization barely moves, but the utilization → loss relation changes
  completely (UDP doesn't back off).

### Evaluating a drift detector (future work, but expect the question)

Never on detection delay alone (trivially gamed by lowering the threshold). Delay **at a
matched false-alarm rate** (thresholds calibrated to a common ARL₀); false alarms per
stationary hour; missed detections; and **the downstream forecast error of the policy it
drives.**

### The trap in "adaptive beats static"

Most papers compare against *no* adaptation. The honest baseline is **periodic retraining
at equal total compute.** If 12 triggered retrains tie 12 scheduled ones, the detector
added nothing.

### Expected contribution

**Empirical and methodological, not architectural**: a reproducible benchmark where
observability and behaviour are independently manipulable over one immutable capture; a
factorial characterisation of degradation (Stage 4B is the first slice); and a direct
measurement of the masquerade effect (not yet done). **Do not claim novelty** — the
literature survey has no citations yet.

---

## 8. War stories — the bugs

Interviewers ask "tell me about a hard bug." You have more than a dozen, each with a
different lesson. **If you only remember three, make them (h), (j) and (n).**

### (a) The instrument was broken, not the network

Topology validation failed: the path walk wasn't hopping through routers. Routing was
correct. `iproute2` **colourises output when it thinks it has a terminal**, and Mininet's
`node.cmd()` gives it one, so `'via'` arrived as `'\x1b[0mvia'`. Fixed by stripping ANSI.
**Lesson:** when a measurement disagrees with expectation, the measuring tool is a
suspect too.

### (b) Two wrong hypotheses, overturned by data

Run 1: PCAP exceeded counters by exactly 1042 B (one packet) on one interface.
Window-boundary race? Refuted — the last packet was 1.9 s before the boundary.
Captured-but-uncounted? Refuted — over the whole capture they agreed exactly.
**Actual mechanism**, found by instrumenting the cumulative difference at every sample: it
oscillates 0 / −1042 / −2084 and returns to 0. The counter increment and the libpcap
timestamp aren't atomic with respect to each other; at 750 pps, 0–2 packets are always
in between.
*Follow-up: "So you loosened the threshold?"* **No.** The 0.5% gate stayed. I removed an
over-specified byte-exact gate I had added myself, documented the mechanism, and added a
bound on skew in packets.

### (c) 196 bytes, identical on four interfaces

Identical across independent interfaces → systematic → findable. The first counter sample
landed 99.6 ms after window open; that sliver held exactly 2 × 98-byte ICMP packets.
Aligned the pcap window to actual counter-sample times, **and verified the fix against
already-recorded data before implementing it**: 196 → 0 on all four.

### (d) Ordering bugs caught by shakeouts

- tcpdump exited 1 on all 17 router interfaces: `CaptureManager` was handed `net.hosts`,
  which on Diamond-plus holds only the 5 hosts.
- A phantom residual process: `pgrep -f 'mininet:'` matched its own `sh -c` wrapper.
  Fixed with the bracket trick `[m]ininet:`.
- The sink never wrote stats: SIGTERM with no handler.

**Lesson:** each was caught by a 10–25 s shakeout before a long run. *You cannot debug a
measurement pipeline against unknown data.*

### (e) The same ANSI bug, a second time

The link-identification sweep: 0% ping loss on all 12 links, yet every MAC came back
`None`. Same escape-sequence cause. **Lesson:** I fixed the *instance*, not the
*category*. The fix belongs at one boundary.

### (f) The fix corrupted the run it was meant to fix

Direction needs a MAC binding learned from ARP; c3/c5/c6 carried none, so 6 of 12 directed
links were underivable. I added a warm-up ARP sweep:
1. Sequential took 12.5 s against a 5 s warm-up, so rates came out ~50% low.
2. Parallelised to 0.33 s, the shakeout *still* failed at 2.3% vs 0.409% baseline. The
   pre-change artifact showed flow A had 166 extra excluded packets = 0.33 s × 500 pps.
   Flushing neighbour entries stalled flows that were already running.
3. Fixed by sweeping *before* traffic starts. Result: 12/12 resolved.

**Lesson:** a **pre-change artifact from the same config** caught it — a baseline, not
reasoning. That is why raw artifacts are immutable.

### (g) A latent bias the sweep exposed

Phase deadlines were computed from `t0 + 0.5 s`, a *guess* at sender start. Anchoring to
measured sender start improved the shakeout from 0.409% to **0.089%**. The bias had passed
every gate through five runs. **Lesson:** a suite only tests failure modes you thought of.

### (h) A validation suite that passed a corrupted artifact ★

Run 2's first attempt: a measurement window of **10,016 s containing 303 s of traffic**,
and *every check passed*. The host suspended mid-run; `CLOCK_MONOTONIC` froze while
`CLOCK_REALTIME` jumped +9505 s. Packet timestamps are realtime, so ~970 phantom empty
bins diluted the post-event mean from 0.9378 to 0.0121. "Window recorded" only checked
`close > open`; "counter timestamps monotonic" tested a column that is monotonic *by
construction*. **Two checks that looked like clock checks and weren't.**
Fix: record both clocks and `clock_skew_s`, detected two redundant ways. **I did not
repair the timestamps** — libpcap timestamps can't be un-stepped, so the run is not a
measurement. It is preserved and marked invalid.
*Coda:* it happened again in Stage 3 (+7412.8 s realtime vs 1804 s monotonic) and the new
check caught it (28 PASS / 2 FAIL). Note what *didn't* fail: PCAP-vs-counter byte
agreement still passed, because every byte was present. **Byte totals survive a clock
step; time alignment does not.**

### (i) The same mistake, a third time

Warm-up came up short by an identical 2.77 s across all three flows (identical → shared
origin). Under 37.5% host CPU the generators took 2.77 s to emit their first packet, while
the phase origin was stamped when `start_sender()` *returned*. Lineage: `t0 + 0.5 s` → `start_sender() returned` → **`tx_packets` moves**. After
anchoring to the kernel counter: exclusion exactly 2500/2500. **Lesson:** anchor to the
measured thing, not a proxy for it.

### (j) "PASS 27/27" didn't mean what it sounded like ★

The Stage 3 pilot passed all 27 workload checks. Auditing the validator showed **none
compared PCAP against the kernel counters** — the one check where two independent
observers must agree, carried by `validate_run1.py` since Run 1. The new validator was
built by copying apparatus checks, and inherited their *shape* but not their *judgement*.
Added at the unchanged 0.5% bar: worst 0.0080%. Good result — that nobody had looked up.
**Lesson:** audit check *coverage*, not just strictness.

### (k) A timestamp that wasn't a timestamp

`ping_rtt.csv`: 3,604 rows, **2 distinct `t_wall_utc` values**, both after the window
closed. `t_wall_utc` was set by `datetime.now()` *inside the parser*, after teardown. Joined
by wall clock, 0 of 3,604 samples were in the window they measured. Invisible to every
per-column check: populated, typed, plausible. Found by asking whether two time columns in
one table describe the same instants. Fixed with an anchor taken at probe start, then
cross-checked against libpcap's echo-request timestamps: 1802/1802 in the correct bin.

### (l) A config knob that did nothing, recorded as if it had

`workload.step_s` was written into every artifact, but five places treated the step
*index* as seconds. Any value but 1.0 would have made the diurnal period wrong by that
factor, with the configured value printed beside it. **I made it refuse, rather than
half-work.** A recorded-but-ignored parameter is a lie in the artifact.

### (m) A metric that was wrong twice, differently

`dominant_period` first took the global ACF maximum (always the smallest lag searched).
The fix's docstring said "first local maximum", but the code took the largest. The first
local maximum was **lag 33, ACF −0.318 — the bottom of a trough**, which would have
reported 330 s for a 600 s cycle. It was only right by silently doing something other than
documented. Now restricted to positive ACF, with rejected candidates listed. **Lesson:**
a metric whose failure mode is a plausible number needs its rejected candidates in the
output.

### (n) Integrity claims that weren't true — three copies ★

- `manifest.sha256` was formatted like a `sha256sum` line but held a canonical-JSON digest,
  so **`sha256sum -c` failed in every run directory ever produced**. It now holds the real
  file checksum; the content digest moved to `manifest_digest.json`, which states its scope.
- Docs claimed that normalising CSV line endings would "invalidate `manifest.sha256`".
  False: that digest never covered artifacts, and *no artifact checksum exists at all*
  (open issue #23). The claim was corrected in README, CHANGELOG, and finally a third copy
  in `.gitattributes`.
- The line-ending problem was real anyway. Python's `csv` writes CRLF and the catch-all
  `* text=auto eol=lf` normalised them on commit: a 56,913-byte file became a 56,738-byte
  blob. Fixed with `-text`, and caught *before* commit for the observability artifacts.

**Lesson:** an integrity guarantee you *believe* you have is worse than one you know you
don't.

### (o) Hand-computed claims vs the artifact (Stage 4B)

Three numbers written by hand for the stage record were wrong against the artifact (the
first, since-superseded run — see (p)):
- the ladder **reorders**, not merely compresses;
- the spread is 0.04720 → 0.03420, not 0.0393 → 0.0206;
- **five** (not three) of eight models clear 5% coverage at 40% strict.

Two tests also passed vacuously: one read a fingerprint key `sha256` instead of
`source_sha256`; one used an `or` that short-circuited before testing AR order. **Lesson:**
quote numbers from the artifact, never from memory, and check that each test can fail.

### (p) Hidden labels in the training set (Stage 4B, found 10-27)

The leakage tests checked that no removed value reached a *feature*. Nothing checked the
*labels*: the fitted models trained on `util[b]` for every training bin, including bins
the mask had removed, under a comment saying "for scoring only". At 80% missingness about
80% of their labels were values the collector never delivered, so they looked robust. The
headline built on that ("the complete-data winner is the most fragile, 1st → 5th") was
withdrawn; corrected, the fitted models are the most fragile and the spread *widens*
(0.04720 → 0.10502, with complete-data tuning; a later re-tuning follow-up shrank the
fragility without reversing it). The fix test rewrites every hidden value and requires bit-identical
fits, with a positive control that an observed-label change does move the fit. **Lesson:**
a leakage test must cover every path into the model — inputs, labels and preprocessing —
and a comment stating intent is not a check.

---

## 9. Hard questions

### "Isn't Mininet unrealistic?"

It's chosen **with its boundary stated**: real Linux TCP, real tcpdump, total
observability, a shared clock, scripted interventions — simultaneously. A simulator would
make me invent how telemetry fails. I claim **comparative** findings, not absolute error
numbers for a production ISP. The serious threat is CPU contention, so: 20 Mbps links
(utilization is a ratio), host CPU recorded per sample, suspect bins flagged.

### "Five routers. Real networks have thousands."

Correct, and stated. Scale constrains the graph-model question (H4 is written conditional
on scale). It doesn't constrain the missingness findings, which are about an observation
process and a model.

### "You built eight models and none beat persistence. So what was the point?"

That *is* the point, and it is the reference every later stage needs.
1. It sets an honest floor. A later method that "beats" a weak baseline would be
   meaningless.
2. It changed Stage 4's design: persistence became the primary baseline precisely because
   it has nothing to re-tune when inputs vanish.
3. It surfaced the overfitting that a single split hid (`ridge_full`).

A negative result established with five leakage controls and block bootstrap CIs is worth
more than a positive one without them.

### "Isn't MCAR too easy to be interesting?"

Yes, and that is why it came first. MCAR is the reference: if a method breaks under MCAR,
MNAR won't save it. Even MCAR produced a non-obvious result: the fitted models, trained on
what was collected, are the most fragile. With complete-data tuning they fall below
persistence. Re-tuned per condition they still degrade most, but by much less, so part of
the effect is a tuning question.
MNAR — the realistic case — is the next mechanism, and it's what H1 is about.

### "Your test window is 36 points. How can you claim anything?"

I claim only what 36 points support, which is why the Stage 3 headline is "*unresolved*".
Moving-block bootstrap, win counts and five rolling-origin folds make the uncertainty
visible rather than hiding it behind a p-value. Stage 4 moved to the 1 s surface (360 test
bins, 20 replicates) precisely because 36 points couldn't support a degradation curve.

### "Isn't changing to Δ = 1 s moving the goalposts?"

No: the question and horizon are unchanged (10 s ahead). It's the same packets from the
same run; only the measurement resolution changed. That was planned in Stage 1 (100 ms
counters make Δ a free parameter). And I recorded the costs up front: the 1 s surface is
noisier, so its MAEs aren't comparable to Stage 3's, and every lag was re-expressed in
seconds.

### "Why not impute the missing values?"

Because imputation is a *model choice* that would silently change what's being measured.
The engine never imputes. Part B makes the handling strategy an **explicit factor**
(`strict` vs `lofc`) and records staleness on every prediction. Imputation methods can be
added later as further named strategies.

### "Isn't this procrastination — all apparatus, little ML?"

The instrument's trustworthiness *is* the experiment's validity, and calibration caught
real bugs that would each have produced plausible-looking data (17-interface capture
failure, stop ordering, warm-up not excluded, non-deterministic flow identity, the clock
step). And the ML has now started: Stages 3–4 are forecasting results. The guard against
over-engineering: every step has a written exit criterion.

### "What if someone already published this?"

Possible, and **the literature survey still has no citations** — the most overdue item.
If the masquerade result exists I want to know now. The reproducible apparatus and the
factorial results are useful independently.

### "What decision have you deliberately left open?"

**Row granularity for modelling**: link × time vs graph snapshot × time vs canonical
telemetry + derived views. Picking link rows silently rules out the graph hypothesis
inside a data-loading function. Stages 3–4 used link × time with topology columns kept, so
nothing is foreclosed.

### "Explain it to a non-technical stakeholder."

> A system predicts traffic jams from road sensors. Some sensors break. Predictions get
> worse, but the system can't tell whether the roads changed or its sensors did. If it
> "adapts" to broken sensors, it throws away something that was working. I built an
> environment where I can break the sensors and change the traffic *independently*, and
> know the truth in both cases.

### "What would you do differently?"

- **Start the literature survey alongside Stage 0.** It is the one item that slipped.
- **Decide capture scope before committing captures.** 81 pcap files went into git on
  09-25; on 09-30 `.gitignore` was rewritten to track each run's *record* (3.87 MB across
  35 runs) and not its captures (2,264 MB). The already-committed captures remain in
  history.
- **Fix bug categories at one boundary**, not instances (ANSI escapes ×2, missing SIGTERM
  handlers ×4).
- **Write an artifact checksum manifest** (open issue #23). Nothing currently detects a
  modified pcap or telemetry CSV.

---

## 10. Numbers to have ready

### Calibration and events (Stage 2)

| Quantity | Value |
|---|---|
| Wire bytes per packet | **1042** = 1000 + 8 UDP + 20 IPv4 + 14 Ethernet |
| Flows | A 500 pps, B 250 pps, C 375 pps |
| Expected utilization | **31.26%** on c1, c2, c4 — from *different* rates on *different* capacities |
| Calibration error, best run | c1 0.007%, c2 0.004%, c4 0.007% |
| Capture drops | **0** on all 22 interfaces |
| RTT h1→h3 | min 44.083 ms (theory 44) |
| Counter cadence | 100 ms nominal; 0.019–0.181 s measured |
| Run 1 (best run) / derivation / Run 2 | **33/33 · 41/41 · 50/50** |
| Independent vs original validator | **0.0000%** (234,401,026 B both) |
| Run 2: c4 after c1 fails | predicted 0.9378, measured **0.937800**, sd 0 |
| Transition bin | 0.37 × 0.3126 = 0.115662, measured **0.115662** |
| RTT at 93.78% | +0.106 ms mean; zero congestion loss (≈ D/D/1 — CBR, not bursty) |
| Event timing | within 0.17 ms; convergence 1.999978 s |

### Workload and baselines (Stage 3)

| Quantity | Value |
|---|---|
| Canonical run | `s3pilot_workload_v1_20261005T092544Z`, 30/30, skew −7 µs |
| Measured window / warm-up / period | 1800 s / 60 s / 600 s (3 cycles) |
| Bins, split | 180 at 10 s; 108 / 36 / 36 |
| Mean utilization, loaded links | 0.42–0.47; c4 max 0.952, 2.8% of bins > 90% |
| Lag-1 ACF | 0.735–0.783; period recovered blind at 560–590 s |
| Cross-link correlation | 0.664–0.698 (c1≡c2 = 1.0000, structural) |
| PCAP vs counters | worst 0.0055% (gate 0.5%) |
| Persistence MAE (test) | c1 0.0721 · c3 0.0682 · c4 0.1040 |
| Best macro skill | **ridge_short +0.96%**, every CI includes 0 |
| ridge_full | 4/15 folds, mean skill −0.45, worst −2.38, 3.4 rows/feature |
| seasonal_naive | worst model, macro skill −0.438 |
| Bootstrap | moving-block, 6 bins = 60 s, 2000 resamples |
| Tests | 75/75 (35 + 40) |

### Observability (Stage 4)

| Quantity | Value |
|---|---|
| Mechanism / rates / replicates | MCAR · 0,10,20,30,40,60,80% · 20 each |
| Seeds | degradation master 48260106 (`obsv1:`), separate from workload 20261003 |
| Independence diagnostic | max \|z\| 2.18 |
| Surface for Part B | Δ = 1 s, 1,804 bins; horizon 10 s; split 1080/360/360 s |
| `strict` ΔMAE | **exactly 0** at every rate (identity) |
| Coverage | persistence ≈ 1−p; drift ≈ (1−p)²; AR(45) on c4 → 0 at 10% |
| `lofc` at 80% (c4), complete-data tuning | window_mean 0.17256 (1st); ewma 0.16383 → +15.3% → 2nd; ridge_full +56.9% → last |
| Most fragile per link, complete-data tuning | ridge_short +83% (c1), ridge_short +61% (c3), ridge_full +57% (c4) |
| Most fragile per link, re-tuned per condition | ridge_full +25% (c1), +14% (c3), +19% (c4); verdict SUPPORTS |
| Ladder spread (c4), complete-data tuning | 0.04720 → 0.10502 (0% → 80%) |
| Tests / runtime | Part A 36/36 · Part B 45/45 · re-tuning 8/8 · about 85 s + 70 s |

### Project

| Quantity | Value |
|---|---|
| Code | 59 Python modules, ~14,300 lines, in 4 packages; **no dependency beyond PyYAML** |
| Runs | 43 run directories, ~15 GB on disk; `.git` 35 MB (records tracked, captures not) |
| Audit (10-05) | 30 modules read end to end; 29 defects fixed, 2 false claims corrected, 3 left standing |
| Regression after audit | 26/26 derived CSVs byte-identical; 1,794 analysis values unchanged |

**If you remember one number:** 31.26% on three links from different rates and capacities —
designed so a hardcoded capacity would show c4 at 15.63%.
**If you remember two:** +0.96% — the best gain over persistence, and unresolvable.
**If you remember three:** 57–83% → 14–25%. That is the fitted models' worst-case error
growth at 80% missingness, with complete-data tuning and then re-tuned per condition.
The direction held and the size did not.

---

## 11. Things not to say

- ❌ **"It's novel."** → "I believe this combination is under-examined, and I'm verifying it."
- ❌ **"I used a GNN" / "a neural net."** → Neither exists. The reasons are a strength.
- ❌ **"No ML yet."** → *Out of date.* There is an eight-model forecasting ladder and a
  degradation study. Say "no neural or graph models yet."
- ❌ **"It's 99.9% accurate."** → 0.007% is *calibration* error of the instrument, not
  predictive accuracy. Conflating them will be caught.
- ❌ **"Ridge beats persistence."** → Unresolved: +0.96% macro, every CI includes zero.
- ❌ **"Seasonality doesn't matter."** → It is real (ACF +0.27–0.33 at lag 60); it doesn't
  help *at a 10 s horizon*.
- ❌ **"Missing data doesn't hurt persistence."** → Under `lofc` the effect is
  unresolvable; under `strict` it loses coverage at exactly 1−p.
- ❌ **"EWMA is the best model."** → Best on complete data by 0.09%, which is unresolvable;
  overtaken by window_mean at 80% missingness.
- ❌ **"The complete-data winner is the most fragile."** → Withdrawn. That came from a
  training-label leak; the corrected result is that the fitted models are most fragile.
- ❌ **"Ridge models lose 57–83% under missing telemetry."** (unqualified) → That is with
  hyperparameters tuned on complete data. Re-tuned per condition, the worst case is 14–25%,
  and `ridge_short` is no longer worse than persistence.
- ❌ **"I tested missing telemetry"** (unqualified). → "MCAR only; MNAR is next."
- ❌ **"The workload is realistic Internet traffic."** → "A controlled synthetic workload
  with realistic traffic characteristics."
- ❌ **"I drove the link to 94% and it handled it fine."** → It handled *constant-rate*
  traffic. Queueing comes from burstiness.
- ❌ **"This shows you need a graph model."** → It shows the *information* exists in a
  graph view.
- ❌ **"The pipeline is byte-exact"** (unqualified). → Byte-exact *per complete bin*; the
  residual sits in the final partial bin and at link-state changes.
- ❌ **Bluffing on a mechanism.** You have documented cases of being wrong twice on one bug
  and of breaking a passing measurement with your own fix. That is a stronger signal than
  knowing everything.

---

## 12. What's next (they will ask)

1. **MAR and MNAR masks** — drop probability as a function of true load. This is H1 and
   the realistic case.
2. **The masquerade experiment** — degrade observability on a stationary network and
   measure whether a drift detector fires (H2).
3. **Drift detection and adaptation** against matched-compute periodic retraining (H3).
4. **Longer horizons** (60 s), where persistence decays and seasonality should matter.
5. **Replication** — more runs and workload seeds; currently one run, three series.
6. **The literature survey** — overdue.

**Explicitly not yet:** GNNs, transformers, RL, LLM agents.

---

## 13. Self-test bank

Answer out loud, then check the section. Aim for 80%+ before an interview.

**Testbed and measurement**
1. Why is c4 half capacity? (§2)
2. Why does h5 attach to R3? (§2)
3. Why static routes and no ECMP? (§3)
4. Why is 40 ms the right RTT for a 10 ms link on `h1—s1—h2`? (§3)
5. What two independent observers are cross-checked, and at what bar? (§4)
6. Why `orig_len` and not captured length? (§4)
7. Why must capacity travel with every row? (§4)
8. Name the stop order, and why captures stop before counters. (§4)

**Forecasting**
9. What is the target and horizon, precisely? (§5)
10. Why are only three of twelve series meaningful? (§5)
11. Why no MAPE and no t-test? (§5)
12. Explain the moving-block bootstrap in one sentence. (§5)
13. What did rolling-origin evaluation reveal? (§5)
14. Why does seasonal-naive lose despite real seasonality? (§5)
15. What did Stage 3 recommend as the Stage 4 baseline, and why? (§5)

**Observability**
16. Define MCAR, MAR and MNAR, with a network example of MNAR. (§6)
17. How is value-blindness *enforced*? (§6)
18. Why Bernoulli per bin rather than a fixed count? (§6)
19. What is the persistence/forward-fill collision? (§6)
20. `strict` vs `lofc`: what does each cost? (§6)
21. Why is ΔMAE exactly zero under `strict`? (§6)
22. Why score against ground truth on the full test window? (§6)
23. What is the headline Stage 4B finding? (§6)

**Judgement**
24. Tell war story (h), (j) or (n) in under 90 seconds. (§8)
25. "None of your models beat persistence — so what?" (§9)
26. "Isn't MCAR too easy?" (§9)
27. What would you do differently? (§9)
28. Which hypotheses are tested, and which aren't? (§7)

---

## 14. Glossary (one line each)

| Term | Meaning here |
|---|---|
| **Ground truth** | PCAP-derived link load, captured independently of the telemetry under study |
| **Observability** | How much of the true state the predictor can see; the manipulated variable in Stage 4 |
| **Masquerade effect** | Telemetry degradation that looks like behaviour change at the model's input |
| **Persistence** | ŷ(b) = u(b−1): predict the last value |
| **MASE** | MAE ÷ in-sample one-step naive MAE; < 1 means beating naive |
| **Skill** | Fractional MAE reduction vs persistence |
| **Moving-block bootstrap** | Resample contiguous blocks so serial correlation survives resampling |
| **Rolling-origin** | Several train/select/test cut points in time, each re-selected before scoring |
| **MCAR / MAR / MNAR** | Missing completely at random / at random given observed / not at random (depends on the hidden value) |
| **Coverage** | Fraction of test bins for which a model can produce a prediction |
| **`strict` / `lofc`** | Predict only on observed inputs / last observation carried forward |
| **Staleness** | `bins_since_last_observed`; a function of the mask only |
| **Paired ΔMAE** | One model vs itself on the same covered bins, complete vs degraded inputs |
| **Clock skew** | Realtime minus monotonic elapsed time over a run; non-zero means a clock step |
| **D/D/1** | Deterministic arrivals and service; the queue stays empty below capacity |
| **ARL₀** | Average run length to a false alarm on stationary data; used to match detectors |

---

## 15. Questions worth asking them

- How do you handle missing or delayed telemetry — imputation, or does the model see the gaps?
- When a model degrades in production, how do you tell a pipeline problem from a real distribution shift?
- Do you retrain on a schedule or on a trigger? Have you compared them at matched cost?

These are open questions in the project, so the conversation stays real.

---

## 16. How complete is it? (give a straight answer)

Two honest numbers. They are my judgement from the Stage 0 checklist, not a measurement.

* **The measurement apparatus and the first forecasting experiments (Stages 0 to 4): done and frozen.** The testbed, ground truth, derivation, workload, baselines and the MCAR degradation experiment (with its corrections) are complete, tested and documented. About **100% of what Stages 0 to 4 set out to do**.
* **The research programme as a whole: roughly 35%.** The central question (can a system tell a change in the network from a change in its own observability, and does acting on that help?) has **not yet been tested**:

| Hypothesis | State | Estimate |
|---|---|---|
| H1 MNAR degrades faster than MCAR | MCAR reference built and measured; MNAR/MAR masks do not exist yet | ~25% (prerequisite only) |
| H2 detector false alarms rise with missingness (the masquerade) | no drift detector exists | 0% |
| H3 drift-triggered adaptation beats periodic retraining at matched compute | not started | 0% |
| H4 graph models vs flat models | one null cross-link probe only; no graph model | ~5% |
| H5 interval coverage under missingness | no uncertainty estimation | 0% |
| Literature survey | open and overdue (issue 11) | 0% |

If pushed for one sentence: *"The instrument is finished and verified; two of the questions it was built for have preliminary answers, and the central one is next."* Not claimed: anything about real networks, MNAR, drift, adaptation or graph models.

---

## 17. The documentation set and how this guide fits it

| Need | Open |
|---|---|
| "I have never seen this project: what is it, where is everything, what happens in a run?" | [`UNDERSTANDING_THE_PROJECT.md`](UNDERSTANDING_THE_PROJECT.md) |
| "I must explain, defend and be questioned on it" | this file |
| "What exactly changed, when, and why?" | [`CHANGELOG.md`](CHANGELOG.md) |
| "Show me the full results and how to run them" | [`README.md`](README.md) and `docs/` |

Suggested sequence: read the newcomer tour once, then this file §0, §10, §11 and §13, then rehearse §13 aloud. Each section of the tour names the matching section here (interview §n). If this guide and the README or the code ever disagree, **the code and the README win**; fix the guide.
