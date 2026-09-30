# Stage 1 — Part C: Ground Truth, Telemetry, and Time

Covers Parts 4–6. This is the most important file in Stage 1. Everything downstream inherits whatever mistakes are made here.

---

## 4. Ground truth

### What "ground truth" means here — and what it does not

> **Ground truth is the record of what actually happened on the wire, obtained independently of the telemetry mechanism under study.**

The word "independently" is doing all the work. If you define ground truth as "what the monitoring system reported," then when you later degrade the monitoring system you have no fixed reference to measure the degradation against — you would be comparing a corrupted measurement to itself. Every robustness number you produce would be meaningless.

This is not hypothetical. Consider the naive approach: apply 40% missingness, impute, forecast, and score against *the observed targets*. At 40% missingness you only score the bins you happened to observe — and under MNAR (where missingness correlates with high load) those are the *low-load, easy* bins. **Your error will improve as missingness gets worse.** You will have produced a robustness result with the sign flipped. The only defence is a reference that the missingness never touched.

So ground truth must satisfy three properties:
1. **Complete** — it records everything, at full resolution.
2. **Independent** — produced by a different mechanism than the telemetry being degraded.
3. **Immutable** — captured once, written once, never modified. Every downstream artifact is a *function* of it.

### What PCAP contains

A PCAP file is a sequence of records, each containing:
- a **timestamp** (microsecond or nanosecond resolution) of when the kernel saw the packet,
- the **captured length** (how many bytes were saved) and the **original length** (how many bytes the packet actually was),
- the **bytes themselves**, up to the snapshot length.

With a snaplen of 64–100 bytes you keep the Ethernet header, the full IP header, and the full TCP/UDP header — which is every field needed for flows, sizes, and protocol classification — and discard the payload. **Note that `original length` is preserved even when the packet is truncated**, so you lose no byte-counting accuracy by truncating. This is the single most important practical fact about PCAP for this project.

### Why PCAP can serve as ground truth

- **Complete:** every packet on the interface produces a record. Nothing is aggregated, sampled, or summarised.
- **Exact timestamps:** you can place every packet in any time bin you like, with no boundary ambiguity. This matters more than it sounds (see §6).
- **Re-derivable:** any coarser view — flows, counters, utilization at any Δ — is a deterministic function of the packet list. You can reconstruct a counter stream from PCAP, but never the reverse.
- **Independent of the telemetry we degrade:** our modelled SNMP counters and IPFIX records are *generated offline from PCAP*. Degrading them does not touch the PCAP.

### Why PCAP is not perfect ground truth, and what to do about it

**`tcpdump` drops packets.** When the capture process cannot keep up, the kernel's capture ring buffer fills and packets are discarded *before* being written. `tcpdump` prints the count on exit (`N packets dropped by kernel`). If it dropped 3%, your "ground truth" is 3% wrong and every robustness number is silently biased.

Three obligations follow, and they are non-negotiable:

1. **Record the drop count per interface, every run.** Treat it as a first-class output, in `capture_stats.json`.
2. **Cross-validate PCAP against kernel interface counters.** The kernel's `tx_bytes` counter is incremented by the forwarding path itself and is *not* affected by whether `tcpdump` kept up. So:
   `Σ(original lengths in PCAP over [t0,t1])` should equal `tx_bytes(t1) − tx_bytes(t0)` to within a fraction of a percent. **If they disagree, `tcpdump` dropped packets and the run is compromised.** This check costs nothing and catches the failure mode that would otherwise poison everything.
   (Small systematic offsets are expected: the kernel counter includes the Ethernet FCS and may account for headers slightly differently than libpcap's `original length`. Calibrate the expected offset once on a clean run and then look for *deviations* from it.)
3. **Give `tcpdump` room:** increase the buffer (`-B`), disable name resolution (`-n`), write raw (`-w`) rather than formatting, and keep the load low (the 20 Mbps decision in `02-topology-design.md` §3 exists partly for this).

**Two-tier ground truth is therefore the design:**

| Tier | Source | Role |
|---|---|---|
| **Primary** | Header-only PCAP on every monitored link | Exact, timestamp-precise byte and packet accounting; the basis for all derived telemetry |
| **Validator** | Kernel interface counters sampled at 100 ms | Independent volume check that PCAP did not drop; also the realistic model for what an SNMP poller sees |

Note the pleasing property: the validator is *also* the thing we model as telemetry. The same counter stream serves as an honesty check on the ground truth and as the realistic input we later degrade.

### What is lost going packets → flows → counters

This progression is the concrete meaning of "incomplete observability," and you should be able to recite it.

**Packets → flows.** Grouping packets by 5-tuple and summarising them destroys:
- **Intra-flow timing.** A flow reported as "4 MB over 10 s" might have been a smooth 3.2 Mbps stream or a single 50 ms burst. The record cannot distinguish them. *Irrecoverable.*
- **Packet size distribution.** You keep total bytes and total packets, so you get the mean size. The distribution is gone — and TCP's mix of 1500 B data and 54 B ACKs is informative.
- **Ordering, retransmissions, and per-packet flags** (unless the exporter keeps the flag union, which is coarse).
- **Sub-flow-timeout structure.** A long-lived connection is chopped into chunks at the active timeout, so "one flow" in the data is an artifact of the exporter's configuration.

**Flows → counters.** Summing flows per interface per interval destroys:
- **Attribution entirely.** Who sent it, to whom, on what port, with what protocol — all gone. You know 8.4 MB crossed the link; you know nothing about its composition.
- **Flow count and flow size distribution.** One elephant and a thousand mice look identical to a byte counter.
- **Directionality within a conversation** (you keep per-interface direction, but not request/response structure).

**The directionality is absolute.** Counters are a function of flows are a function of packets. You can always go down the ladder; you can never climb back up. This is why ground truth must be captured at the top of the ladder, and why "we can just collect more telemetry later" is false — later is too late for data already aggregated away.

### Why offline derivation is the design decision that makes the project work

Stage 0's principle: **capture once at full fidelity; generate every telemetry view and every degradation regime offline, as a deterministic function of the capture plus a seed.**

Four consequences, and each one is load-bearing:

1. **Ground truth survives degradation.** The PCAP is never masked. You always have an exact reference to score against, no matter how bad the model's inputs get. This is what makes the robustness curve valid.
2. **Observability becomes free to vary.** A different missingness regime is a different *mask*, not a different *experiment*. One 8-hour emulator run yields as many observability regimes as you want, at the cost of a few seconds of CPU each. Your factorial design over {rate × mechanism × type} costs **one** run, not one run per cell.
3. **Ground truth generation is decoupled from the degradation process.** They cannot confound each other, because one finished before the other started. If instead you degraded telemetry *during* the run (by, say, killing the collector), the degradation would perturb the network itself — a dead collector frees CPU, which changes traffic timing — and the treatment would contaminate the thing being measured.
4. **Reproducibility.** A regime is `(run_id, mask_config, seed)`. Anyone with the raw capture can regenerate it byte-identically, including you in six months.

> Keep the seeds for traffic and for masks in **separate namespaces**. You want to pair the same traffic realization with many masks, and the same mask with many traffic realizations. If one seed drives both, those two sweeps are entangled and you cannot separate the variance.

---

## 5. Telemetry collection architecture

Three levels, all derived from the same PCAP. Only the interface counters are online, and only as a validator.

### Level 1 — Packet data (PCAP)

**How:** one `tcpdump` per monitored interface, started before traffic, stopped after.
**Contains:** every packet, header-only, exact timestamp.
**Frequency:** event-driven — one record per packet.
**Volume:** at 20 Mbps core links, ~40% mean utilization, 64 B snaplen, 6 links → **roughly 1 GB per hour total**. An 8-hour run is ~9 GB. Compressible ~2–3× afterwards.
**Strengths:** complete; the basis for everything else; exact timing.
**Weaknesses:** capture can drop under load; large; not a realistic model of operational telemetry (nobody runs full capture on every link in production).
**Role:** **ground truth only.** Never a model input. Using it as a feature would be cheating — it is information the deployed system would never have.

### Level 2 — Flow records (IPFIX-style), derived offline

**How:** group PCAP packets by 5-tuple, with an inactive timeout (e.g. 15 s) and an active timeout (e.g. 60 s), emitting a record when either fires.
**Contains per record:** src/dst IP, src/dst port, protocol, byte count, packet count, first/last timestamp, ingress/egress interface, TCP flag union.
**Frequency:** event-driven, with **export at flow end — meaning records describe the past and arrive late.** This delay is not a bug to remove; it is a realistic property to model and later to degrade.
**Volume:** small — thousands of records per hour.
**Strengths:** realistic (this is what operators actually have); gives communication structure, i.e. graph edges; supports per-application features via ports.
**Weaknesses:** no intra-flow rate shape; late and chunked; sensitive to timeout configuration; heavy when there are many small flows.
**Role:** **secondary input** — the source of features like `flow_count`, `tcp_bytes`, `udp_bytes`, `new_flows`, and any future communication-graph work. **Not** the primary forecasting input in v1.

### Level 3 — Interface counters (SNMP-style), derived offline + sampled online

Two distinct artifacts that should not be confused:

**(a) The derived counter stream — the model's primary input.**
Built offline from PCAP by integrating bytes per interface over time into a **cumulative** series, then sampling it at the modelled poll interval. Because it is generated, it is exact before degradation, and the degradation (missed polls, delay, noise, wrap, reset) is applied afterwards as a seeded mask.

**Why build the counter model as *cumulative* and then difference it, rather than generating per-interval rates directly?** Because that is what real counters are, and it reproduces the failure mode that matters: **a missed poll corrupts two intervals, not one.** If you poll at t=10, t=20, and t=30, and the t=20 poll is lost, you do not lose one interval — you get a single 20-second delta that must be either discarded or split. Generating rates directly would quietly erase the most characteristic property of real SNMP missingness, and would make your missingness model easier than reality in exactly the wrong way.

**(b) The online counter sample — the validator.**
A small process reads kernel counters at 100 ms and writes them with timestamps. In Mininet this is easy: switch- and router-side interfaces live in the root namespace, so all of them can be read from one process without entering any namespace, from `/sys/class/net/<iface>/statistics/{tx,rx}_bytes` (and `tx_packets`, `rx_packets`, `tx_dropped`, `rx_dropped`).
**Volume:** 12 interfaces × 10 Hz × ~60 bytes ≈ **2 KB/s**. Negligible.
**Role:** validate PCAP (§4), and provide `drops`/`errors` columns that PCAP cannot give you (a packet dropped at the egress queue never appears in a capture on that interface).

### Which should be primary?

**The derived interface-counter stream.** It is:
- exactly what the prediction target is computed from, so inputs and target are consistent;
- the cheapest and most universal telemetry in real networks, so findings transfer;
- the one where the missingness mechanisms we care about (missed polls, cumulative-counter corruption, wrap, reset) have a natural and defensible model;
- low-dimensional enough that every model family in the Stage 0 ladder can consume it on identical terms.

Flow records are a **secondary feature source**. PCAP is **ground truth and never an input**.

### Computing link utilization from interface byte counters

The whole target variable, spelled out.

**Step 1 — counters are cumulative.** `tx_bytes` is a monotonically increasing total since the interface came up. It is not a rate.

**Step 2 — difference consecutive polls.**
```
bytes_in_interval = tx_bytes(t_k) − tx_bytes(t_{k−1})
```

**Step 3 — divide by the actual elapsed time, not the nominal interval.**
```
rate_bps = bytes_in_interval × 8 / (t_k − t_{k−1})
```
Use the *recorded* timestamps. Polls jitter; a poll nominally at 10 s may land at 10.037 s. Dividing by the nominal 10 always is a silent 0.4% error that varies with system load — which means it correlates with traffic, which means it is not noise, it is bias.

**Step 4 — normalize by capacity.**
```
utilization = rate_bps / capacity_bps
```

**Step 5 — and this is the one people get wrong: `capacity_bps` is time-varying.**
One of our planned events is a deliberate capacity change (1 Gbps → 100 Mbps). If you store a single capacity per link, then at the moment of that event utilization appears to jump by 10× **with no change in bytes at all**. A model reading only utilization would see a massive traffic surge that never happened.

> That is an observability-versus-behavior confusion in miniature, and it is the project's central question in one line. Keep `capacity_bps` as a **per-bin column**, keep raw `bytes` alongside `utilization`, and record every capacity change in the event log. Then you can run the experiment *both* ways — with the model told about the capacity change and with it kept ignorant — and measure what that knowledge is worth. That is a real experiment you get for free by storing one extra column.

**Edge cases to handle in the derivation code:**
- **Counter wrap** (32-bit counters wrap at ~4.29 GB). Detect `new < old` and either add 2³² or mark the interval invalid. Which you choose matters: real collectors get this wrong sometimes, which is the *corrupted telemetry* case from Stage 0. Model it deliberately.
- **Counter reset** (interface down/up zeroes the counter). Distinguishable from wrap only with the link-state log — another reason to keep the event log aligned.
- **Missing poll.** Produces a wide interval. Options: discard both bins, or split proportionally. **The choice is itself a research variable** — proportional splitting assumes uniform traffic within the gap, which is exactly what is false during a burst.

---

## 6. Time

Time alignment is where datasets silently break. Four rules, then the Δ question.

### The rules

**Rule 1 — one clock.** All Mininet namespaces share the host kernel clock, so PCAP timestamps from R1's interface and R4's interface are directly comparable with no correction. **This is a genuine gift of emulation** — on real hardware, aligning timestamps across devices to millisecond accuracy is its own project. Use `CLOCK_REALTIME` consistently and record the run's start time in absolute UTC in the metadata.

> **Correction, 2026-09-30 (Stage 2).** "Use `CLOCK_REALTIME` consistently" is necessary but **not sufficient**, and this document was wrong to stop there.
>
> Packet timestamps and counter wall-times are realtime, so the measurement window's endpoints must be realtime too. But every phase *duration* — warm-up, measurement, quiet period — is governed by `CLOCK_MONOTONIC`. Those two agree only while realtime does not step.
>
> A Run 2 attempt (`run2_c1_failure_20260930T064515Z`) proved they can diverge badly: the host suspended mid-run, monotonic froze, realtime jumped +9,505 s on resume, and the window was recorded as 10,016 s containing 303 s of traffic. Binning then produced ~970 phantom empty bins.
>
> The corrected rule is: **record both clocks and require them to agree.** `measurement_window.json` now carries `window_duration_s`, `window_duration_monotonic_s` and `clock_skew_s`, and validation checks the skew *and* independently scans the counter series for realtime/monotonic divergence. A run whose realtime clock stepped is not repairable — libpcap timestamps cannot be un-stepped — so the correct response is to make it detectably invalid and discard it.
>
> A second, related correction: a phase origin must be anchored to an **observed** event, not to a proxy for one. See [`../STAGE_2_CLOSURE.md`](../STAGE_2_CLOSURE.md) §9A.

**Rule 2 — bins are half-open intervals, and you must say so.** A row labelled `t = 1000` is ambiguous: does it mean `[1000, 1010)` or `[990, 1000)`? Store **`t_start` and `t_end` explicitly as columns.** Do not store one timestamp and a convention. This ambiguity is the single most common cause of accidental lookahead — off by one bin in the wrong direction and your "forecast" is reading the answer.

**Rule 3 — bin from packet timestamps, not from poll timestamps, when computing the target.** PCAP gives exact per-packet times, so `bytes in [T, T+Δ)` is exact with no boundary error. The counter stream has jittered poll times, so re-binning it to fixed boundaries requires interpolation and carries a small error. Therefore: **derive the ground-truth target from PCAP; derive the model's input counters from the counter model.** Keep them as separate columns and never let the target be computed from the degraded stream.

**Rule 4 — align the event log to the same clock.** Every intervention writes `{t_wall_utc, t_run_seconds, event_type, parameters}` at the moment it is executed, from the same process and clock. An event label that is 2 seconds off makes a detection-delay measurement meaningless when your bin is 10 seconds.

### The vocabulary

- **Packet timestamp:** when the kernel saw this packet. Exact, per-packet.
- **Flow start/end:** first and last packet times of a 5-tuple group. A *derived* interval, dependent on your timeout settings.
- **Counter poll time:** when a cumulative counter was read. Jittered by scheduling.
- **Sampling interval:** the nominal gap between polls (what you asked for).
- **Aggregation window (Δ):** the bin width for the analysis dataset (what you analyse at). **These last two are different things and should not share a variable name.**

### Is Δ = 10 s sensible?

**Yes as a starting analysis interval, with two corrections to how you treat it.**

**What 10 s captures:** flow arrivals and departures, congestion episodes lasting longer than a few seconds, traffic-regime changes, the effect of a reroute, the shape of an injected demand curve. All the phenomena the project is actually about.

**What 10 s hides — and it hides a lot:**
- The TCP sawtooth (congestion window cycles at RTT scale, 20–50 ms here) averages out completely.
- Microbursts vanish. **A link that is idle for 9 s and saturated for 1 s reports 10% utilization.** Ten percent sounds healthy; the link dropped packets. This is the "utilization is an average" trap and it should be stated as a limitation in the write-up, not discovered by a reviewer.
- Queue dynamics, and therefore the real mechanism of loss and delay.
- Short flows — a 200 ms web transaction is a fractional contribution to one bin.

**How changing Δ changes the dataset:**

| | Smaller Δ (1 s) | Larger Δ (60 s) |
|---|---|---|
| Samples per hour per link | 3,600 | 60 |
| Variance per bin | high | low |
| Lag-1 autocorrelation | very high → **persistence becomes almost unbeatable** | lower |
| Event localization | sharp | blurred across bins |
| Seasonality visibility | buried in noise | clear |
| Storage | larger | smaller |

Note the trap at both ends. At Δ = 1 s the signal is so autocorrelated that persistence wins trivially and no model can demonstrate value. At Δ = 60 s you get 60 samples per hour, and an 8-hour run yields 480 samples total — not enough to train anything. **Δ = 10 s sits in the useful middle**, which is why it was a good instinct.

**Correction 1 — sample the counters at 100 ms and treat Δ as a derived parameter.**

Do not collect at 10 s. Collect at **100 ms** and re-bin offline. Because counters are cumulative, aggregation is lossless: bytes in `[T, T+10s)` computed by differencing two 100 ms samples at the boundaries is exactly the same number as summing 100 intermediate deltas. So a single run supports Δ ∈ {1, 5, 10, 30, 60} s with no re-running.

This matters because **Δ is a methodological choice that will be questioned**, and the difference between "we chose 10 s" and "we chose 10 s and here is the sensitivity analysis across five values from the same data" is the difference between an assumption and a result. Decouple an expensive data collection from a cheap analysis choice whenever you can; this is the clearest opportunity in the project to do so.

**Correction 2 — you must inject seasonality, or half the Stage 0 baseline ladder is untestable.**

Real networks have diurnal cycles, and `seasonal-naive` — the Stage 0 headline baseline everything else is scored against — needs a period to exploit. A testbed run has no day/night unless you create one.

So: drive the traffic generators with a **compressed synthetic diurnal cycle**. Make one "day" last, say, 20 minutes. An 8-hour run then contains 24 full cycles, which is enough for a seasonal baseline to learn from and enough to hold out several complete cycles for testing.

Be explicit that this is synthetic and compressed. The point is not to imitate a real diurnal curve; it is to give the dataset **known, exploitable periodic structure** so that seasonal methods have something to find and the comparison between naive, seasonal, and learned models is meaningful.

**Correction 3 — check that the dataset is not degenerate.**

Run length drives sample count: at Δ = 10 s, an 8-hour run gives 2,880 bins per link — a reasonable minimum for train/validation/test with drift events in the test period. Shorter runs will not support Stage 2.

And before declaring the data good, **compute the persistence baseline's error.** If MAE is near zero, your traffic is too smooth and nothing downstream will be learnable — no model can beat a baseline that is already perfect. If MAE is near the signal's standard deviation, your traffic is pure noise and nothing is learnable either. **The difficulty of the dataset is a design parameter you set deliberately**, via the stochasticity of the traffic model (see `04-traffic-and-events.md`). Measure it in Stage 1; do not discover it in Stage 3.
