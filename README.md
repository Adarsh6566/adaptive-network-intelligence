# Adaptive Network Intelligence Under Changing and Incomplete Observability

A research project on short-horizon network forecasting when telemetry is incomplete **and** network behaviour is changing — and on whether a system can tell those two apart.

**Status (2026-10-27): Stage 4 Part B complete; its results were corrected for a training-label leak and followed up with a per-condition re-tuning experiment.**

- **The apparatus is calibrated and frozen** (Stage 2): ≤ 0.007% per-link error, zero capture drops, and a controlled link failure reproduced to six decimal places.
- **Stage 3:** a seven-layer seeded workload; on it, **no model in an eight-model ladder beats persistence by a margin the data can resolve.**
- **Stage 4:** a validated MCAR telemetry-degradation engine. Under forward-filled missing telemetry, **a fitted model is the most fragile on every link**. How fragile depends on tuning:
  - with hyperparameters tuned on complete data, the worst ridge model's error at 80% missingness is 57–83% higher than with complete inputs;
  - re-tuned for each missingness condition from that condition's own observed data, it is 14–25% higher (`ridge_full`), and `ridge_short` is no longer worse than persistence anywhere.

  *(Corrected 2026-10-27: an earlier version trained the fitted models on labels the mask had hidden. See the Stage 4 Part B section and the re-tuning follow-up.)*

Not yet built: MAR/MNAR missingness, drift detection, adaptation, uncertainty estimation, and neural or graph models.

> Short versions: [`docs/STAGE_2_CLOSURE.md`](docs/STAGE_2_CLOSURE.md) (apparatus), [`docs/stage3/prediction-baselines.md`](docs/stage3/prediction-baselines.md) (baselines), [`docs/stage4/prediction-under-missingness.md`](docs/stage4/prediction-under-missingness.md) (prediction under missing telemetry). New to the project: [`UNDERSTANDING_THE_PROJECT.md`](UNDERSTANDING_THE_PROJECT.md). For interviews: [`interview.md`](interview.md).

---

## 1. The problem

Network forecasting models consume telemetry. When telemetry degrades, the model's input distribution changes **even if the network is perfectly stationary** — so *observability change masquerades as behaviour change*. An adaptive system that retrains on that signal will discard a good model and refit on biased data, in response to its own broken plumbing.

Traffic forecasting is a crowded field. Drift detection is mature. Missing-data imputation is mature. **Their interaction is under-examined**, and that is where this project sits.

### Primary research question

> Under controlled degradation of telemetry and controlled changes in network behaviour, can a forecasting system reliably distinguish a change in the network's behaviour from a change in its own observability — and does acting on that distinction yield measurably better short-horizon link-utilization forecasts than observability-agnostic adaptation **at equal computational budget**?

It can be answered *no*. That is deliberate.

### Prediction target

Per-link utilization, one step ahead, all monitored links jointly, Δ = 10 s. Chosen because ground truth is exact and judgement-free, it derives from the cheapest universal telemetry, and **every model family from persistence to a spatio-temporal GNN can consume it on identical inputs** — which is what makes the baseline comparison fair rather than rigged.

Full framing, hypotheses and metrics: [`STAGE0-FOUNDATION.md`](STAGE0-FOUNDATION.md).

---

## 2. Current state

| Stage | What | Status |
|---|---|---|
| **Stage 0** | Conceptual foundation: research question, 5 falsifiable hypotheses, definitions, metrics, scope | ✅ Complete |
| **Stage 1** | Testbed design: topology, ground truth, tools, experimental architecture | ✅ Complete |
| **Stage 2 · Part A** | First controlled run design | ✅ Complete |
| **Run 0** | Plumbing validation (`h1 — s1 — h2`, 1 flow) | ✅ PASS 29/29 (`run0_smoke_20260925T054452Z`) |
| **Run 0-TC** | TCLink calibration (shaping + delay) | ✅ PASS 43/43 (`run0tc_calib_20260925T062749Z`) |
| **Hardening** | Deterministic source ports, 30 s warm-up | ✅ PASS (both regressions) |
| **Diamond-plus** | 5-router topology + static routing | ✅ PASS 14/14 × 3 profiles |
| **Run 1** | Diamond-plus calibration, 3 flows | ✅ **PASS on all three runs: 09-25 31/31, then 09-29 31/31 and 33/33** |
| **Reproducibility** | Run 1 re-executed 4 days later, after a reboot | ✅ PASS, 0.017% per-link error |
| **Stage 2 · Part B** | Offline derivation: PCAP → bins → rate → utilization | ✅ **PASS 41/41** |
| **Link identification** | Warm-up ARP sweep; direction derivable on all 12 directed links | ✅ PASS 12/12 |
| **Run 2** | First controlled event: c1 fails, A+B reroute, c4 → 93.78% | ✅ **PASS 50/50** |
| **Apparatus audit** (10-05) | 30 modules read end to end: 29 defects fixed, 2 false claims corrected, 3 left standing | ✅ 26/26 derived CSVs byte-identical after |
| **Stage 3 · Part A** | Seven-layer seeded workload; canonical run `s3pilot_workload_v1_20261005T092544Z` | ✅ **PASS 30/30** |
| **Stage 3 · Part B** | Prediction baselines, complete telemetry, H = 10 s | ✅ 75/75 tests — nothing beats persistence resolvably |
| **Stage 4 · Part A** | MCAR degradation engine, 7 rates × 20 replicates | ✅ 36/36 tests |
| **Stage 4 · Part B** | Prediction under incomplete observability | ✅ 45/45 tests — fitted models most fragile under forward-fill (corrected 2026-10-27); size depends on tuning (re-tuning follow-up, 8/8 tests) |
| MAR / MNAR | Missingness that depends on load | ⬜ Next |
| Drift · adaptation · uncertainty | Detect behaviour change; tell it apart from observability change | ⬜ Not started |

**The research has started; its central question has not yet been tested.** The first two forecasting results are in: how predictable the network is with complete telemetry (Stage 3), and how that degrades when telemetry goes missing at random (Stage 4). The masquerade question — can a system tell observability change from behaviour change — needs MNAR masks and a drift detector, neither of which exists yet.

Run 1 remains a **unit test for the pipeline**, not a forecasting dataset: every complete 10 s bin reads exactly `0.31260000`, so a constant predictor scores perfectly. The Stage 3 workload is the forecasting dataset.

---

## 3. The testbed

### Diamond-plus topology

```
                  R2
                /    \          c1: R1-R2  20 Mbps / 10 ms   primary
              /        \        c2: R2-R4  20 Mbps / 10 ms   primary
            R1          R4      c3: R1-R3  20 Mbps / 10 ms   secondary
              \        /        c4: R3-R4  10 Mbps / 10 ms   BOTTLENECK
               \      /         c5: R1-R5  20 Mbps / 25 ms   tertiary
                 R3             c6: R5-R4  20 Mbps / 25 ms   tertiary
            R1 -- R5 -- R4
                                h1,h2 -> R1    h3,h4 -> R4    h5 -> R3
```

5 routers (Linux network namespaces with `ip_forward=1`), 5 hosts, 6 core links, 5 access links (100 Mbps / 1 ms), **22 interfaces**, no switch.

**Two design choices do the work:**

- **c4 is deliberately half capacity.** When c1 later fails and traffic reroutes via R3, it lands on a 10 Mbps link — so *a link failure congests a link that did not fail*. That non-local, spatially structured step is the best single test case in the testbed.
- **h5 hangs off R3, which is also transit.** So c3/c4 carry two processes with different drivers. Without a node like that, every link's load has exactly one explanation and the correlation matrix is degenerate.

### Addressing

Core links are point-to-point `/30`s (`10.100.<link>.0/30`, router_a = .1, router_b = .2). Each host gets its own `/24` so no router ever holds two interfaces in the same subnet: **host N is `10.0.N.1`, gateway `10.0.N.254`.**

### Routing

Static routes only, in three swappable profiles — **exactly one installed at a time**, because two would give the kernel equal-cost next hops and let it hash flows, and a hash-selected path is not a controlled path.

| Profile | Path | Verified RTT (min) |
|---|---|---|
| `primary_r2` | R1 → R2 → R4 | 44.20 ms (theory 44) |
| `alt_r3` | R1 → R3 → R4, crosses the bottleneck | 44.29 ms (theory 44) |
| `alt_r5` | R1 → R5 → R4 | 104.30 ms (theory 104) |

No dynamic routing protocol: convergence timing is an *uncontrolled* variable, and we would have to infer from telemetry when a route changed — but inferring change from telemetry is the thing this project evaluates.

### Measurement architecture

```
  traffic generators (seeded, deterministic source ports)
            |
  Mininet namespaces + TCLink (HTB rate + netem delay)
            |
  +-----------------+------------------+-------------+--------------+
  | tcpdump x 22    | counters @100 ms | ping probes | host CPU/mem |
  | (snaplen 96)    | /proc/<pid>/     |   @1 Hz     |   @1 Hz      |
  | GROUND TRUTH    |  net/dev         |             |  VALIDITY    |
  +-----------------+------------------+-------------+--------------+
            |
  raw/ (immutable)  ->  derived/  ->  observability/   [Stage 2 B-I]
```

**Key invariants:**

- **PCAP is ground truth and never a model input.** Using it as a feature would be cheating — it is information a deployed system would never have.
- **Counters are read via `/proc/<pid>/net/dev`.** Namespace interfaces do not appear in root's `/sys/class/net/`, and a shell round-trip per sample would be far too slow at 100 ms × 22 interfaces.
- **Cumulative counters are recorded raw.** Differencing and wrap handling happen offline, so a missed poll corrupts two intervals exactly as it does with real SNMP.
- **Actual read timestamps, never nominal `k × 0.1 s`.** Measured jitter is real (0.019–0.181 s under 22-interface load); dividing by the nominal interval would inject load-correlated bias.
- **Capacity is explicit metadata, never inferred from throughput** — otherwise utilization is circular.

### Run phase structure

```
  captures + counters + host metrics start
            |
  traffic starts  -->  WARM-UP (30 s, flowing but NOT measured)
            |
  MEASUREMENT WINDOW OPENS   <- probes start here, so all samples are in-window
            |
  measured traffic (300 s)
            |
  traffic stops  -->  quiet period (1 s, link drains)
            |
  MEASUREMENT WINDOW CLOSES
            |
  stop order: traffic -> probes -> CAPTURES -> counters -> host metrics
```

Warm-up bounds the window's *start*; the quiet period bounds its *end*. Captures stop **before** the counter sampler — reversing that was what fixed the original byte-accounting mismatch.

---

## 4. Results so far

### Run 1 — Diamond-plus calibration (`run1_diamond_20260925T085845Z`, 31/31 PASS)

Three deterministic CBR UDP flows, `primary_r2`, 30 s warm-up + 300 s measured.

| Flow | Path | Ports | Rate | Links |
|---|---|---|---|---|
| A | h1 → R1 → R2 → R4 → h3 | 5101→5001 | 500 pps | c1, c2 |
| B | h2 → R1 → R2 → R4 → h4 | 5102→5002 | 250 pps | c1, c2 |
| C | h5 → R3 → R4 → h3 | 5103→5003 | 375 pps | c4 |

**Per-link attribution, from measured 5-tuples:**

| Link | Flow A | Flow B | Flow C | Meas. Mbps | Util | Error vs theory |
|---|---|---|---|---|---|---|
| c1 | 149,969 | 74,984 | **0** | 6.1908 | 0.3095 | **0.021 %** |
| c2 | 149,974 | 74,987 | **0** | 6.1911 | 0.3096 | **0.017 %** |
| c4 | **0** | **0** | 112,478 | 3.0955 | 0.3095 | **0.020 %** |
| c3/c5/c6 | 0 | 0 | 0 | 0 | 0 | — |

Wire size 1042 B/packet (1000 + 8 UDP + 20 IPv4 + 14 Ethernet) matched exactly. All three loaded links land on the same ~31 % utilization from *different* absolute rates on *different* capacities — a hardcoded capacity anywhere would surface as c4 reading 15.6 %.

0 capture drops on all 22 interfaces · CPU peak 2.1 % · RTT min 44.083 / 24.069 ms against theory 44 / 24 · zero residue after cleanup.

Detail: [`docs/stage2/run1-results.md`](docs/stage2/run1-results.md).

### Reproducibility — same config, four days later, after a reboot

Re-executed on 2026-09-29: **PASS**, per-link error 0.017 %, zero capture drops, zero residue. Two things differed and both are recorded rather than smoothed over. Counter cadence was *tighter* (0.0976–0.1022 s against 0.019–0.181 s). Host CPU was ~6× higher (mean 3.62 %, peak 9.28 %) because source files were read over the 9P mount **while the run was measuring** — self-inflicted, far below the 90 % gate, and a reminder that concurrent access to the VM is visible in the metric.

### Stage 2 Part B — offline derivation (41/41 PASS)

```
PCAP -> per-packet records -> 10 s bins -> rate -> utilization
          (orig_len)      (egress only)      x8/Δ    ÷ capacity
                                 |
      kernel counters -----------+-> independent cross-check, not the source
```

Derived independently of the existing validator: 15 unit checks against synthetic captures with chosen lengths and timestamps, plus 26 known-answer checks against Run 1.

| Link | Expected | PCAP workload | Counter total | Utilization | Status |
|---|---:|---:|---:|---:|---|
| c1 R1→R2 | 6.2520 Mbps | **6.2520** | 6.2528 | **0.31260000** | PASS |
| c2 R2→R4 | 6.2520 Mbps | **6.2520** | 6.2528 | **0.31260000** | PASS |
| c4 R3→R4 | 3.1260 Mbps | **3.1260** | 3.1268 | **0.31260000** | PASS |

Across all 30 complete bins on all three links: standard deviation **0**, error **0.000000 %**. PCAP and kernel counters agreed **byte-exactly in 30/30 bins**, summed difference **0 B**.

The strongest single result is the reconciliation. The independent derivation differed from `link_attribution.json` by 0.0293 % — traced not to a bug but to two different window definitions, both defensible: this pipeline uses the declared window in `measurement_window.json`, while `validate_run1.py` narrows to the first and last in-window *counter sample*. Re-deriving over the validator's own window reproduces its byte totals **exactly**: c1 234,401,026 vs 234,401,026, 0.0000 % on all three links. Two independently written derivations agree to the byte when given the same window.

Derivation is deterministic — repeated runs produce a byte-identical CSV. Output lands in `<run>/derived/`; `raw/` is never written.

Detail: [`CHANGELOG.md`](CHANGELOG.md) (2026-09-29 entries).

### The derived schema

`derived/link_telemetry_<Δ>s.csv` — one row per directed link per time bin. This is the contract every later stage consumes, so the column set is deliberate rather than convenient:

```
identity     run_id  bin_index  bin_start_epoch  bin_end_epoch  delta_s  bin_complete
topology     link_id  src_node  dst_node  direction  egress_iface  role  capacity_bps
pcap         pcap_bytes_total     pcap_packets_total
             pcap_rate_bps_total  pcap_utilization_total
             pcap_bytes_workload  pcap_packets_workload
             pcap_rate_bps_workload  pcap_utilization_workload
counters     counter_bytes  counter_packets  counter_span_s  counter_samples_used
             counter_rate_bps  counter_utilization
provenance   mac_binding_source
```

Four choices in there are load-bearing:

- **`_total` vs `_workload` are both kept, and both named.** `_total` is everything on the wire — workload plus probe ICMP plus ARP — and is what the kernel counter also measures, so the two are directly comparable. `_workload` is the declared flows only, matched on the full 5-tuple. An unqualified `rate` would be read as the workload rate and overstate it by ~0.013%; collapsing the two would make a change in *probing* indistinguishable from a change in *traffic*.
- **`capacity_bps` travels with every row.** Storing only utilization would make a planned capacity-change experiment indistinguishable from a traffic change.
- **`bin_complete` flags a bin shorter than Δ.** In Run 1 the final bin is 3.08 s *and* falls after traffic stop, so it reads near zero — it is invalid twice over. It is flagged rather than dropped, because dropping it would hide that the measurement window and the traffic interval are not the same thing.
- **An unmeasured field is empty, never zero.** A direction whose MAC binding could not be established from ARP has empty PCAP columns and `mac_binding_source = unresolved`. "Measured zero traffic" and "no measurement" must stay distinguishable — in a project about degraded observability, conflating them would be self-defeating.

A note for whoever reads the numbers: the whole-window `_total` figure sits ~0.02% away from the counter figure, and that residual lives **entirely in the final partial bin**. Across complete bins the two agree byte-for-byte and their differences sum to exactly 0 B. A sample-alignment offset only matters where the rate is *changing*: mid-run it cancels, at the traffic-stop boundary it does not.

### Direction is derived from evidence, not assumed

`tcpdump` on `R1-c1` captures **both** directions, so a per-interface byte total is not a directed measurement. Each direction is derived from its **egress** interface only — frames whose source MAC belongs to the capturing interface — which makes the PCAP figure and the kernel's `tx_bytes` describe the same quantity.

The MAC↔node binding is **learned from ARP** in the capture itself, since configuration already states that `10.100.1.1` is `R1-c1`. In Run 1 that binding turned out to be incidental: c1/c2/c4 carried ARP because workload crossed them, c3/c5/c6 carried none at all, and only **6 of 12** directed links were derivable.

A warm-up sweep now makes it deterministic — every core link is pinged in both directions after flushing that neighbour entry, guaranteeing an ARP exchange inside the capture. Result: **12/12 directed links resolved, in 0.329 s of a 30 s warm-up.** Where ARP is still absent the derivation reports `direction_unresolved` and leaves the PCAP columns empty rather than guessing; the counter columns remain populated, because `tx_bytes` is directional by construction.

### Run 2 — first controlled event (50/50 PASS)

`run2_c1_failure_20260930T095742Z`. The Run 1 workload, unchanged, with one intervention: **c1 fails at t = 153.7 s** and A/B reroute `R1→R3→R4` onto the 10 Mbps c4 that already carries C. This is the scenario the topology was designed for, and until now it had never been exercised.

| Link | Pre-event | Post-event | Predicted | Status |
|---|---:|---:|---:|---|
| c1 | 0.312600 | 0.000000 | 0 | PASS |
| c2 | 0.312600 | 0.000000 | 0 | PASS |
| c3 | 0.000000 | 0.312600 | 0.3126 | PASS |
| **c4** | 0.312600 | **0.937800** | **0.9378** | PASS |

14 pre-event and 13 post-event complete bins, **standard deviation 0** on every link. `c4` tripled while flow C's path, rate and links were never touched — a wholly non-local change.

**Link failure and routing change are separate events with a measured gap.** Taking c1 down withdraws the connected `/30`, so R1's static route stops being usable and A/B blackhole at the ingress router until `alt_r3` is installed. That outage is ground truth, not an artifact: the gap is a configured `convergence_delay_s`, recorded, and measured at 1.999978 s. Events fired within **0.17 ms** of schedule.

**The transition bin confirms the event timing arithmetically.** Bin 15 spans 150–160 s with the failure at 153.7 s, so c1 carried A+B for 3.7 s of it:

```
 bin  t_off        c1        c2        c3        c4
  14  140.0  0.312642  0.312600  0.000000  0.312600
  15  150.0  0.115662  0.116037  0.134043  0.580019   <- event at 153.7 s
  16  160.0  0.000000  0.000000  0.312600  0.937800
```

0.37 × 0.3126 = **0.115662**, measured **0.115662** — six decimal places. c3's rise lags its own event by ~12 ms, which is the measured cost of four `ip route replace` calls plus forwarding the first packet.

**93.78% utilization produced almost no queueing, and that needs stating carefully.** h1→h3 RTT mean went 44.140 → 44.246 ms, a rise of **0.106 ms**; p95 44.200 → 44.700; minimum unchanged at exactly 44.100 both sides, confirming nominal path delay really is identical on both paths. Zero congestion loss: flow C lost 0 packets throughout, and the only loss anywhere was the 2 s routing outage (A 1005, B 503 — exactly 2 s of each flow's rate).

The reason matters more than the number: queue growth at high utilization is a property of **burstiness**, not of utilization alone. Three constant-rate flows arrive almost periodically, which approximates D/D/1, where the queue stays near empty even at 94%. **This must not be generalised to "94% is harmless"** — a real network at 94% with bursty traffic would behave very differently. It is a property of this deliberately unrealistic workload.

**PCAP/counter skew concentrates at the link-state change.** 28–29 of 30 complete bins are byte-exact on every core link, but bin 15 carries ~15 packets of skew (c1 −16672 B, c2 −15630 B, c3 +15630 B, c4 +15630 B). Unlike Run 1 the whole-run sum does **not** cancel to zero — it is ±15630 B, 0.0067% of the link's traffic and far inside the 0.5% gate. The signs are consistent: links losing traffic under-capture relative to the counter, links gaining it over-capture. A link-state change is precisely where two observation points diverge, so this is a different regime from steady-state ±1-packet skew and is recorded as such.

Ground truth lives in `raw/ground_truth_events.json` as **labels, not observations** — true because we caused them. A change detector will later be scored against them, and a label inferred from the same telemetry the detector reads would be circular.

### Stage 3 Part A — a workload worth forecasting (30/30 PASS)

Run 1's series have zero variance, so persistence scores perfectly and nothing can be learned. Stage 3 adds a **controlled synthetic workload with realistic traffic characteristics** on the unchanged topology. It is not a sample of real Internet traffic, and no such claim is made.

| Layer | Mechanism | Purpose |
|---|---|---|
| A background | 4 low-rate UDP streams | floor on every loaded link |
| B diurnal | multiplier, 600 s period | learnable seasonality |
| C burst | 5 ON/OFF UDP sources, Pareto ON (α 1.4) | bursts that survive aggregation |
| D short TCP | Poisson arrivals, lognormal sizes | flow-level variability, closed loop |
| E long TCP | 4 paced connections | sustained competing load |
| F controlled UDP | 3 CBR streams | arithmetically checkable anchor |
| G probes | 1 Hz ping | RTT |

Demand is **precomputed** from config + seed and replayed, so intended demand is a recorded input. Seeds are BLAKE2b-derived **by name**, so changing one layer cannot disturb another. A 1.6× intensity event on the open-loop layers fires at +903.5 s and is recorded as a label.

Canonical run `s3pilot_workload_v1_20261005T092544Z`: 60 s warm-up, 1800 s measured (3 diurnal cycles), clock skew −7 µs, zero capture drops, PCAP vs counters worst **0.0055%**.

| link | mean | sd | p95 | max | >90% |
|---|---:|---:|---:|---:|---:|
| c1 R1→R2 | 0.4605 | 0.1229 | 0.6878 | 0.7718 | 0% |
| c3 R1→R3 | 0.4160 | 0.1348 | 0.7277 | 0.7790 | 0% |
| c4 R3→R4 | 0.4699 | 0.1814 | 0.8283 | 0.9523 | 2.8% |

- Lag-1 ACF is 0.735–0.783, and the 600 s period is recovered **blind** at 560–590 s.
- Cross-link correlation is 0.664–0.698. c1 ≡ c2 (r = 1.0000) by routing, not as a finding.
- c5/c6 are idle by construction, because R5 hosts nothing.

So there are **three distinct loaded series**, not twelve.

Detail: [`docs/stage3/workload-design.md`](docs/stage3/workload-design.md). Two preserved companions:
- the first pilot, which predates the audit fixes;
- an **invalid** run whose host suspended mid-measurement (realtime +7412.8 s vs monotonic 1804 s). It was caught by `clock_skew_s` and kept, with `INVALID.md`.

### Stage 3 Part B — prediction baselines (75/75 tests)

One-step-ahead directed utilization at **H = 10 s**, 180 bins, chronological split 108 / 36 / 36. The intensity event falls in training; the test window lies wholly after it. Five leakage controls are each *tested*: structural, behavioural (future set to −999), spatial, fitting and selection. Intended demand and the event label are deliberately excluded as inputs.

| model | macro MAE (c1, c3, c4) | macro skill vs persistence | rolling-origin folds beaten |
|---|---:|---:|---:|
| persistence | 0.08143 | 0 | reference |
| **ridge_short** | **0.08029** | **+0.96 %** | 11/15 |
| ewma | 0.08383 | −3.9 % | 11/15 |
| ridge_cross_short | 0.08577 | −7.4 % | 11/15 |
| ar_ols | 0.08767 | −8.7 % | 10/15 |
| ridge_full | 0.08916 | −12.4 % | 4/15 |
| window_mean_6 | 0.09141 | −13.4 % | 8/15 |
| seasonal_naive_60 | 0.11640 | −43.8 % | 3/15 |

**No model beats persistence by a margin the dataset can resolve.** Every moving-block bootstrap interval (60 s blocks) that excludes zero does so on the losing side. There is no p-value, because one-step errors with lag-1 autocorrelation of ~0.75 are not independent.

- **Seasonality is real but doesn't help at 10 s.** Lag 60 carries ACF ≈ 0.3; lag 1 carries ≈ 0.75.
- **Rolling-origin overturned a single-split winner.** `ridge_full` (48 training rows for 14 features) wins only 4/15 folds, with mean skill −0.45.
- **Neighbour-link lags added nothing.** That is a null result at this scale (3 series, 180 bins), not evidence against graph models.

Carried forward: persistence as the primary baseline, `ridge_short` as the secondary. Detail: [`docs/stage3/prediction-baselines.md`](docs/stage3/prediction-baselines.md).

### Stage 4 Part A — MCAR degradation engine (36/36 tests)

Telemetry bins are removed **independently with probability p**, at rates 0, 10, 20, 30, 40, 60 and 80%, with 20 replicate masks per rate. A removed value is **empty, never zero, and never imputed**.

- **Value-blind by signature.** `mcar_mask(n_bins, rate, rng)` is never handed the values, so it cannot condition on what it hides.
- **Bernoulli per bin, not a fixed count.** Realized rates scatter and are reported; a fixed count would induce dependence between bins.
- **Own seed tree** (master 48260106, BLAKE2b domain `obsv1:`), separate from the workload's.
- **Staleness recorded.** `bins_since_last_observed` is recorded per bin; it is a function of the mask only, so it leaks nothing.
- **Independence diagnostic flat**, max |z| 2.18. Regeneration is byte-identical.

Detail: [`docs/stage4/observability-engine.md`](docs/stage4/observability-engine.md).

### Stage 4 Part B — prediction under incomplete observability (45/45 tests)

Same run, same 10 s horizon, but on the **Δ = 1 s** surface (1,804 bins). At Δ = 10 s, 80% missingness would leave only 1–2 test points. Every lag, block, guard and split is re-expressed **in seconds**, not copied as bin indices. Design decisions were recorded before any code: [`docs/stage4/part-b-design-decisions.md`](docs/stage4/part-b-design-decisions.md).

How to handle a gap is an **explicit experimental factor**:
- `strict` predicts only when every required input was observed;
- `lofc` carries the last observation forward and records how stale it was.

Every number is a **paired** comparison of a model against itself on the same bins, scored against ground truth on the full 360-bin test window at every rate.

- **Two currencies.**
  - Under `strict`, the point-lag models' ΔMAE is **exactly 0** at every rate. That is an identity: a lag is either observed, or the model abstains. Their damage is all to coverage, which falls exactly as the input count predicts: persistence 1−p, drift (1−p)².
  - AR(45) on c4 needs 45 consecutive observed bins, so it has **zero coverage at 10% MCAR**.
  - Under `lofc`, coverage stays at 1.000 and the error moves instead.
The next three findings use Part B's protocol: hyperparameters selected once on **complete** validation data and held fixed at every rate.

- **The fitted models are the most fragile.** Trained only on what was collected, at 80% `lofc` the most fragile model on every link is a ridge model (ΔMAE +83% on c1, +61% on c3, +57% on c4), and `ridge_short` ends below persistence on all three links.
- **Window-averaging is the most robust.** `window_mean` is the least-degraded non-naive model on every link (+3.0% to +7.9%) and the best model at 80% on c3 and c4. On c4 EWMA, best at 0% by 0.09%, falls to 2nd behind it.
- **Model choice matters more under missingness, not less.** On c4 the ladder's MAE spread widens from 0.047 at 0% to 0.105 at 80%.

**Re-tuning follow-up (2026-10-27).** The hyperparameters were then re-selected for every condition, using only that condition's observed training labels and validation targets. The test window was never read during selection, and the protocol and decision rule were committed before the run. Results:
- **What holds:** a fitted model is still the most fragile on every link, now `ridge_full` (+25% c1, +14% c3, +19% c4), and it is still worse than persistence on c3 and c4. The pre-declared verdict is SUPPORTS.
- **What shrinks or reverses:**
  - the worst case falls from 57–83% to 14–25%;
  - `ridge_short` is above persistence on every link: its complete-data λ = 100 was the problem, and re-tuned it mostly picks λ = 10;
  - `window_mean` gets resolvably *worse* with re-tuning on c3 and c4, consistent with noisy selection on ~72 observed validation bins.

So the size of the fragility is specific to complete-data tuning. The spread figure above was not re-measured under re-tuning. Detail: [`docs/stage4/retuning-under-missingness.md`](docs/stage4/retuning-under-missingness.md).
- **Forward-filled persistence loses nothing measurable.** Carrying a stale value forward acts as a crude smoother.

**Correction (2026-10-27).** The first version trained the fitted models on labels taken from the complete series, including bins the mask had removed, which made them look far more robust than they are. Its headline — "the complete-data winner is the most fragile", EWMA falling from 1st to 5th — is withdrawn. Fixed in `b8aeccf`; the superseded outputs are kept in `experiments/prediction_degraded_v1_label_leak/`.

Not claimed: anything about MNAR, drift, adaptation, real Internet traffic, or fitted models in general (one workload, linear models, and a fragility whose size depends on how hyperparameters are tuned). Detail: [`docs/stage4/prediction-under-missingness.md`](docs/stage4/prediction-under-missingness.md).

---

## 5. Running it

Requires root (Mininet creates namespaces and veth pairs). On this machine `wsl -u root` gives passwordless root.

```bash
# Topology only - build, validate, tear down
wsl -d Ubuntu -u root -- python3 /home/bits/ani/code/run0/topo_check.py --config /home/bits/ani/configs/diamond_plus.yaml
```

```bash
# ... on an alternate routing profile
wsl -d Ubuntu -u root -- python3 /home/bits/ani/code/run0/topo_check.py --config /home/bits/ani/configs/diamond_plus.yaml --profile alt_r3
```

```bash
# ... with an interactive Mininet CLI (nodes / net / links / dump / h1 ping -c 5 h3)
wsl -d Ubuntu -u root -- python3 /home/bits/ani/code/run0/topo_check.py --config /home/bits/ani/configs/diamond_plus.yaml --cli
```

```bash
# Full Run 1 calibration (~6 min)
wsl -d Ubuntu -u root -- python3 /home/bits/ani/code/run0/run0.py --config /home/bits/ani/configs/run1_diamond.yaml
```

```bash
# Short shakeout (~25 s) - always run this before committing to a long run
wsl -d Ubuntu -u root -- python3 /home/bits/ani/code/run0/run0.py --config /home/bits/ani/configs/run1_shakeout.yaml
```

```bash
# Run 2 event shakeout (~70 s) - fires the c1 failure and checks it was recorded
wsl -d Ubuntu -u root -- python3 /home/bits/ani/code/run0/run0.py --config /home/bits/ani/configs/run2_shakeout.yaml
```

```bash
# Run 2: full controlled-event experiment (~6 min)
wsl -d Ubuntu -u root -- python3 /home/bits/ani/code/run0/run0.py --config /home/bits/ani/configs/run2_c1_failure.yaml
```

Offline derivation. Needs no root in principle, but run directories are root-owned because the runs that created them were, so it is simplest to derive as root too. It reads `raw/` and writes `derived/`; it never modifies a raw artifact.

```bash
# Derive directed core-link telemetry at 10 s bins (~3 s)
wsl -d Ubuntu -u root -- python3 /home/bits/ani/code/run0/derive_run.py --run /home/bits/ani/experiments/runs/<run_id> --delta 10
```

```bash
# Validate the derivation: 15 unit checks + 26 known-answer checks
wsl -d Ubuntu -u root -- python3 /home/bits/ani/code/run0/validate_derived.py --run /home/bits/ani/experiments/runs/<run_id> --delta 10
```

```bash
# Unit checks only - no artifact needed, runs in under a second
wsl -d Ubuntu -u root -- python3 /home/bits/ani/code/run0/validate_derived.py --unit-only
```

Stage 3 — layered workload (needs root) and its analysis:

```bash
# Workload shakeout (~2 min, diurnal period compressed to 30 s) - run before the full workload
wsl -d Ubuntu -u root -- python3 /home/bits/ani/code/run0/run0.py --config /home/bits/ani/configs/workload_shakeout.yaml
```

```bash
# Full Stage 3 workload run (~31 min: 60 s warm-up + 1800 s measured)
wsl -d Ubuntu -u root -- python3 /home/bits/ani/code/run0/run0.py --config /home/bits/ani/configs/workload_v1.yaml
```

```bash
# Measure what the workload actually produced
wsl -d Ubuntu -u root -- python3 /home/bits/ani/code/run0/analyze_workload.py --run /home/bits/ani/experiments/runs/<run_id>
```

Stages 3 B and 4 are offline and read the committed canonical run; no root is needed. Run them from the repository root:

```bash
# Stage 3 Part B - baseline ladder, then its tests
cd /home/bits/ani && python3 code/prediction/checkpoint_b.py && python3 code/prediction/test_checkpoint_b.py
```

```bash
# Stage 4 Part A - generate MCAR masks (7 rates x 20 replicates), then the engine tests
cd /home/bits/ani && python3 code/observability/generate_mcar.py --delta 10 --replicates 20 && python3 code/observability/test_observability.py
```

```bash
# Stage 4 Part B - prediction under missingness (~2 min), plots, tests
cd /home/bits/ani && python3 code/stage4b/pb_run.py && python3 code/stage4b/pb_plots.py . && python3 code/stage4b/test_stage4b.py
```

```bash
# Stage 4 Part B follow-up - per-condition re-tuning (~70 s); refuses to overwrite its evidence
cd /home/bits/ani && python3 code/stage4b/test_retune.py && python3 code/stage4b/pb_retune.py
```

---

## 6. Repository layout

```
ani/
|- README.md                      this file
|- CHANGELOG.md                   every change, chronologically
|- UNDERSTANDING_THE_PROJECT.md   plain-language tour for newcomers
|- interview.md                   study guide for explaining and defending this project
|- STAGE0-FOUNDATION.md           research question, hypotheses, metrics, scope
|- STAGE1-DESIGN.md               testbed design and exit criteria
|
|- .vscode/                       interpreter, search excludes, run tasks
|- .gitignore / .gitattributes    artifact CSVs are -text: they must round-trip byte-exact
|
|- code/run0/                     the shared apparatus (30 modules, ~7,700 lines)
|   |- run0.py                    experiment runner: phases, orchestration, cleanup
|   |- topo_check.py              topology-only validator
|   |- manifest.py                config resolution, `extends:`, derived expectations
|   |- env_record.py              env.json - versions, hardware, git state
|   |- topology.py                Run0Net (single-switch fixture)
|   |- topology_diamond.py        DiamondPlusNet - routers, static routes, path tracing
|   |- traffic.py                 multi-flow CBR UDP orchestration + offered load
|   |- udp_sender.py/udp_sink.py  the generators (run inside namespaces)
|   |- capture.py                 tcpdump supervision + drop statistics
|   |- counters.py                100 ms sampler via /proc/<pid>/net/dev
|   |- probes.py                  ping RTT probes + warm-up link identification sweep
|   |- host_metrics.py            CPU/memory validity sampling
|   |- pcap_reader.py             stdlib pcap parser; read() aggregates, iter_packets() streams
|   |- events.py                  events.jsonl on the shared clock
|   |- tabular.py                 the ONE place output format is decided (CSV today)
|   |- derive.py                  PART B: link/direction map, ARP MAC learning, binning, rate
|   |- derive_run.py              PART B: run dir -> derived/, with provenance
|   |- validate.py                Run 0 / Run 0-TC validation
|   |- validate_run1.py           Run 1 per-link attribution; events_expected flag; clock check
|   |- validate_derived.py        PART B: 15 unit checks + 26 known-answer checks
|   |- validate_run2.py           RUN 2: pre/post steady states, transition, flow movement
|   |- seeds.py                   STAGE 3: BLAKE2b name-keyed sub-seeds from one master seed
|   |- workload_schedule.py       STAGE 3: config + seed -> explicit per-second demand
|   |- workload.py / workload_udp.py / tcp_client.py / tcp_server.py   the layered generators
|   |- validate_workload.py       STAGE 3: validator for layered-workload runs
|   |- analyze_workload.py        STAGE 3: measured workload characteristics
|
|- code/prediction/               STAGE 3 B: baseline ladder (17 modules, ~3,600 lines)
|   |- dataset.py splits.py features.py   loader, chronological split, causal features
|   |- baselines.py models.py linalg.py   persistence ... ridge; hand-written OLS/Cholesky
|   |- metrics.py compare.py robustness.py  MAE/MASE/skill, block bootstrap, rolling origin
|   |- checkpoint_a.py checkpoint_b.py      the two checkpoints; test_*.py their tests
|
|- code/observability/            STAGE 4 A: MCAR engine (7 modules, ~1,400 lines)
|   |- degrade.py obs_seeds.py generate_mcar.py   value-blind masks, seed tree, generator
|   |- gapstats.py diagnostics.py obs_plots.py    run lengths, staleness, independence check
|
|- code/stage4b/                  STAGE 4 B: prediction under missingness (7 modules)
|   |- pb_core.py pb_ladder.py pb_run.py pb_plots.py test_stage4b.py
|   |- pb_retune.py test_retune.py           follow-up: per-condition re-tuning
|
|- configs/                       every experimental constant lives here
|   |- diamond_plus.yaml          topology, addressing, routing profiles, link identification
|   |- run1_diamond.yaml          Run 1 (extends diamond_plus.yaml)
|   |- run2_c1_failure.yaml       Run 2 event schedule (extends run1_diamond.yaml)
|   |- workload_v1.yaml           Stage 3 seven-layer workload (+ workload_shakeout.yaml)
|   |- run0.yaml, run0_tc.yaml, run0_shakeout.yaml, run1_shakeout.yaml, run2_shakeout.yaml
|
|- docs/
|   |- STAGE_2_CLOSURE.md   canonical Stage 2 record
|   |- stage0/    networking foundations . definitions . methods . research framing
|   |- stage1/    testbed concepts . topology . ground truth . traffic . method
|   |- stage2/    Part A . Run 0 . Run 0-TC . Diamond-plus . Run 1 . Run 2 results
|   |             + run2-final-summary.json (machine-readable, measured values)
|   |- stage3/    workload-design.md . prediction-baselines.md
|   |- stage4/    observability-engine.md . part-b-design-decisions.md . prediction-under-missingness.md
|   |             . retuning-under-missingness.md
|   |- environment/offline_packages.md
|
|- experiments/
|   |- runs/                      43 run directories (~15 GB on disk) - raw/ IMMUTABLE, never edited
|   |- prediction/                Stage 3 B results, predictions, plots
|   |- observability/             Stage 4 A masks, diagnostics, plots (2.4 MB)
|   |- prediction_degraded/       Stage 4 B degradation curves, results, plots
|   |- prediction_degraded_retuned/   Stage 4 B follow-up: fixed vs per-condition re-tuned
|   |- prediction_degraded_v1_label_leak/   superseded first Part B run, kept as evidence
```

59 Python modules, ~14,300 lines, and no dependency beyond PyYAML. WSL has no outbound TCP, so numpy and friends can't be installed: linear algebra is hand-written and plots are hand-written SVG.

There is no test framework, and that is a convention, not a gap. Validation and tests are standalone scripts that print `[PASS] name  detail` and a verdict line, built on the `Result` class in `validate.py`. Later stages follow it (`test_*.py`) rather than introducing pytest.

> `code/run0/` now holds the shared apparatus for every run and is a misnomer. Renaming is deferred to avoid churning working import paths.

### Artifact structure

```
run1_diamond_20260929T062930Z/
|- manifest.yaml + manifest.sha256   fully resolved config, all defaults expanded
|- env.json                          kernel, OVS, Mininet, Python, deps, hardware, git
|- README.md                         what this run was
|- validation.txt / .json            every check, pass/fail, with evidence
|- link_attribution.json             expected vs measured, per link
|- raw/                                    IMMUTABLE
|   |- pcap/                  22 header-only captures (snaplen 96)
|   |- counters_100ms/        3,345 samples/interface, raw cumulative
|   |- probes/                ping RTT series + summary
|   |- host_metrics/          CPU/memory
|   |- events.jsonl           run_start, link_identification, warm_up_*, window_*, run_end
|   |- offered_load.csv       intended demand, tagged warmup/measurement
|   |- tc_config.json         kernel qdisc/class read back
|   |- link_identification.json  per-direction peer MAC + sweep duration
|   |- capture_stats.json / measurement_window.json / generator_stats.json
|   |- logs/
|- derived/                                REBUILDABLE - delete and re-derive freely
    |- link_telemetry_10s.csv    372 rows: 12 directed links x 31 bins
    |- flow_attribution.csv      per link x direction x flow, from 5-tuples
    |- derivation.json           provenance: source run, manifest digest, git commit,
                                 interval, window, direction rule, unresolved links
```

`raw/` is written once and never touched again. `derived/` is a pure function of `raw/` plus a stated configuration, so it can always be deleted and rebuilt — and rebuilding produces a byte-identical CSV. That is a tested property, not an aspiration: the 2026-10-05 apparatus audit re-derived all 12 runs that have a derived table and got **26 of 26 CSVs byte-identical**.

---

## 7. Known issues

| # | Issue | Status |
|---|---|---|
| 1 | Stop ordering (PCAP/counter window mismatch) | **CLOSED** — captures now stop before the sampler |
| 2 | Sender pacing under contention (late ticks scale with flow count) | Quantified; rates still exact. Re-measure as the workload grows |
| 3 | Ephemeral source ports | **CLOSED** — fixed ports, verified in the PCAP 5-tuple |
| 4 | No warm-up | **CLOSED** — 30 s, verified from timestamps |
| 5 | `tc` shaping untested | **CLOSED** — HTB + netem verified installed and behaving |
| 6 | `bridge-nf-call-*` = 1 | No observable effect; recorded in `env.json` |
| 7 | Parquet blocked on `pyarrow` | **OPEN** — CSV behind `tabular.write_table()`, one-function swap |
| 8 | Over-capacity HTB enforcement untested | **OPEN** — the c1-failure event reaches 93.8 % on c4, so this narrows to true overload only |
| 9 | Artifact volume: packet captures dominate run size (2,264 MB across 35 runs by 09-30) | **MITIGATED** (2026-09-30) — `.gitignore` now tracks each run's record and excludes captures, counters and logs (`git add -f` for a cited run). The 81 `.pcap` files committed on 2026-09-25 stay in history |
| 10 | WSL has no outbound TCP (host security software) | **OPEN** — install-time only; offline `.deb` procedure documented. Commits are made in WSL, pushes from Windows |
| 11 | **Literature survey has no citations** | **OPEN and overdue** — Stage 0 §16 is a map of areas, explicitly unverified |
| 12 | Direction unresolvable without ARP | **CLOSED** — warm-up sweep guarantees it; 12/12 resolved |
| 13 | Phase deadlines anchored to a nominal `t0 + 0.5 s` | **CLOSED** — see #16; anchored to observed traffic |
| 14 | Row granularity for the modelling dataset is undecided | **OPEN and deliberate** — Run 2 supplies evidence; see below |
| 15 | A realtime clock step silently corrupts a run | **CLOSED** — a host suspend produced a 10,016 s window holding 303 s of traffic and **every check passed**. Both clocks now recorded with `clock_skew_s`, detected two redundant ways |
| 16 | Phase origin was a proxy for traffic start, not traffic itself | **CLOSED** — under 37.5% host CPU the generators started 2.77 s late and warm-up was short by exactly that. Now anchored to observed `tx_packets` |
| 17 | PCAP/counter skew at a link-state change does not cancel | **OPEN, characterised** — ~15 packets concentrated in the transition bin, 0.0067%, well inside the gate. Different regime from steady-state skew |
| 18 | Long-TCP start jitter shortened the flow instead of delaying it | **CLOSED** (2026-10-05) — flows stopped 14.6–21.9 s early, depressing the pilot's last two complete bins to 0.456–0.674× the same diurnal phase one period earlier. Delay now slept; verified in a shakeout |
| 19 | RTT samples carried the parse-time wall clock | **CLOSED** (2026-10-05) — 3,604 pilot rows shared 2 wall timestamps, both after the window closed. Reconstructed from a probe-start anchor; 204/204 now in-window |
| 20 | UDP fidelity measured against a fractional packet count | **CLOSED** (2026-10-05) — produced fidelity 1.000096 and spurious shortfalls. Measured against the quantised target; shakeout now exactly 1.0 on all 12 streams |
| 21 | Workload runs were validated without a PCAP↔counter cross-check | **CLOSED** (2026-10-05) — added at the unchanged 0.5% bar. Pilot worst **0.0080%** across 8 loaded directions |
| 22 | `manifest.sha256` was not the checksum of `manifest.yaml` | **CLOSED** (2026-10-05) — `sha256sum -c` failed in every run directory. Now a real file checksum; configuration digest moved to `manifest_digest.json` |
| 23 | No artifact checksum manifest exists | **OPEN** — `manifest.sha256` and `manifest_digest.json` both cover the resolved manifest only. Nothing detects a modified pcap or telemetry CSV. Stated in `manifest_digest.json` rather than left implied |
| 24 | Missingness is MCAR only | **OPEN, deliberate** — the reference case. Real collectors drop polls when load is highest (MNAR), and nothing yet speaks to that |
| 25 | Forecasting results rest on one run, one topology, three distinct series | **OPEN** — c1 ≡ c2, four reverse directions near zero, c5/c6 idle. No replication across workload seeds |
| 26 | Stage 4 B: `ar_ols` order for c3 selected 90, the top of its grid | **OPEN** — grid widened twice; widening further on 1,019 training rows trades one problem for another |
| 27 | `capture.py` parses tcpdump's exit statistics with plural-only patterns (`(\d+)\s+packets captured`, `… packets received by filter`, `… packets dropped by kernel`) | **OPEN** — tcpdump prints the singular ("1 packet captured") for a count of exactly one, so that field is recorded as missing, as on four near-idle interfaces in `run1_shakeout_20260925T085355Z`. The validators' drop gate treats a recorded 0 drops as 0 % whatever the captured count, and a missing drop count as *unavailable* rather than zero, so a single dropped packet can no longer pass as none. The parser itself is frozen apparatus and is unchanged; the fix is `packets?` in all three patterns, as a reviewed apparatus change |

---

## 8. What comes next

Done:
- ~~Controlled events~~: c1 failure, 50/50.
- ~~Realistic workload~~: Stage 3 A.
- ~~Baselines~~: Stage 3 B.
- ~~MCAR degradation and its effect on prediction~~: Stage 4.

Next:
1. **MAR and MNAR masks.** Make drop probability depend on observed or true load. This is hypothesis H1 (skill degrades faster under MNAR than MCAR at matched rate) and the realistic case.
2. **The masquerade experiment.** Degrade observability on a stationary stretch and measure whether a drift detector fires (H2). Thresholds are calibrated to a common false-alarm rate first.
3. **Drift detection and adaptation**, compared against periodic retraining at matched compute (H3), not against no adaptation.
4. **Longer horizons** (e.g. 60 s), where persistence decays and the 600 s seasonality should start to matter. `seasonal_naive` is kept as the diagnostic for that.
5. **Replication** across workload seeds, to move beyond one run and three series.
6. **Deliberate over-capacity on c4** (issue #8). 93.78% was reached with CBR traffic and no loss, so that is not an answer to what happens above capacity.
7. **The literature survey.** Not code, and overdue.

**Explicitly not yet:** GNNs, transformers, uncertainty estimation, RL, LLM agents. Stage 0 §18 lists why each is premature, and Stage 3's result — nothing beats persistence resolvably — is the practical reason: a richer model has to earn its place against that floor.

### The open design decision (issue #14)

Part B produced a link×time table with topology columns attached, which makes all three options reachable. The choice is deliberately unmade because it constrains every model that follows:

- **link × time** — simple, inspectable, natural for classical forecasting. Topology is not represented, which quietly rules out anything that reasons over it.
- **graph snapshot × time** — represents topology natively, compatible with graph models. Heavier format, and it assumes graph structure matters before that has been shown.
- **canonical telemetry + derived views** — keep the physical link series as the source of truth and project link-time, graph-time or node-time views from it on demand. More machinery, but it defers the commitment.

Stage 0 said not to assume GNNs are necessary. This is where that stops being a position and becomes a schema — so the c1-failure event ran first, to settle it with evidence.

**What Run 2 established.** c4's own pre-event history is 14 bins of `0.312600` with **variance exactly 0**. Nothing in it anticipates a 3× step, because the cause is not in c4's past. A graph snapshot at the same instant does contain it: c1 → 0 and c3 rising in the *same bin*, c3 and c4 adjacent through R3, the routing profile changed.

So the information exists in one view and not the other. That is all it establishes. It does **not** show that a graph model would exploit it, that a GNN is required, or that the effect generalises beyond this topology — those are separate experiments, and the decision is still yours to make.

**What Stages 3–4 did with it.** They used link × time rows, with the topology columns kept, so nothing is foreclosed. The one cross-link probe (`ridge_cross_short`: two lags of the two other loaded links) added nothing in steady state. That is a null result at 3 series and 180 bins, and it is about steady-state forecasting, not an abrupt topology change like Run 2's.

---

## 9. Environment

Windows 11 host → WSL2 Ubuntu 26.04 "resolute" · kernel 6.18.33.2-microsoft-standard-WSL2 · Python 3.14.4 · Mininet 2.3.0 · tcpdump 4.99.6 / libpcap 1.10.6 · 8 CPUs, 23 GB RAM.

Open vSwitch is **not** installed and not needed — Diamond-plus uses namespace routers, and Run 0's switch is LinuxBridge (`--switch lxbr`, `--controller none`).

Packages were installed offline from Windows-downloaded `.deb` files, because WSL has no outbound TCP on this machine. See [`docs/environment/offline_packages.md`](docs/environment/offline_packages.md).

### Editing and version control

The project lives at `/home/bits/ani` inside WSL. Open it as a real Linux project, not over a `\\wsl.localhost` share — over the share VS Code uses Windows Python and a PowerShell terminal, and every `mininet` / `fcntl` / `pwd` import resolves as an error:

```bash
code --install-extension ms-vscode-remote.remote-wsl
```

```bash
code --remote wsl+Ubuntu /home/bits/ani
```

`.vscode/` pins the interpreter to `/usr/bin/python3` and adds `/usr/lib/python3/dist-packages` to the analysis path, because **Mininet is installed system-wide via apt and not in a venv** — creating one without `--system-site-packages` breaks every import. Search excludes the captures and counter CSVs but deliberately keeps `manifest.yaml`, `env.json` and `validation.txt` searchable, since cross-run grep over those is how runs get compared. `tasks.json` holds the run commands; the default build task is the cheap topology check, not a full run.

Version control: commits are made by **Linux git inside WSL**, pushes by **Windows git** over the UNC path, because WSL has no outbound TCP. `.gitattributes` marks `experiments/runs/**` as `-text`: the artifact CSVs are written by Python's `csv` module with CRLF per RFC 4180, and normalising them would make a clone differ byte-for-byte from the run that produced it.

Note what that does **not** rely on. `manifest.sha256` covers the resolved manifest only; **no artifact checksum manifest is written**, so neither digest can detect a modified pcap or telemetry CSV. An earlier version of this section claimed EOL normalisation would "silently invalidate `manifest.sha256`" — it would not have, because nothing was watching the artifacts. That makes `-text` more important, not less. Since 2026-10-05 `manifest.sha256` is the real `sha256sum` of `manifest.yaml` and verifies with standard tools; the configuration-identity digest moved to `manifest_digest.json`, which states its own scope.

```bash
git -C '\\wsl.localhost\Ubuntu\home\bits\ani' push
```
