# Run 2 — Controlled Link Failure and Rerouting

**Run:** `run2_c1_failure_20260930T095742Z` · **Verdict: PASS (50/50)**
**Artifacts:** `experiments/runs/run2_c1_failure_20260930T095742Z/` (298 MB, 22 PCAPs)
**Config:** `configs/run2_c1_failure.yaml` (extends `run1_diamond.yaml`)
**Manifest SHA-256:** `07d79b49e7a807b6504db5ed145c7ab822042ba983b462392dcb95cdec32cab5`
**Code revision:** `b21c5a18fb679074f93bcf20db403fffd20500e0` (uncommitted changes present at run time; see §9)
**UTC:** 2026-09-30T09:57:42.744855Z → 2026-09-30T10:04:48.272120Z · seed 20260930

Apparatus validation, not research data. The question is whether a deliberate change to the network produces the predicted change in the telemetry, at the predicted time, recorded faithfully.

---

## 1. Design

The Run 1 workload, unchanged: flows A (h1→h3, 500 pps), B (h2→h4, 250 pps), C (h5→h3, 375 pps), 1042 wire bytes per packet. One intervention.

| | | |
|---|---|---|
| Warm-up | 30 s | traffic flowing, excluded from the window |
| Measurement | 300 s | window span measured 303.000189 s |
| `link_failure` | +153.7 s after window open | c1 interfaces down, both ends |
| `routing_change` | +155.7 s | profile `primary_r2` → `alt_r3` |

The 2 s gap is a configured `convergence_delay_s`, not an artifact of how long the code takes. Taking c1 down withdraws the connected `10.100.1.0/30`, so R1's static route to `10.0.3.0/24` stops resolving and A/B blackhole at the ingress router until `alt_r3` is installed. The outage is a controlled quantity and is ground truth.

## 2. Prediction, written before the run

```
before   c1 = A+B   = 6.252 Mbps / 20 Mbps = 31.26 %
         c2 = A+B   = 6.252 Mbps / 20 Mbps = 31.26 %
         c3 = 0                              c4 = C = 3.126 / 10 = 31.26 %

after    c1 = c2    = 0
         c3 = A+B   = 6.252 Mbps / 20 Mbps = 31.26 %
         c4 = A+B+C = 9.378 Mbps / 10 Mbps = 93.78 %
```

Both paths (`R1→R2→R4` and `R1→R3→R4`) cross two shaped 10 ms core links, so **nominal RTT is unchanged at ~44 ms**. Any measured increase is therefore queueing, separated from path length by construction.

## 3. Clock integrity

| | |
|---|---|
| Window, `CLOCK_REALTIME` | 303.000189 s |
| Window, `CLOCK_MONOTONIC` | 303.000193 s |
| `clock_skew_s` | **−4 × 10⁻⁶** |
| Verdict | PASS — no realtime step detected in the counter series |

Recorded because an earlier attempt failed here; see §8.

## 4. Event timeline

All on one clock, shared with packet timestamps and counter samples.

```
   0.107  run_start
   0.401  link_identification          12/12 directed links resolved a peer MAC
   0.927  traffic_observed             startup delay 25.384 ms after spawn
   0.927  traffic_start
   0.927  warm_up_start
  30.927  warm_up_end
  30.927  measurement_window_open
  30.928  probe_start  (h1->h3)
  30.928  probe_start  (h5->h3)
 184.633  link_failure                 scheduled +153.7 s, firing error +0.167 ms
 186.633  routing_change               scheduled +155.7 s, firing error +0.145 ms
 332.927  traffic_stop
 333.928  measurement_window_close
 334.459  run_end
```

Convergence delay, measured: **1.999978 s**. Routing profile `primary_r2` → `alt_r3`.

## 5. Pre/post utilization — measured

Complete 10 s bins only, workload traffic only, settle margin 10 s either side of the intervention.

| Link | Pre-event | Post-event | Predicted post | sd | bins | Status |
|---|---:|---:|---:|---:|---:|---|
| c1 | 0.312600 | 0.000000 | 0 | 0 | 14 / 13 | PASS |
| c2 | 0.312600 | 0.000000 | 0 | 0 | 14 / 13 | PASS |
| c3 | 0.000000 | 0.312600 | 0.3126 | 0 | 14 / 13 | PASS |
| **c4** | 0.312600 | **0.937800** | **0.9378** | 0 | 14 / 13 | PASS |

Standard deviation is exactly zero in every cell. c4 tripled while flow C's path, rate and links were untouched.

## 6. The transition bin

Bin 15 spans 150–160 s and contains the failure at 153.7 s, so c1 carried A+B for 3.7 s of it.

```
 bin  t_off        c1        c2        c3        c4
  13  130.0  0.312600  0.312600  0.000000  0.312600
  14  140.0  0.312642  0.312600  0.000000  0.312600
  15  150.0  0.115662  0.116037  0.134043  0.580019   <- link_failure 153.7 s
  16  160.0  0.000000  0.000000  0.312600  0.937800
  17  170.0  0.000000  0.000000  0.312600  0.937800
```

Fractional-occupancy prediction for c1: 0.37 × 0.3126 = **0.115662**. Measured **0.115662** — agreement to six decimal places between the scheduler's event label and an independent count of captured packets.

c3's rise lags its own `routing_change` by ≈12 ms, which is the measured cost of executing four `ip route replace` commands and forwarding the first packet. A measured convergence cost, not an assumed one.

## 7. Flow movement, from 5-tuples

| Link (loaded direction) | Pre-event | Post-event |
|---|---|---|
| c1 `R1→R2` | A 71,851 · B 35,925 | — |
| c2 `R2→R4` | A 71,851 · B 35,926 | — |
| c3 `R1→R3` | — | A 67,154 · B 33,577 |
| c4 `R3→R4` | C 53,887 | A 67,159 · B 33,580 · **C 50,366** |

C is present on c4 both before and after, so the c4 increase is rerouted A and B — not a rate change in C. This is what distinguishes "traffic moved" from "traffic grew".

## 8. RTT, loss and queueing

| | pre-event | post-event | Δ |
|---|---:|---:|---:|
| h1→h3 min | 44.100 ms | 44.100 ms | **0** |
| h1→h3 mean | 44.140 ms | 44.246 ms | +0.106 ms |
| h1→h3 p95 | 44.200 ms | 44.700 ms | +0.500 ms |
| h1→h3 max | 44.300 ms | 45.500 ms | +1.200 ms |
| h5→h3 mean | 24.115 ms | 24.154 ms | +0.039 ms |

Probe loss: h1→h3 **2 of 302** (0.662 %), h5→h3 **0 of 302**. Only the probe crossing the failed link lost echoes, and 2 lost echoes at 1 Hz reconciles exactly with the 2.0 s convergence delay.

Workload loss: A 1,005 · B 503 · **C 0**, against 165,000 / 82,500 / 123,750 sent. A and B lost exactly 2 s of their rates; C lost nothing. **There was no congestion loss at 93.78 % utilization.**

> **Interpretation — read before quoting the 93.78 % figure.**
> Minimum RTT is identical before and after, confirming the nominal path delay really is unchanged; the +0.106 ms mean is queueing. But it is a *small* amount of queueing, and that is a property of **this workload**, not a property of 93.78 % utilization.
>
> Queue growth at high utilization comes from **burstiness**. Three constant-rate flows arrive almost periodically, which approximates a D/D/1 queue, where occupancy stays near zero even at high load. A network carrying bursty traffic at 93.78 % would behave very differently.
>
> This run does **not** establish that 93.78 % utilization is safe, harmless, or representative. It establishes what a nearly periodic CBR workload does at that utilization on this emulated link.

## 9. PCAP vs counters — a distinct regime from Run 1

| Link | Byte-exact bins | Worst bin | Whole-run sum | % of link traffic | Non-zero bins |
|---|---|---:|---:|---:|---|
| c1 | 28/30 | 16,672 B | −15,630 B | 0.013011 % | 14, 15 |
| c2 | 29/30 | 15,630 B | −15,630 B | 0.013010 % | 15 |
| c3 | 29/30 | 15,630 B | +15,630 B | 0.013859 % | 15 |
| c4 | 29/30 | 15,630 B | +15,630 B | 0.006795 % | 15 |

Gate: the project's Stage-1 rule, **≤ 0.5 %**, unchanged. Worst observed 0.0139 %.

The skew concentrates in **bin 15, the transition bin**, and is ~15 packets. The signs are consistent: links *losing* traffic under-capture relative to the counter, links *gaining* traffic over-capture.

This must not be described as the same phenomenon as Run 1's steady-state skew. In Run 1 the cumulative PCAP/counter difference oscillated by 0–2 packets and **returned to exactly zero** over the run — non-atomic observers sampling a continuous process. Here the whole-run sum does **not** cancel: it is ±15,630 B. A link-state change is precisely the moment at which two observation points on the same interface stop seeing the same sequence of packets, so a residual is expected. It is bounded, explained and far inside the gate, but it is a different regime and is recorded as one.

Final partial bin (c4): 3.000189 s, pcap 19,148 B vs counter 43,114 B. Flagged `bin_complete = 0`; it is short *and* spans traffic stop, so it is not a valid utilization sample.

## 10. What this run establishes, and what it does not

**Establishes:**
- The apparatus can inject a real link failure mid-run and install a routing transition, and record both as distinct, timestamped ground-truth labels.
- The resulting network-state change matches an arithmetic prediction made in advance, to six decimal places on every loaded link.
- The derivation pipeline handles a behavioural transition without modification.
- A non-local dependency is observable: a link fails and a *different* link's load triples.

**Does not establish:**
- That a graph model outperforms a flat model, or that a GNN is required (see §11).
- That this behaviour generalises to real networks, or to bursty traffic.
- That the observed RTT behaviour is representative of real high-utilization networks.
- Anything about detection, adaptation or forecasting — no model exists.

## 11. Row-granularity evidence

c4's own pre-event history is 14 complete bins of `0.312600` with variance **exactly 0**. Nothing in that local series anticipates a 3× step, because the cause is not in c4's past.

The contemporaneous network-wide state does contain it: c1 fell to zero and c3 rose in the **same bin**, and c3 and c4 are structurally adjacent through R3.

This establishes an **information-availability difference** between a link-local temporal view and a network-wide spatial view. It does not establish that a graph representation is optimal, that a graph model will improve prediction, or that a GNN is required. Model selection is a Stage 3 question and is deliberately left open.

## 12. Superseded attempts

Three earlier attempts are preserved unmodified; all three failed for apparatus reasons, not research reasons. See [`docs/STAGE_2_CLOSURE.md`](../STAGE_2_CLOSURE.md) §8.
