# Stage 0 — Part B: Defining the Problem

Covers Parts 4–8. This file contains the definitions the rest of the project is bound by, and the places where I think your current framing needs correcting.

---

## 4. What is "network state"? (and why your phrasing needs fixing)

### The challenge to your definition

You used the phrase **"future network state"**. I want to push back on it, because as written it is not a definition — it is a placeholder that will silently change meaning every time you use it, which is fatal for a research project.

In control theory, **state** has a precise meaning: the minimal set of variables such that, given the state at time *t* and all future inputs, you can determine all future behaviour. The true state of a network in that sense includes:

- the instantaneous queue occupancy of every egress interface,
- the congestion window and RTT estimate of every open TCP connection,
- every forwarding table, ARP cache, and MAC table,
- every packet currently in flight,
- the internal state of every application's send buffer.

This is **not observable, not measurable, and not what you want.** No telemetry system in existence exposes it. If you say "predict future network state" while meaning this, you have set an impossible goal.

So we need a weaker and honest definition. The right one:

> **Network state (operational definition).** For a fixed set of monitored entities *E* and a fixed sampling interval Δ, the network state at time step *t* is the vector **x**_t ∈ ℝ^(|E|×d) of *d* measured quantities over those entities, together with the structural context (topology and routing) in effect during that interval.

Note the three things this definition makes explicit, which "network state" alone hides:
1. **It is relative to a chosen set of entities.** State is not a property of the network; it is a property of the network *plus your measurement configuration*.
2. **It is relative to a chosen time granularity.** "Link load" at Δ = 1 ms and Δ = 5 min are different random variables with different statistics.
3. **It is an observation, not the state.** We should really call it the **observed state** or **summary state**, and reserve "state" for the unobservable thing. I recommend you adopt this vocabulary and use it consistently.

### Candidate components of state

| Component | What it contains | Timescale of change | Directly measurable? |
|---|---|---|---|
| **Traffic state** | Bytes/packets per link, per flow, per prefix pair, in the last Δ | Seconds | Yes, cheaply (counters) |
| **Performance state** | Latency, jitter, loss, queue depth, discards | Milliseconds–seconds | Partly. Queue depth rarely; loss and discards yes; latency only via probes |
| **Utilization / resource state** | Link utilization, device CPU/memory, buffer occupancy | Seconds | Yes for links; partly for devices |
| **Topology state** | Which nodes/links exist and are up | Hours–months, plus rare fast failure events | Yes, from control plane/LLDP — but often stale |
| **Routing state** | Forwarding tables, active paths, ECMP hashing | Seconds (on convergence) to days | Partly. Tables yes; actual per-flow path assignment usually no |
| **Application / workload state** | Which applications are running, their mix, their demand profile | Minutes–weeks | **Mostly not**, because of encryption. Proxied weakly by ports/IPs |

### Two things that must not be conflated

Notice these components split cleanly into two groups with utterly different dynamics:

- **Continuous, fast, noisy, numeric:** traffic, performance, utilization.
- **Discrete, slow, event-driven, structural:** topology, routing, and (partly) workload identity.

**Predicting a continuous signal and predicting a discrete structural change are different problems requiring different models, different loss functions, and different metrics.** Bundling them into "network state prediction" is the most common way this kind of project loses focus. We will not bundle them.

### Proposed minimal initial definition

> **Minimal network state, v0.**
> Let *L* = the set of monitored directed links (interfaces) in the testbed. Fix Δ = 10 s.
> **x**_t = ( u_t[ℓ] )_{ℓ∈L}, where u_t[ℓ] = bytes transmitted on link ℓ during bin *t*, divided by (capacity(ℓ) × Δ).
> The structural context G_t = (V, E_t) records which links are up during bin *t*, and is treated as **known side information**, not as something we predict in v0.

That is it. One scalar per monitored link per 10-second bin, plus a known topology. Everything else — latency, loss, flow-level detail, application mix — enters later as *optional input features*, only if measured to help.

**Why this minimality is correct, not lazy:**
- It has unambiguous ground truth. There is no labelling judgement anywhere.
- It is derivable from the cheapest, most universal telemetry in existence.
- It is bounded in [0, 1], which makes cross-link comparison and aggregate metrics meaningful.
- It is a genuine multivariate spatio-temporal signal, so every model family from a moving average to a spatio-temporal GNN can be applied to it *on equal terms*. That equal-terms property is what makes our baseline comparison fair, and fairness is the point of the whole study.

---

## 5. What is "network behavior"?

If **state** is a snapshot, **behavior** is the *generating process* that produces the sequence of snapshots.

Formally: state is a realisation **x**_t; behavior is the (unknown) conditional distribution
P( **x**_{t+1} | **x**_t, **x**_{t−1}, …, G_t, context_t ).

**Behavior is what a model learns. State is what a model consumes and emits.** This is the distinction that makes the whole project coherent, and it is worth memorising in exactly that form.

### Candidate facets of behavior

- **Traffic patterns** — the marginal distribution of volume per link; burstiness, heavy tails, self-similarity.
- **Communication relationships** — which host pairs / prefix pairs exchange traffic at all; the support and structure of the traffic matrix.
- **Temporal patterns** — diurnal and weekly seasonality, autocorrelation structure, the timescale over which the past predicts the future.
- **Spatial/correlation patterns** — which links rise and fall together. This is the one a graph model would exploit, if it exploits anything.
- **Application workload patterns** — request size distributions, think times, the TCP/UDP mix, ABR behaviour.
- **Utilization patterns** — how close to saturation the network typically runs; whether the ceiling is being hit.
- **Latency/loss response patterns** — how much delay a given utilization produces, which is essentially the queueing characteristic of the devices.
- **Structural patterns** — how often the topology changes and what it changes to.

### Concrete example of the distinction

A campus network, per-link utilization, 10 s bins.

- **State at 14:00:05 on Tuesday:** link *L3* is at 0.62, link *L7* at 0.11, link *L2* at 0.44. That is a vector of numbers. Nothing about it is right or wrong; it just is.
- **Behavior across that whole Tuesday:** *L3* follows a diurnal curve peaking at 0.65 around 14:00, is strongly correlated with *L2* (ρ ≈ 0.8, both carry the same uplink traffic), is weakly autocorrelated beyond 60 s, and has bursts with a heavy right tail.

Now at 03:00 on Wednesday a nightly backup job starts.
- **State at 03:00:10 Wednesday:** *L3* = 0.88. A single number — unusual, but it could be an outlier.
- **Behavior from 03:00 to 05:00 Wednesday:** *L3* sits near 0.9 with *low* variance, decorrelates from *L2* (the backup does not touch *L2*), and becomes almost perfectly predictable by persistence. **The generating process changed**, not just its output.

That difference is exactly what we are trying to detect. And note the trap the example illustrates: **an unusual state value is not the same as a changed behavior.** A single high reading is an outlier or an anomaly. A changed relationship between variables is drift. Conflating them produces a drift detector that fires on every spike — which is the default failure mode of naive approaches and something our experiments must explicitly measure.

---

## 6. Incomplete observability, decomposed

You listed several failure kinds. They are genuinely different and must be simulated separately, because they break models in different ways.

| Kind | Precise meaning | Realistic cause | What it does to a model |
|---|---|---|---|
| **Missing** | The measurement was not recorded at all. A gap. | Collector crash, SNMP poll timeout, device CPU overload, agent OOM | Breaks fixed-length input windows; forces imputation; if the imputation is naive it injects bias |
| **Sampled** | Only a 1-in-N subset of the underlying events was observed | sFlow, sampled NetFlow, deliberate overhead reduction | Adds *variance* (not bias in the mean) that scales with N and inversely with flow size; small flows may vanish entirely |
| **Delayed** | The measurement exists but arrives after the moment you needed it | IPFIX active timeout, export buffering, collector backlog, WAN latency to the collector | Silently makes a model non-causal in training and starved at inference; a very common and very subtle source of fake accuracy |
| **Noisy** | Recorded value differs from truth by a (usually zero-mean) error | Timestamp jitter, polling-interval drift, rounding, probe interference | Attenuates learned relationships; inflates apparent irreducible error |
| **Corrupted** | Recorded value is wrong in a *structured*, non-zero-mean way | 32-bit counter wrap, device reboot resetting counters, misconfigured capacity, unit mismatch | Far more damaging than noise — a single wrap produces a huge negative or huge positive rate that can dominate a loss function |
| **Unavailable** | The measurement point was never instrumented | No management access to a device, third-party/ISP segment, cost, device too old | Creates a *permanent structural blind spot* — no imputation can fix it; this is where inference from neighbours (i.e. a graph) might genuinely earn its place |
| **Partial topology** | You do not know the full graph or the current paths | Stale inventory, control-plane view ≠ forwarding, ECMP hashing invisible, third-party transit | Undermines any model that assumes the graph is correct — which is *every* graph model |

### Why these occur — the operator's perspective

None of this is carelessness. Every item has a legitimate cause:

- **Monitoring overhead.** Polling costs device CPU. Telemetry consumes bandwidth on the same network it measures. Operators reduce granularity deliberately.
- **Scale.** A network with 100k interfaces polled every 10 s is 10k samples/sec sustained, forever. Storage and pipeline cost is real.
- **Sampling as a design choice.** 1-in-1000 sFlow is not a bug; it is the only way to instrument a 400 Gbps link with commodity hardware.
- **Sensor and collector failure.** Agents crash. Exporters get rate-limited. Collectors fall behind and drop.
- **Privacy and regulation.** Flow records reveal who talks to whom. In many settings retaining them is restricted or prohibited.
- **Encryption.** TLS/QUIC put a hard ceiling on application-level observability that no amount of collection effort removes.
- **Administrative boundaries.** You cannot instrument your ISP's core. Large parts of any real path are simply not yours.
- **Limited monitoring infrastructure.** Older devices export less. Budget constrains what gets instrumented.

### The three missingness *mechanisms* (this is the part people skip)

Borrowing the standard statistical taxonomy, because it determines whether a model can recover:

- **MCAR (missing completely at random).** The probability a sample is missing is independent of everything. Example: random UDP loss of SNMP responses. **Benign** — mean-imputation is unbiased, and most methods cope.
- **MAR (missing at random).** Missingness depends on *observed* variables but not on the missing value itself. Example: a device is polled less often during a maintenance window that you have logged. **Recoverable** if you condition on the right observed variables.
- **MNAR (missing not at random).** Missingness depends on the *unobserved value itself*. Example: **the collector falls behind and drops polls precisely when the network is busiest**, so the samples you lose are systematically the high ones. Or: a device's CPU is saturated by the very traffic burst you wanted to measure, so it fails to answer the poll. **This is the realistic and the hard case, and it is not fixable by imputation in general** — your data is biased and the bias is invisible from inside the data.

> **I want to flag MNAR as the most under-examined axis in this problem space and therefore the most promising place for your contribution.** Most work on missing network data implicitly assumes MCAR because that is what is easy to simulate. In real networks, missingness correlates with load. If your experiments show that methods which look robust under MCAR degrade sharply under MNAR at the same missingness rate, that is a real, useful, defensible finding — and it is cheap for you to test, because your testbed lets you make the drop probability an explicit function of true utilization.

### Why incomplete observability is hard for ML specifically

1. **Most architectures require a complete, fixed-shape tensor.** You must impute *something*, so the model never sees "missing" — it sees a value you invented. The model then learns partly from your imputation, not from the network.
2. **Imputation quality and prediction quality get entangled.** If your forecast is bad, was it the forecaster or the imputer? Without a designed experiment you cannot tell. (This is an argument for evaluating imputation separately, against the PCAP ground truth we retained.)
3. **Missingness changes the input distribution.** A model trained on complete data and deployed on 40%-missing data is facing covariate shift *caused by the measurement system*, not the network.
4. **And therefore — the circularity that defines this project.** A drift detector observes telemetry. If telemetry degrades, the detector's input distribution changes even when the network's behaviour is perfectly stationary. **Observability change masquerades as behavior change.** An adaptive system that retrains on this signal will retrain in response to its own broken plumbing, discarding a perfectly good model and possibly re-fitting to biased data. This failure mode is the sharpest thing in your problem statement and I think it should become the centre of the research question.
5. **Evaluation itself becomes ill-posed.** If the target is missing, you cannot score the prediction. Scoring only on observed targets is biased under MNAR — you would be evaluating only on the easy samples. Our PCAP-ground-truth design exists precisely to escape this.

---

## 7. Changing network behavior: non-stationarity and drift

### The vocabulary, stated precisely

- **Stationary process:** the joint distribution of the series does not depend on absolute time. Practically (weak stationarity): constant mean, constant variance, autocovariance depending only on lag.
- **Non-stationary:** any violation. Note that **seasonality is non-stationarity**, but it is *predictable* non-stationarity — a diurnal cycle is not drift, it is structure. Do not let a model or a detector treat every evening peak as a distribution shift. This is a very common and very embarrassing mistake.
- **Distribution shift** (general umbrella): P_train ≠ P_test. Decompose it:
  - **Covariate shift:** P(X) changes, P(Y|X) stays the same. *Your model is still correct; it is just being asked about a region it saw less often.*
  - **Label / prior shift:** P(Y) changes, P(X|Y) fixed.
  - **Concept drift:** **P(Y|X) changes.** The input-to-output relationship itself is different. *Your model is now wrong.*

That last distinction is operationally decisive: **covariate shift may need more data or better coverage; concept drift needs a new model.** Detectors that only watch P(X) cannot tell them apart, and will happily fire on harmless covariate shift.

- Drift **shapes** over time, which we should inject deliberately as separate treatments:
  - **Abrupt / step** — link failure, deployment cutover.
  - **Gradual** — user population growth over weeks.
  - **Incremental** — a slow migration shifting traffic from A to B.
  - **Recurring / cyclic** — the nightly backup, the weekday/weekend split. *Crucially: a good adaptive system should* recognise *a recurring regime, not relearn it every time.* This argues for keeping a pool of past models rather than always overwriting.

### Causes, mapped to the mechanism and to our testbed

| Cause | Mechanism in the network | Drift type | Testbed injection |
|---|---|---|---|
| **New application** | Unseen port/IP pair; new size and timing profile | Concept drift + unseen feature values | Start a new traffic generator on a new port |
| **New workload / traffic surge** | Same relationships, higher volume; may hit the capacity ceiling | Covariate shift, becoming concept drift once saturated | Scale generator intensity |
| **Changing user population** | Gradual change in flow count and mix | Gradual drift | Ramp the number of client processes |
| **Link failure** | Routing reconverges; load **redistributes** across other links | Abrupt concept drift, spatially structured | `ip link set down` / Mininet link down |
| **Routing change** | Same topology, different paths (e.g. an OSPF weight change) | Abrupt concept drift **with no visible topology change** — a nasty and realistic case | Change link weights |
| **Topology change** | Links/nodes added or removed | Abrupt; changes the graph itself | Add/remove nodes in the emulator |
| **Software deployment** | New service version changes request patterns | Abrupt or gradual | Swap generator config |
| **Workload migration** | Traffic moves from one server to another | Incremental drift in the traffic matrix | Retarget generators |
| **Scheduled backup** | Large bulk transfer at a fixed hour | **Recurring** drift | Cron-like bulk transfer |
| **Unusual traffic** | Scan, flash crowd, misconfiguration loop | Outlier or abrupt drift depending on duration | Inject burst / scan pattern |

> **Experimental-design warning, and it is important.** If you change traffic behavior *and* degrade telemetry at the same time, you cannot attribute any observed error increase to either. You need a **factorial design**: {missingness rate} × {missingness mechanism} × {drift type}, including the cells with drift-and-no-missingness and missingness-and-no-drift. The no-drift-with-missingness cells are the ones that measure **false-alarm rate under observability degradation**, which is the quantity your central hypothesis is about. Do not skip them; they are the most informative cells in the whole design.

---

## 8. Defining the prediction problem

You are right not to pick a target arbitrarily. Here is the analysis.

| Target | What exactly is predicted | Input data required | Sensible horizon | Difficulty | Usefulness | Measurability |
|---|---|---|---|---|---|---|
| **Link utilization / byte-rate** | Fraction of capacity used on link ℓ in bin t+h | Interface counters only | 10 s – 5 min | **Moderate.** Strong autocorrelation and seasonality make naive baselines strong; beating them is the real challenge | High — capacity planning, load balancing, scaling decisions | **Excellent.** Exact, unambiguous, free |
| **Aggregate traffic volume** | Total bytes across the network or a cut | Counters | Minutes | Easier (aggregation smooths noise) | Moderate; too coarse to act on | Excellent |
| **Throughput of a specific flow/app** | Bytes/s of one connection | Flow records or app metrics | Seconds | Hard; individual flows are extremely bursty and short-lived | Moderate | Good but heavy to collect |
| **Latency (per-path RTT)** | Delay distribution or a quantile at t+h | Active probes + clock discipline | Seconds–minutes | **Hard.** Heavy-tailed, multimodal, probe-path mismatch, measurement perturbs the system | Very high — this is what users feel | Mediocre. Needs added infrastructure and is itself noisy |
| **Packet loss rate** | Fraction of packets dropped | Interface discard counters | Minutes | **Hard for bad reasons.** ~0 almost always, then spikes. Severe class imbalance; regression metrics degenerate | High when it happens | Good (discard counters), but the signal is sparse |
| **Congestion (binary/level)** | Will link ℓ exceed threshold θ at t+h? | Counters | Minutes | Easier than regression, but | High and directly actionable | **Only as good as your choice of θ.** It is a *derived label*, not a measurement |
| **Application performance / QoE** | Rebuffer events, page load time | App instrumentation | Seconds | Hard; depends on client-side factors outside the network | Highest business value | Poor without app cooperation; impossible for third-party traffic |
| **Future communication structure** | Which node pairs will exchange traffic at t+h; the traffic matrix | Flow records | Minutes | **Hard.** Sparse, high-dimensional (O(n²)), highly skewed | High for planning | Moderate; needs flow telemetry and is sampling-sensitive |

### Recommended first target

> **Predict per-link utilization one step ahead, for all monitored links jointly.**
> Formally: given the observed history **x̃**_{t−k:t} (the *degraded* observation) and known structure G_t, predict **x**_{t+1} ∈ [0,1]^{|L|}, with Δ = 10 s bins and k ≈ 30 (a 5-minute window).
> Evaluate against the **PCAP-derived true** **x**_{t+1}, never against the degraded observation.

**Why this target, specifically:**

1. **Ground truth is exact and free of labelling judgement.** Critical when the whole study is about corrupting inputs — the one thing you cannot afford is a fuzzy target.
2. **The cheapest, most universal telemetry suffices.** Results transfer to real networks; no exotic instrumentation required.
3. **It is genuinely multivariate and spatially structured.** Every model family — persistence, seasonal naive, ARIMA, gradient boosting, GRU, spatio-temporal GNN — applies to it *on identical inputs*. That is what makes the baseline ladder a fair test rather than a rigged one.
4. **It is not degenerate.** Unlike loss (mostly zero) or congestion (a threshold you invented), utilization is a continuous signal with real variance at all times.
5. **The one-step horizon is the honest starting point.** If a model cannot beat seasonal-naive at h=1, multi-step results are noise. Extend to h ∈ {1, 3, 6, 30} only *after* h=1 is settled.
6. **It has a known, documentable weakness**, which you should state in the paper rather than hide: **utilization is a closed-loop, capacity-truncated observable** (see Part A §2). Near saturation it compresses, and error metrics there are misleading. Mitigate by keeping the testbed mostly below saturation, and by reporting error stratified by utilization band.

### What to explicitly defer

- Latency and loss: keep as **input features** if cheap, add as prediction targets only in a later stage.
- Traffic-matrix / communication-structure prediction: a genuinely interesting second target, and the one where a graph model has the strongest a-priori case — but it is a different problem with different metrics. **Stage 3 at the earliest.**
- Multi-step and probabilistic forecasting: after the point forecast baseline ladder is complete.
