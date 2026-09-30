# Stage 1 — Part D: Traffic Generation and Controlled Events

Covers Parts 7–8.

---

## 7. Traffic generation

### The framing that matters

The goal is not to generate packets. The goal is to create **network behavior whose generating process you know**, so that when you later ask "did the behavior change?", you have an answer that does not come from the telemetry.

That requirement has a sharp consequence most people miss:

> **With open-loop (UDP) traffic, you control the offered load and therefore know the true demand process.**
> **With closed-loop (TCP bulk) traffic, the network determines the rate — you do NOT know the demand, only the outcome.**

A TCP bulk transfer says "send as fast as you can." Its rate is set by capacity, RTT, loss, and competing flows. If you run only TCP bulk traffic, then when link utilization changes you cannot say whether demand changed or the network changed — **which is exactly the ambiguity the project is trying to study, accidentally baked into your own data generator.** You would have no ground truth about behavior at all.

But if you run *only* CBR UDP, utilization is nearly deterministic, there is no congestion feedback, no queueing dynamics, no interesting relationship between load and loss — and your dataset becomes so predictable that persistence wins everywhere and nothing downstream is learnable.

**Therefore: both, deliberately labelled.** A controlled open-loop component that sets a *known* demand, plus a closed-loop component that produces realistic congestion response. Record the intended open-loop rate in the ground-truth log so you always have the demand signal, separate from the measured throughput.

### Tool evaluation

**`iperf3`**
*What it is:* the standard throughput measurement tool. Client/server, TCP or UDP, `-b` to set a UDP rate, `-t` for duration, `-P` for parallel streams, `--json` for machine-readable output.
*Good for:* calibration and validation. "Send exactly 8 Mbps UDP from h1 to h3 for 60 seconds" is one command, and you can verify the derived counters and utilization match to a fraction of a percent. Also good for measuring achievable capacity on each path before you trust your `tc` configuration.
*Bad for:* the experiments themselves. It is a bulk/constant generator with no notion of flow arrival processes, think times, or size distributions. Each invocation is one long flow, which is nothing like real traffic. Running many short `iperf3` invocations to fake flow arrivals means paying process-startup cost per flow, which becomes the dominant timing effect at high flow rates.
*Verdict:* **essential for Step 1 validation, not the experimental generator.**

**`ping`**
*What it is:* ICMP echo, one packet out, one back, timed.
*Good for:* **active latency and loss measurement** — a telemetry source, not a load source. Running a low-rate `ping` along each path gives you an RTT series that becomes an optional input feature and, more importantly, an independent sanity check that your `netem` delays are what you configured.
*Bad for:* generating load (negligible volume), and note that routers may deprioritize ICMP, so probe RTT is not necessarily what data traffic experiences.
*Verdict:* **run it continuously as a secondary measurement stream, at a rate low enough to not perturb anything (e.g. 1 Hz).** Do not use it as traffic.

**Purpose-built generators (D-ITG, MGEN, Ostinato, TRex)**
*What they give:* explicit control over inter-departure-time and packet-size *distributions* (constant, uniform, exponential, Pareto), which is what you need for realistic burstiness. D-ITG in particular is designed for exactly this and logs sender-side ground truth.
*Costs:* another dependency, another output format to parse, another source of behaviour you did not write and must characterise before trusting.
*Verdict:* **D-ITG or MGEN is a reasonable choice if you want realism without writing it yourself.** Evaluate one; do not adopt two.

**A custom seeded generator**
*What it is:* a small Python program per host that opens sockets and sends according to a schedule drawn from a seeded RNG.
*Why it may be the right answer here:* **controllability outranks realism in this project.** A custom generator gives you:
- the exact intended demand process, written to the ground-truth log;
- a single seed controlling every random draw;
- arbitrary regime changes at exact times (which is what Part 8 needs);
- no dependency whose internals you have to reverse-engineer.

*Costs:* Python's timing precision is limited — you cannot reliably pace at sub-millisecond intervals, and GIL/scheduler jitter adds noise. Mitigate by generating in bursts (send a batch, sleep) rather than per-packet pacing, and by keeping rates modest. At 20 Mbps links this is entirely workable.

*Verdict:* **recommended as the primary experimental generator**, with `iperf3` retained for calibration. The deciding argument: you need the *intended demand* recorded as ground truth, and a generator you wrote is the only one guaranteed to give you that in the form you need.

### Traffic patterns, and why diversity is a requirement rather than a nicety

**Constant bit rate (CBR).** Fixed packet size, fixed interval. Offered load exactly known.
*Use for:* pipeline validation, and as a known-volume background that makes other effects visible against a stable floor.
*Do not use alone:* utilization becomes a step function and the forecasting problem is trivial.

**Poisson / exponential inter-arrivals.** The textbook random arrival process.
*Use for:* a baseline stochastic component.
*Caveat worth knowing:* Poisson arrivals are **known to be a poor model of real network traffic** — aggregate network traffic is bursty across many timescales (self-similar / long-range dependent), which Poisson is not. Poisson traffic smooths out as you aggregate; real traffic does not. So a Poisson-only dataset is *easier to forecast than reality*, in a way that would flatter every model you test.

**Bursty ON/OFF with heavy-tailed durations.** Sources alternate between sending and idle, with ON and OFF durations drawn from a heavy-tailed (Pareto) distribution. Aggregating many such sources produces self-similar traffic — this is the classical result about why real traffic is bursty, and it is easy to implement.
*Use for:* the realistic backbone of the workload. This is what gives the dataset non-trivial forecasting difficulty at the 10 s scale.

**Periodic / request-response.** Client sends a request, waits for a response, thinks for a while, repeats.
*Use for:* modelling application workloads; creates a natural coupling between load and latency (if the network slows, request rate drops), which is a mild closed-loop effect even over UDP.

**Multiple concurrent flows.** Many simultaneous 5-tuples rather than one big one.
*Essential*, because `flow_count` is one of your dataset columns and one of the few features that distinguishes "same bytes, different composition." A regime change that alters flow count while holding bytes constant is a beautiful concept-drift test: the target's marginal distribution is unchanged, but the relationship between features and target is not.

**TCP.** Real congestion control; rate determined by the network.
*Essential* for realistic congestion, queueing, and the load↔loss relationship. **But log that you cannot treat its rate as known demand.**

**UDP.** Open loop; rate is what you set.
*Essential* for known demand and for creating congestion you control rather than negotiate.

### The "difficulty dial"

The stochasticity of the traffic model determines whether your dataset is learnable:

- **Too smooth** (pure CBR, or heavy aggregation of many independent sources) → persistence MAE ≈ 0 → nothing downstream can demonstrate value. Every model ties. Your entire Stage 2–4 is a null result caused by your own generator.
- **Too noisy** (few sources, extremely heavy tails, no periodic structure) → persistence MAE ≈ signal σ → nothing is predictable and again every model ties.
- **Right** → clear autocorrelation and clear periodic structure, with genuine residual uncertainty.

**Measure this in Stage 1.** Compute the lag-1 autocorrelation, the seasonal autocorrelation at the injected period, and the persistence and seasonal-naive MAE. Tune the generator's burstiness until the dataset sits in the useful middle, and **record the tuning as a documented design decision** — not as something you fiddled with until results looked good.

### Suggested composition for V1

A layered workload, each layer independently controllable and labelled:

| Layer | Type | Purpose |
|---|---|---|
| **Background** | Low-rate CBR UDP, all host pairs | A stable floor; makes every link non-zero so utilization is never degenerate |
| **Diurnal** | Bursty ON/OFF UDP, intensity modulated by a compressed sinusoidal "day" (period ~20 min) | Provides the periodic structure seasonal baselines need |
| **Stochastic** | Poisson-arrival short TCP transfers with heavy-tailed sizes | Realistic burstiness and flow-count variation |
| **Elastic** | A small number of long-lived TCP bulk flows | Fills available capacity; produces real congestion response and the load↔loss relationship |
| **Probe** | 1 Hz ping along each path | Independent latency/loss measurement; `netem` sanity check |

Every layer's parameters live in `traffic.yaml`, every layer draws from its own sub-seed, and every layer's *intended* rate is written to the ground-truth log each interval.

---

## 8. Controlled network events

Each event below is specified as a five-part contract: **how to create it**, **what changes**, **what must stay constant**, **what telemetry should show**, **what to log**. If you cannot fill in all five, the event is not an experiment.

Every event writes a JSONL line at execution time:
```
{"t_wall_utc": ..., "t_run_s": ..., "event_id": ..., "type": ..., "params": {...},
 "affected_links": [...], "expected_effect": "...", "topology_version": N, "routing_version": M}
```
`expected_effect` is a free-text prediction written **before** the run. It costs nothing and turns every event into a falsifiable check on your own pipeline.

---

### Event A — Traffic change (low → high)

**How:** raise the intensity parameter of the diurnal/stochastic layers by a scale factor at time T.
**Changes:** offered demand.
**Constant:** topology, routing, capacities, flow structure, the set of talking host pairs.
**Telemetry should show:** a step (or ramp, if you choose) in utilization on every link carrying that traffic, proportional to each link's share of the affected paths. Loss and RTT rise only if the increase pushes a link toward saturation.
**Log:** `{type: "traffic_intensity", from: 0.25, to: 0.60, ramp_s: 0, affected_paths: [...]}`.

*Research note:* this is primarily **covariate shift** — the input distribution moves, but the mapping from recent history to next value is largely unchanged. It is the *easy* drift case, and a good control: a detector that cannot find this one is broken, and an adaptive model that retrains aggressively here is wasting compute on a change it did not need to react to.

---

### Event B — Workload change (TCP-heavy → UDP-heavy)

**How:** shift the mix between the TCP and UDP layers at time T, **holding total offered bytes approximately constant.**
**Changes:** the *mechanism* of the traffic — closed-loop becomes open-loop; burstiness, packet size distribution, and response to congestion all change.
**Constant:** total volume (deliberately), topology, routing, capacities.
**Telemetry should show:** utilization looks *similar* (that was the point), but loss, RTT, burstiness within the bin, packet count per byte, and flow count all change. Critically, **the relationship between utilization and loss changes** — UDP does not back off, so the same utilization now produces more loss.
**Log:** `{type: "workload_mix", tcp_frac: 0.7→0.2, total_offered_bps: held}`.

*Research note:* **this is the best pure concept-drift event in the testbed.** P(X) barely moves; P(Y|X) moves a lot. An input-distribution detector should largely miss it; a residual-based detector should catch it. That contrast is directly testable and maps onto Stage 0's SRQ2. Prioritise building this one.

---

### Event C — Link capacity change (20 Mbps → 10 Mbps)

**How:** reconfigure the `tc` HTB rate on the interface at time T (Mininet exposes this as a link/interface reconfiguration; underneath it is a `tc qdisc change`).
**Changes:** the link's capacity — the *denominator* of utilization.
**Constant:** offered traffic, topology (the link is still up), routing, all other links.
**Telemetry should show:** **this is the important one.** Raw `bytes` on the link barely changes at first. But `utilization = bytes / (capacity × Δ)` **doubles instantly** because capacity halved. Then, as the now-smaller link congests, TCP backs off and bytes actually fall, while UDP keeps sending and loss rises.
**Log:** `{type: "capacity_change", link: "c1", from_bps: 20e6, to_bps: 10e6}`.

> *Research note — read this twice.* If the telemetry pipeline does not know capacity changed, a model consuming only `utilization` sees a 100% traffic surge that **never happened**. That is an observability failure producing a phantom behaviour change: the project's central question, reproduced in a single scripted event.
>
> This gives you a free, sharp experiment: run the identical capture through two derivations — one where the capacity column updates at T, one where it does not — and measure what the drift detector and the forecaster do in each. Same network, same traffic, same packets; **only the observability differs.** That is a textbook controlled comparison and it costs one extra offline derivation.

---

### Event D — Link failure

**How:** two distinct mechanisms, modelling two distinct real failures. **Do not conflate them.**
1. **Carrier loss:** bring the interface down (`ip link set dev <if> down`). The link is *gone*; the routing layer can see it is gone.
2. **Black hole:** set 100% loss via `netem`. The link is administratively *up* — counters still show transmit attempts, the routing layer sees no failure — but nothing arrives. This is the harder, nastier, and more realistic silent-failure case.

**Changes:** available paths (mechanism 1) or effective connectivity (mechanism 2).
**Constant:** offered traffic, capacities of other links, the set of hosts.
**Telemetry should show:**
- Mechanism 1: the failed link's counters go to zero; after `Δ_conv`, traffic appears on the backup path. In our Diamond-plus topology, **the backup path's second leg `c4` is only 10 Mbps, so the rerouted traffic congests a link that did not fail.** Loss and RTT spike on `c4`; utilization on `c3` and `c4` steps up; `c1` and `c2` step down.
- Mechanism 2: the link's *transmit* counter keeps incrementing (packets are being sent into the void) while the far end's *receive* counter goes to zero. Loss is total but invisible from one end. **Only two-ended monitoring reveals it** — which is a direct demonstration of why redundant observation points matter, and worth an experiment of its own.

**Log:** `{type: "link_failure", link: "c1", mechanism: "carrier"|"blackhole", t_down: T, t_reroute: T+Δ_conv, convergence_delay_s: Δ_conv}`.

*Research note:* the **non-local, spatially structured, sum-conserving** step this produces is the single best test case for whether structure-aware models beat per-link models. A univariate model on `c4` has no way to anticipate or explain a jump caused by a failure on `c1`.

> **Implemented and validated, 2026-09-30.** Mechanism 1 (carrier loss) is now built and exercised: `probes.identify_links` / `topology_diamond.fail_link()` / `apply_profile()`, scheduled by `events.EventScheduler`, configured in `configs/run2_c1_failure.yaml`, validated by `code/run0/validate_run2.py`.
>
> The five-part contract above held. Measured: c1 and c2 → 0, c3 → 0.312600, **c4 → 0.937800** (predicted 0.9378), standard deviation 0 across 13 post-event bins. The `Δ_conv` in the log line is a *configured* parameter, measured at 1.999978 s, and A/B lose exactly that many packets at their own rates while the prefixes have no route.
>
> One prediction above was **not** borne out, and the discrepancy matters. This section says "Loss and RTT spike on `c4`". Measured: **zero congestion loss** and a mean RTT increase of **0.106 ms**. The reason is that the calibration workload is three constant-rate flows, which approximate a D/D/1 queue where occupancy stays near zero even at 93.78 % utilization. Queue growth at high utilization is driven by **burstiness**, not by utilization alone. The prediction was written assuming a bursty workload and is expected to hold once one exists — it is recorded here as a prediction still outstanding, not as a confirmed result.
>
> Mechanism 2 (black hole) remains **unimplemented**. Full results: [`../stage2/run2-results.md`](../stage2/run2-results.md).

---

### Event E — Routing change, with no topology change

**How:** rewrite the static route for a destination prefix at time T so it points at a different next hop. Nothing fails; every link stays up at full capacity.
**Changes:** which links carry which traffic.
**Constant:** topology, capacities, total offered traffic, the set of flows — **everything except the path.**
**Telemetry should show:** a step *down* on the links of the old path and a step *up* on the links of the new path, with the network-wide byte total approximately conserved. Per-link, it is a large abrupt change; in aggregate, nothing happened.
**Log:** `{type: "routing_change", prefix: "10.0.4.0/24", from_next_hop: "R2", to_next_hop: "R3", routing_version: N→N+1}`.

*Research note:* Stage 0 flagged this as the "nasty realistic case," and it is. An aggregate-traffic model sees nothing. A per-link model sees an inexplicable jump. **Only a model with access to routing state, or one that has learned the spatial structure, has any chance of handling it.** It is also the cleanest possible demonstration that "network state" must include routing context, justifying the Stage 0 decision to keep `topology_version` and `routing_version` as dataset columns.

---

### Event F — Recurring regime (the scheduled backup)

**How:** a large bulk transfer between a fixed host pair, starting at a fixed offset within each compressed "day," for a fixed duration.
**Changes:** load on a specific path, periodically and predictably.
**Constant:** everything else.
**Telemetry should show:** a repeating, sharply-bounded elevation on the affected links; low variance while active; decorrelation from the diurnal layer (the backup does not follow the sinusoid).
**Log:** `{type: "recurring_regime", name: "nightly_backup", period_s: 1200, offset_s: 900, duration_s: 120}`.

*Research note:* Stage 0 argued that recurring drift is the case where a **model pool** should beat retraining-from-scratch, because a good system recognises a regime it has seen before rather than relearning it. You cannot test that claim without recurring regimes in the data. This event exists specifically to make Stage 0's H3 testable, and it is cheap — include it from the first run.

---

### A note on event composition

Events must be runnable **in isolation** and **in combination**, and the isolated runs come first. A run with one event at a known time is interpretable. A run with five overlapping events is a demo. The factorial design in `05-experimental-method.md` depends on having the single-event runs as reference points.

Also include, in every experiment set, a **null run**: same duration, same traffic, **no events at all**. It is the control that tells you what your detectors do when nothing happens — the false-alarm baseline. Stage 0's H2 is entirely about false alarms under a stationary generator, so the null run is not optional padding; it is the condition the primary hypothesis is measured against.
