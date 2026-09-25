# Stage 0 — Project Foundation Document

**Status:** Stage 0 complete. No implementation. No final architecture chosen.
**Date:** 2026-09-21

Supporting detail lives in `docs/stage0/`:
- [`01-networking-foundations.md`](docs/stage0/01-networking-foundations.md) — networking concepts, traffic walkthrough, telemetry comparison
- [`02-problem-definitions.md`](docs/stage0/02-problem-definitions.md) — state, behavior, observability, drift, prediction targets
- [`03-methods-design-space.md`](docs/stage0/03-methods-design-space.md) — baselines, temporal graphs, detection, adaptation, uncertainty
- [`04-research-framing.md`](docs/stage0/04-research-framing.md) — research questions, metrics, landscape, boundaries

---

## 1. Project name

**Adaptive Network Intelligence Under Changing and Incomplete Observability**

Working subtitle for papers/reports: *Disentangling observability degradation from behavioural drift in short-horizon network forecasting.*

## 2. Problem statement

Network forecasting systems assume telemetry is continuous, complete, and reliable. Real telemetry is sampled, delayed, noisy, partially missing, and structurally incomplete — and the degree of incompleteness itself varies over time. Independently, the network's own behaviour changes: new applications, shifting workloads, link failures, routing changes.

A model observing only telemetry cannot, without further information, tell these two apart. **A change in what the system can see is indistinguishable, at the input, from a change in what the system is looking at.** An adaptive system that ignores this will retrain in response to its own degraded plumbing, discarding a valid model and refitting on biased data.

## 3. Motivation

- Forecasts drive real decisions (capacity, scaling, traffic engineering); silently wrong forecasts are worse than absent ones.
- Incomplete telemetry is not an edge case — it is the normal operating condition, caused by overhead limits, sampling, scale, encryption, privacy law, and administrative boundaries.
- Forecasting under clean data and drift detection under stationary processes are both mature. **Their interaction is under-examined**, and it is where the practical failures occur.
- A controlled emulated testbed can manipulate observability and behaviour as *independent experimental factors* over a single immutable ground-truth capture — something trace-based studies cannot do.

## 4. Central research question

> **Under controlled degradation of telemetry and controlled changes in network behaviour, can a forecasting system reliably distinguish a change in the network's behaviour from a change in its own observability — and does acting on that distinction yield measurably better short-horizon link-utilization forecasts than observability-agnostic adaptation at equal computational budget?**

## 5. Secondary research questions

1. **Degradation profile.** How does forecast skill of each model family degrade with missingness rate, and does it differ by mechanism (MCAR / MAR / MNAR) at matched rate? Where are the crossover points at which simpler models overtake more expressive ones?
2. **Masquerade effect.** Under a stationary generator, how does each detector family's false-alarm rate change as observability degrades? Does giving the detector the missingness mask stabilise it?
3. **Value of the trigger.** At matched retraining compute, does drift-triggered adaptation beat fixed-period retraining? Does the answer depend on drift shape?
4. **When structure pays.** Under what conditions does a graph representation beat a flat multivariate model given identical feature access — and does it become *worse* when topology information is wrong?
5. **Uncertainty as signal.** Do uncertainty estimates stay calibrated under missingness and drift, and can miscalibration itself act as an earlier or cheaper drift signal?

## 6. Hypotheses

| # | Hypothesis | Primary measurement |
|---|---|---|
| **H1** | At matched missingness rate, skill degrades significantly faster under MNAR than MCAR for all families, and the gap widens with rate | Skill vs seasonal-naive over rate × mechanism grid, ≥5 seeds, with CIs |
| **H2** | Under a stationary generator, input-distribution detectors' false-alarm rate rises monotonically with missingness; residual-based and mask-conditioned detectors do not rise as steeply | False alarms per stationary hour at thresholds calibrated to common ARL₀ |
| **H3** | Drift-triggered adaptation beats both a static model **and** fixed-period retraining at matched total retraining compute | Cumulative excess error until recovery; stability cost on stationary stretches |
| **H4** | Graph models give no significant gain over flat models with neighbour features when topology is fixed and correct; they degrade less under topology change; they degrade **more** under incorrect topology | Paired comparison, matched tuning budget, skill drop across events |
| **H5** | Nominal-90% interval coverage falls below nominal as missingness rises for missingness-blind models; interval width rises at drift onset before residual detectors fire | PICP and mean width vs rate; lead/lag vs alarm time |

All five are written to be falsifiable. H3 and H4 are the ones I expect may fail, which makes them the most informative.

## 7. Key networking concepts (condensed)

Full treatment in `docs/stage0/01-networking-foundations.md`.

- **Data plane vs control plane** — fast per-packet forwarding vs slow path computation. Traffic changes continuously; topology and routing change discretely. Different problems; do not bundle.
- **Packet / flow / link / topology** — the four observation granularities. Aggregation upward is **irreversible**: link counters can be derived from packets, never the reverse.
- **Flow** = 5-tuple (src IP, dst IP, src port, dst port, protocol) within a timeout.
- **Throughput vs capacity vs utilization** — achieved rate, maximum rate, and their ratio. Utilization is bounded in [0,1] and comparable across heterogeneous links.
- **Latency = propagation + transmission + queuing + processing.** Only queuing varies with load; measuring it usually requires injecting probes.
- **Packet loss** is dominated by buffer overflow at congested egress interfaces. Sparse and spiky — a bad regression target.
- **Congestion** is a *derived judgement against a threshold you chose*, not a counter that exists.
- **Routing** is the mechanism translating topology change into traffic change: a link failure redistributes load as a sharp, spatially structured step.
- **The TCP closed loop** — measured throughput is the *outcome* of demand meeting capacity under feedback, not demand itself. It saturates at capacity. **Every prediction claim must acknowledge this.**
- **Observability** (strict sense) — the degree to which internal state can be *inferred* from outputs. We treat it as a swept experimental variable, not a fixed condition.

## 8. Definition of network state

> **Network state (operational).** For a fixed entity set *E* and sampling interval Δ, state at step *t* is the vector **x**_t ∈ ℝ^(|E|×d) of *d* measured quantities over *E*, plus the structural context (topology, routing) in effect during that interval.

State is relative to a measurement configuration and a time granularity, and is an **observation**, not the true (unobservable) system state. Use "observed state" in writing.

> **Minimal state, v0 (what we actually build against).**
> *L* = monitored directed links; Δ = 10 s.
> **x**_t = ( bytes_t[ℓ] / (capacity(ℓ) × Δ) )_{ℓ∈L} ∈ [0,1]^{|L|}.
> Structure G_t = (V, E_t) is **known side information**, not a prediction target in v0.

Everything else (latency, loss, flow detail, application mix) enters later as *optional input features*, only if measured to help.

## 9. Definition of network behavior

> **Behavior** is the generating process: P( **x**_{t+1} | **x**_{t−k:t}, G_t, context_t ).
> **State is what a model consumes and emits. Behavior is what a model learns.**

Facets: traffic volume distribution, communication relationships, temporal/seasonal structure, spatial correlation, workload patterns, utilization regime, queueing response, structural change rate.

**An unusual state value is an outlier. A changed relationship between variables is drift.** Conflating the two produces a detector that fires on every spike.

## 10. Definition of incomplete observability

Seven distinct kinds, each breaking models differently: **missing** (gap), **sampled** (1-in-N, adds variance), **delayed** (silently makes training non-causal), **noisy** (zero-mean error), **corrupted** (structured error — counter wrap, reboot; far worse than noise), **unavailable** (never instrumented — a permanent structural blind spot), **partial topology** (the assumed graph is wrong).

Cross-cut by three **mechanisms**:
- **MCAR** — independent of everything. Benign.
- **MAR** — depends on observed variables. Recoverable by conditioning.
- **MNAR** — depends on the unobserved value itself (the collector drops polls precisely when load is highest). **Realistic, hard, and not fixable by imputation in general.** This is the axis we expect to matter most.

Note the SNMP detail that makes realistic simulation different from naive: counters are **cumulative**, so **one missed poll corrupts two intervals**.

## 11. Definition of behavioural change / drift

- **Seasonality is predictable non-stationarity and is NOT drift.** A detector that fires on the evening peak is broken.
- **Covariate shift** (P(X) changes, P(Y|X) fixed) — the model is still correct, just under-exposed.
- **Concept drift** (P(Y|X) changes) — the model is now wrong. Only this requires a new model.
- **Shapes:** abrupt, gradual, incremental, **recurring**. Recurring regimes (nightly backup, weekday/weekend) argue for keeping a *pool* of models rather than always overwriting.

## 12. Candidate prediction targets

Analysed in full in `docs/stage0/02-problem-definitions.md` §8.

**Selected for v0:** per-link utilization, one step ahead, all monitored links jointly, Δ = 10 s, k ≈ 30-bin input window. Evaluated against PCAP-derived truth, never against degraded observations.

Chosen because: exact and judgement-free ground truth; derivable from the cheapest universal telemetry; genuinely multivariate and spatially structured so **every model family applies on identical inputs**; non-degenerate. Known weakness to state openly: it is a **closed-loop, capacity-truncated** observable — mitigate by keeping the testbed mostly sub-saturation and reporting error stratified by utilization band.

**Deferred:** latency, loss, congestion classification, application QoE, traffic-matrix/communication-structure prediction, multi-step horizons.

## 13. Candidate evaluation metrics

- **Quality:** MAE (primary), RMSE (secondary), **MASE** and **skill vs seasonal-naive** as the headline scale-free numbers. **MAPE is excluded** — utilization approaches zero and MAPE degenerates.
- **Robustness:** skill as a *curve* over missingness rate × mechanism × type; **breakdown point** (rate at which skill goes negative); crossover points between families.
- **Adaptation:** recovery time; **cumulative excess error until recovery** (headline); stability cost on stationary stretches; compute accounting.
- **Detection:** detection delay **at matched false-alarm rate**; false alarms per stationary hour (ARL₀-calibrated); missed detections; delay-vs-false-alarm curves; and downstream forecast error of the policy each detector drives.
- **Efficiency:** train / update / inference time, memory, model size — a *feasibility constraint* at Δ = 10 s, not decoration.
- **Reliability:** PICP with mean interval width (never one without the other); CRPS; calibration as a function of missingness and across drift events.
- **Protocol:** chronological splits only; ≥5 seeds with reported variance; paired significance tests; stratified error reporting; negative results published.

## 14. Research landscape

Detailed in `docs/stage0/04-research-framing.md` §16. **That section contains no citations and must be verified by a real survey — it is a map of areas, not evidence.**

- **Established:** traffic autocorrelation/seasonality/self-similarity; classical forecasting (ARIMA, Holt-Winters, VAR, Kalman) including native missing-data handling; concept-drift taxonomy and detectors (CUSUM, Page-Hinkley, DDM, ADWIN); deep sequence models; spatio-temporal graph forecasting (largely developed on *road* traffic — a different problem despite the shared word); conformal prediction; emulation tooling.
- **Active:** deep/graph network traffic prediction; network digital twins; deep time-series imputation; continual learning under drift; uncertainty under shift; **learning-based telemetry and measurement budgeting** (the closest neighbour to our "is my observation sufficient?" question — survey it carefully).
- **Recurring limitations:** complete-data assumptions; MCAR-only missingness simulation; weak baselines; fixed public traces that cannot be intervened on; drift detection evaluated in isolation from the downstream task; adaptation compared against *no* adaptation rather than periodic retraining; poor reproducibility.
- **Our likely contribution is empirical and methodological, not architectural:** a reproducible controlled benchmark where observability and behaviour are independent factors, a factorial degradation characterisation with breakdown/crossover points, direct measurement of the masquerade effect, and matched-budget comparisons with negative results reported. **No novelty is claimed at this stage.**

## 15. Known limitations

1. **Emulated, not real.** Mininet/ns-3 traffic is synthetic. Findings about *relative* model behaviour under controlled treatments transfer better than absolute error numbers. Say so.
2. **Small scale.** A 10–30 node testbed cannot settle questions about graph models at datacenter scale. H4's result is conditional on scale, and must be stated that way.
3. **Closed-loop target.** Utilization is capacity-truncated and self-correcting; interventions change the measured quantity.
4. **Synthetic drift ≠ real drift.** Injected changes are cleaner and better-labelled than reality. This is the price of having ground truth at all.
5. **Ground-truth capture is itself lossy.** Capture hosts drop packets under load. Must be measured and reported, not assumed away.
6. **Identifiability limit.** Distinguishing observability failure from behaviour change may be *fundamentally ambiguous* without side information. Our testbed provides side information (logs, redundant endpoint counters). Do not oversell a general solution.
7. **Compute.** Full factorial × model families × seeds is combinatorially large. The design must be pruned deliberately, with the pruning documented.

## 16. Open research questions

- Is observability failure vs. system change identifiable in general, and what minimal side information makes it identifiable?
- Guarantees for online learning under simultaneous non-stationarity and non-random missingness.
- Valid uncertainty quantification under shift — conformal's exchangeability assumption breaks exactly when it is needed.
- Joint active sensing and learning: deciding *what* to measure under a budget while learning from what you measured. **Attractive; explicitly out of scope.**
- Does structural (graph) inductive bias help *specifically* when observations are structurally missing — i.e. can neighbours substitute for an uninstrumented link?

## 17. Proposed Stage 1 objective

**Build the measurement apparatus and establish the floor. No machine learning beyond trivial baselines.**

1. Stand up a small emulated topology (10–20 nodes) with reproducible, scripted, seeded traffic generation.
2. Capture **full PCAP as immutable ground truth**, plus device/interface counters and a syslog-equivalent event stream.
3. Build an **offline derivation pipeline**: PCAP → SNMP-style cumulative counters → per-bin utilization tensor; PCAP → IPFIX-style flow records. Validate the derived counters against PCAP totals.
4. Build a **seeded, deterministic degradation-mask generator** supporting missing / sampled / delayed / noisy / corrupted, under MCAR, MAR, and MNAR mechanisms, applied *after* capture so every regime is reproducible from the same source data.
5. Build a **scripted perturbation harness** for link failure, routing weight change, new application, traffic surge, and a recurring bulk-transfer regime — each emitting a timestamped ground-truth drift label.
6. Implement and evaluate **B0 (persistence) and B0s (seasonal naive) only**, at 0% missingness, and establish the MAE/RMSE/MASE reporting harness and chronological split protocol.
7. **Characterise the data before modelling it:** autocorrelation and seasonality per link, the cross-link correlation matrix (this determines whether SRQ4 is even worth asking), utilization distribution and saturation frequency.
8. Complete a **real literature survey** with citations for the areas in §14, and revise the novelty framing based on what it finds.

**Stage 1 exit criteria:** a fixed dataset regenerable byte-identically from a seed; a validated degradation-mask generator; a working evaluation harness; numbers for B0 and B0s; a measured cross-link correlation matrix; a written survey.

## 18. What we explicitly should NOT build yet

- ❌ Any neural network. Not a GRU, not a transformer, not a GNN.
- ❌ Any graph representation — **not until the correlation matrix from Stage 1 step 7 shows there is spatial structure to exploit.**
- ❌ Any drift detector. You cannot evaluate detection delay before you have labelled drift events and a stable error baseline.
- ❌ Any adaptation mechanism. It has nothing to adapt yet.
- ❌ Any uncertainty estimator.
- ❌ Any imputation method beyond forward-fill (needed only as a placeholder to make windows complete).
- ❌ A digital twin, an RL controller, an LLM agent, or anything that acts on the network.
- ❌ Latency/loss prediction targets.
- ❌ A dashboard, a UI, or a "system". This is an experiment, not a product.

---

## What I need to learn before Stage 1

Prioritised. **Tier 1 is blocking** — you cannot sensibly build Stage 1 without it. Tier 2 you will need mid-Stage-1. Tier 3 can wait for Stage 2.

### Tier 1 — Blocking (learn these first)

**Networking**
1. **Interface counters end to end.** What `ifHCInOctets` is, why counters are cumulative, why a missed poll corrupts two intervals, what counter wrap does. Practise: read `/proc/net/dev` or `ip -s link` repeatedly and compute a rate by hand.
2. **The 5-tuple, and packet vs flow vs counter granularity.** Run `tcpdump` on your own laptop for 30 seconds and look at what a packet actually is. Then aggregate it into flows yourself in a script. This single exercise teaches more than a chapter.
3. **Queuing as the origin of latency and loss.** Why `arrival rate > service rate` → queue grows → delay rises → buffer overflows → drops. Everything performance-related follows from this.
4. **TCP congestion control, conceptually.** Enough to internalise that throughput is a *closed-loop outcome*, not demand. You do not need the details of CUBIC or BBR yet.
5. **Mininet (or Containernet).** How to define a topology, start hosts, generate traffic (`iperf3`), bring a link down, capture with `tcpdump`. Build one 4-node topology and break a link. Hands-on, not reading.

**ML / statistics**
6. **Time-series validation discipline.** Chronological splits, walk-forward / rolling-origin evaluation, and exactly why shuffling or any lookahead silently invents accuracy. **This is the most common way projects like this die.**
7. **Naive and seasonal-naive baselines, and MASE/skill scores.** Implement them by hand. Understand why MAPE fails near zero.
8. **Stationarity, autocorrelation (ACF/PACF), and seasonality.** Enough to read an ACF plot and say "this is predictable at lag 1 but not lag 30."

### Tier 2 — Needed during Stage 1

**Networking**
9. Routing basics: longest-prefix match, OSPF link-state and shortest-path-by-weight, ECMP hashing. Enough to understand *why* a failure redistributes load the way it does.
10. NetFlow/IPFIX record structure, active vs inactive timeouts, and why records arrive late.
11. sFlow sampling and the variance of an N-scaled estimate.
12. The difference between physical, L2, and L3 topology — and which one your graph would be.

**ML / statistics**
13. **Missing-data mechanisms: MCAR / MAR / MNAR.** Non-negotiable — your central hypothesis is about the difference. Learn why MNAR is not fixable by imputation.
14. Classical forecasting: exponential smoothing, ARIMA/SARIMA, and **the Kalman filter** — specifically how it handles a missing observation by skipping the update and growing its covariance. This is the most instructive model in the whole project.
15. Experimental design: factorial designs, controls, confounding, why you need the no-drift-with-missingness cells.
16. Basic statistical comparison of forecasts: paired tests, bootstrap CIs, Diebold–Mariano.

### Tier 3 — Before Stage 2+

17. Concept drift taxonomy and detector mechanics (CUSUM, Page-Hinkley, ADWIN); ARL₀ and threshold calibration.
18. Two-sample testing for distributions: KS, MMD, and why they fire under masking.
19. Gradient-boosted trees and their native NaN handling.
20. Sequence models (GRU/TCN) for multivariate forecasting.
21. Graph neural networks: message passing, permutation equivariance, inductive vs transductive — and the conditions under which they actually pay.
22. Uncertainty: quantile regression and pinball loss; conformal prediction and its exchangeability assumption; PICP, interval width, CRPS.
23. Continual learning: catastrophic forgetting, stability–plasticity, replay.

### A study-order suggestion

Do items 1–5 as **hands-on exercises in one sitting each**, not as reading. Then 6–8 on a public time series before your own data exists. Then start Stage 1. Learn 9–16 as the corresponding Stage 1 component gets built — you will retain far more that way, and you will discover which parts of the plan above were wrong.

**Expect to revise this document.** A Stage 0 that survives contact with Stage 1 unchanged was probably not specific enough to be wrong.
