# Stage 2 Closure — Validated Apparatus and First Controlled Event

**Status:** Stage 2 closed. Apparatus frozen at the state that produced `run2_c1_failure_20260930T095742Z`.
**Date:** 2026-09-30

This document records what Stage 2 established, so that the apparatus can be understood without reading the development history. It is deliberately factual: no novelty is claimed, no result is extrapolated, and no model exists yet.

---

## 1. Objective

Build and validate an instrument capable of producing network telemetry whose ground truth is known exactly, and demonstrate that a deliberate change to the network produces the predicted change in that telemetry, at the predicted time.

The research question this instrument serves — whether a model can distinguish a change in network behaviour from a change in observability — is **not** addressed by Stage 2. Stage 2 establishes only that the measurements can be trusted.

## 2. Apparatus (frozen)

**Topology — Diamond-plus.** 5 namespace routers (R1–R5) with static routing and `ip_forward`, 5 hosts, 6 bidirectional core links yielding **12 directed core-link series**, 5 access links, 22 monitored interfaces.

| Link | Endpoints | Capacity | Delay | Role |
|---|---|---|---|---|
| c1 | R1–R2 | 20 Mbps | 10 ms | primary |
| c2 | R2–R4 | 20 Mbps | 10 ms | primary |
| c3 | R1–R3 | 20 Mbps | 10 ms | secondary |
| **c4** | R3–R4 | **10 Mbps** | 10 ms | **deliberate bottleneck** |
| c5 | R1–R5 | 20 Mbps | 25 ms | tertiary |
| c6 | R5–R4 | 20 Mbps | 25 ms | tertiary |

Two design choices are load-bearing and are **not** to be changed for convenience:

- **c4 is half capacity.** When c1 fails and traffic reroutes through R3, it lands on a 10 Mbps link — so a link failure congests a link that did not fail. That non-local, spatially structured change is the phenomenon the topology exists to produce.
- **h5 hangs off R3, which is also a transit router.** Without it, every link's load has exactly one explanation and the cross-link correlation structure is degenerate.

**Routing.** Three static profiles — `primary_r2` (R1→R2→R4), `alt_r3` (R1→R3→R4, crosses the bottleneck), `alt_r5` (R1→R5→R4, ~50 ms one-way). Exactly one is installed at a time; installing two would create ECMP, and a hash-selected path is not a controlled path. All three verified end-to-end (14/14 checks each).

No routing protocol. Convergence timing from an IGP would be an uncontrolled variable, and inferring from telemetry when a route changed is the thing this project evaluates.

## 3. Ground truth and telemetry

| Source | What it is | Role |
|---|---|---|
| PCAP, snaplen 96 | header-only capture on all 22 interfaces | **ground truth**; never a model input |
| `/proc/<pid>/net/dev`, 100 ms | raw cumulative kernel counters | **independent** cross-check |
| ping, 1 Hz | RTT on two paths | latency, independent of byte accounting |
| host CPU/memory, 1 Hz | validity sampling | turns a confound into a filterable column |
| `events.jsonl` | phase markers and interventions | shared clock |
| `ground_truth_events.json` | intervention labels | **labels, not observations** |

Five invariants:

1. **`orig_len`, never captured length.** At snaplen 96 they differ by an order of magnitude; the on-wire length is what makes header-only capture viable as ground truth.
2. **Counters recorded raw.** Differencing and wrap handling happen offline, so a missed poll corrupts two intervals exactly as it does with real SNMP.
3. **Actual read timestamps, never nominal `k × 0.1 s`.** Dividing by a nominal interval injects load-correlated bias.
4. **Capacity is configuration metadata**, carried in the derived output, never inferred from throughput — otherwise utilization is circular and a capacity change becomes indistinguishable from a traffic change.
5. **Direction is derived, not assumed.** `tcpdump` on an interface sees both directions, so each directed series is taken from its **egress** interface only, matched by source MAC, with the MAC↔node binding learned from ARP in the capture itself.

**Directional link identification.** A warm-up sweep flushes each core-link neighbour entry and pings all 12 directed links concurrently, guaranteeing an ARP exchange inside the capture. Before this, only 6 of 12 directed links were derivable; ARP was incidental on links that happened to carry traffic. Cost 0.29–0.33 s of a 30 s warm-up. The sweep runs **before** traffic starts, because flushing neighbours under running flows stalls forwarding.

**Derivation pipeline (Part B).**

```
PCAP → per-packet records → 10 s bins → rate → utilization
         (orig_len)      (egress only)     ×8/Δ    ÷ capacity (from config)
                               │
    kernel counters ───────────┴──→ independent cross-check, not the source
```

Deterministic: the same raw artifact and code produce a byte-identical CSV. Output lands in `<run>/derived/`; `raw/` is never written. Validated 41/41 — 15 unit checks against synthetic captures with chosen lengths and timestamps, 26 known-answer checks. Given the original validator's own measurement window, the independently written derivation reproduced its byte totals **exactly** (234,401,026 vs 234,401,026).

**Run phase structure.** Captures and samplers start → link identification → traffic starts → warm-up (flowing, not measured) → measurement window opens → measured interval → traffic stops → quiet period → window closes. Stop order is traffic → probes → **captures** → counters → host metrics, so the counter series can only ever be a superset of the captured interval.

**Clock integrity.** Both `CLOCK_REALTIME` and `CLOCK_MONOTONIC` are recorded for the window, with `clock_skew_s`. Divergence is detected two redundant ways: the recorded field, and an independent scan of the counter series for realtime/monotonic disagreement.

**Observed-traffic anchor.** Phase deadlines are anchored to the instant packets are observed leaving a sender, read from the kernel's `tx_packets` — not to a nominal offset and not to the return of the process-spawn call.

**Determinism.** Per-run `seed` in the manifest; deterministic source ports (5101/5102/5103) giving stable flow identity in the 5-tuple. The observability/masking seed namespace is reserved and **unused** — no degradation experiment has been run.

## 4. Controlled event

`c1` fails mid-run; A and B reroute from the R2 path to the R3 path.

The event is **two** logged interventions, not one:

| Event | Offset from window open | Mechanism |
|---|---|---|
| `link_failure` | +153.7 s | both c1 interfaces administratively down in their namespaces |
| `routing_change` | +155.7 s | `primary_r2` → `alt_r3` via `ip route replace` on R1 and R4 |

The 2 s gap is a **configured** `convergence_delay_s`. Taking c1 down withdraws the connected `/30`, so R1's static route stops resolving and A/B blackhole at the ingress router until the new profile is installed. That outage is real and is ground truth; collapsing the two events into one would erase it.

## 5. Expected behaviour (predicted before the run)

```
before   c1 = 31.26 %   c2 = 31.26 %   c3 = 0        c4 = 31.26 %
after    c1 = 0         c2 = 0         c3 = 31.26 %  c4 = 93.78 %
```

- A and B reroute from the R2 path to the R3 path; C remains on c4 throughout.
- c4 rises because of rerouted A+B, not because anything about C changed.
- ≈2 s of A/B loss during the configured convergence gap.
- Nominal path delay unchanged: both paths cross two shaped 10 ms core links.

## 6. Final result

`run2_c1_failure_20260930T095742Z` — **PASS 50/50**.

| | Realtime | Monotonic | Skew |
|---|---|---|---|
| Window | 303.000189 s | 303.000193 s | **−4 µs** |

| Event | Scheduled | Firing error |
|---|---|---|
| `link_failure` | +153.7 s | **+0.167 ms** |
| `routing_change` | +155.7 s | **+0.145 ms** |

Convergence delay measured **1.999978 s**. Generator startup delay 25.4 ms.

| Link | Pre | Post | Predicted | sd |
|---|---:|---:|---:|---:|
| c1 | 0.312600 | 0.000000 | 0 | 0 |
| c2 | 0.312600 | 0.000000 | 0 | 0 |
| c3 | 0.000000 | 0.312600 | 0.3126 | 0 |
| c4 | 0.312600 | **0.937800** | 0.9378 | 0 |

Flow movement: A and B move from c1/c2 to c3/c4; **C remains on c4** (53,887 packets pre, 50,366 post), so the c4 increase is rerouted traffic rather than a rate change.

RTT h1→h3: min 44.100 → 44.100 ms (unchanged), mean 44.140 → 44.246 ms, p95 44.200 → 44.700 ms. Loss: h1→h3 2/302, h5→h3 0/302. Workload loss A 1,005 · B 503 · C 0 — exactly the configured outage, with **no congestion loss**.

> The small RTT increase at 93.78 % utilization is specific to a nearly periodic CBR workload, which approximates D/D/1 and keeps queue occupancy near zero even at high load. It does **not** establish how bursty traffic behaves at that utilization, and 93.78 % must not be described as inherently safe or harmless.

Reconciliation: 28–29 of 30 complete bins byte-exact per link; residual concentrated in the transition bin; worst whole-run 0.0139 % against a 0.5 % gate.

Detail: [`stage2/run2-results.md`](stage2/run2-results.md).

## 7. Validation

| Subsystem | Result |
|---|---|
| Topology build, routing, cleanup | PASS 14/14 × 3 profiles |
| Run 0 plumbing / Run 0-TC shaping | PASS 30/30 / 41/41 |
| Run 1 per-link attribution | PASS 35/35, ≤0.007 % error |
| Derivation pipeline (Part B) | PASS 41/41 |
| Directional link identification | 12/12 |
| **Run 2 controlled event** | **PASS 50/50** |

Validators read artifacts from disk, never in-memory state, and never trust a process exit code — Mininet has been observed exiting 0 after throwing.

## 8. Failed apparatus attempts (preserved, unmodified)

These are **apparatus-development failures, not research results.** They are retained because each one is the evidence for a fix.

**`run2_c1_failure_20260930T064515Z` — realtime clock step.** The host suspended mid-run. `CLOCK_MONOTONIC` froze; `CLOCK_REALTIME` advanced +9,505 s then +207 s. Since packet timestamps are realtime, the window recorded 10,016 s containing 303 s of traffic, and ~970 phantom empty bins diluted the post-event mean from 0.9378 to 0.0121. The underlying data was intact — c3 and c4 maxima were exactly 0.312600 and 0.937800.

Critically, **every check in the suite passed this artifact.** "Measurement window recorded" asserts only `close > open`; "counter timestamps monotonic" tests a field that is monotonic by construction and therefore structurally cannot detect a realtime step. Two checks that resembled clock checks and were not.

**`run2_c1_failure_20260930T093915Z` — 2.77 s generator startup delay.** Warm-up exclusion was short by an identical 2.77 s on all three flows. Host CPU peaked at 37.5 %; under contention the generators took 2.77 s to emit a first packet while the phase origin was stamped when `start_sender()` *returned*. Fixed by anchoring to kernel-observed `tx_packets`.

**`run2_c1_failure_20260930T095139Z` — interrupted.** Stopped manually mid-run. Teardown was clean: zero namespaces, veths, tcpdumps or stray processes. Incomplete artifact, no validation result.

## 9. Methodological lessons

**A. Software timestamps are not physical event timestamps.** The phase origin went through three generations:

```
t0 + 0.5 s              a nominal guess
start_sender() returned a proxy for the event
tx_packets moves        the event itself
```

Each looked correct until something stressed it — the first was exposed by adding a warm-up sweep, the second by a busy machine. After the final fix, warm-up exclusion measured 2500/2500 and 1875/1875 exactly, better than every earlier run, which had been absorbing tens of milliseconds of the same error unnoticed.

**B. Redundant clock validation matters.** A recorded window can be structurally valid — monotonically ordered, positive duration, internally consistent — while wall-clock time has jumped. Realtime and monotonic are now compared directly, and the counter series is independently scanned for divergence. The second path is what caught the failure, because that artifact predated the recorded field.

The response was to make the run **detectably invalid**, not to repair it. libpcap timestamps cannot be un-stepped; a run whose realtime clock moved is not a measurement.

**C. Transition bins are a distinct reconciliation regime.** Steady-state PCAP/counter disagreement is non-atomic observer skew: two observation points sample a continuous packet stream at slightly different instants, the difference oscillates by 0–2 packets, and it returns to zero over a run. At a **link-state change** the two observation points stop seeing the same sequence of packets at all, and the residual does not cancel — measured at ~15 packets concentrated in the transition bin, with consistent signs (links losing traffic under-capture, links gaining traffic over-capture). Both are bounded and inside the gate, but reporting them as the same phenomenon would be wrong.

**D. Known-answer experiments are required before research claims.** Run 2 demonstrates that the apparatus produces the predicted network-state transition. It does **not** demonstrate that a GNN is necessary, that graph models outperform flat models, that the behaviour generalises to real networks, or that the observed RTT behaviour represents real-world high-utilization networks.

## 10. Row-granularity observation

c4's local history before the event is 14 complete bins at `0.312600`, variance **exactly 0**. Nothing in that series predicts the 3× jump, because the cause is not in c4's past.

The contemporaneous network-wide state does contain relevant information: c1 dropped to zero and c3 rose in the **same bin**, and c3 and c4 are structurally connected through R3.

**Therefore:** the experiment establishes an *information-availability difference* between local temporal observation and network-wide spatial observation.

**It does not establish** that a GNN is required, that a graph representation is optimal, that a graph model will improve prediction, or that this behaviour generalises. Model selection is deferred to Stage 3 evaluation.

## 11. What is now frozen

- Diamond-plus topology, addressing, capacities and delays.
- Three static routing profiles and the one-at-a-time rule.
- Traffic: three deterministic CBR UDP flows, 1042 wire bytes, 500/250/375 pps, fixed source ports.
- Measurement: header-only PCAP ground truth, 100 ms raw counters, 10 s derivation bins, explicit windows, warm-up exclusion, stop ordering.
- Clock integrity checks and the observed-traffic anchor.
- Directional link identification.
- The c1-failure event definition and its two-event structure.
- Validation thresholds: 2 % link rate, 0.5 % PCAP-vs-counter, 0.1 % capture drop, 90 % CPU. **None has been loosened at any point.**

Change these only for a concrete reproducibility or correctness defect, not because an alternative implementation exists.

## 12. Boundary of the next stage

Not started, and deliberately so: realistic multi-layer workload, compressed diurnal cycle, deliberate over-capacity on c4, observability degradation (MCAR/MAR/MNAR), forecasting baselines, drift detection, adaptation, graph models.

The binding constraint for Stage 3 is the **workload**. Run 1's series is constant — a constant predictor scores perfectly on it — and Run 2 adds exactly one discontinuity. Neither is a forecasting dataset. Until the workload has temporal structure, `seasonal-naive` has no period to exploit and most of the baseline ladder is untestable.

Also open: over-capacity behaviour is untested. Run 2 reached 93.78 % **without loss or meaningful queueing**, which is not an answer to what happens above capacity.

The literature survey remains open and is the oldest outstanding item.
