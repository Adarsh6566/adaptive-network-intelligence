# Run 1 — Diamond-plus Calibration Results

**Run:** `run1_diamond_20260925T085845Z` · **Verdict: PASS (33/33)**
**Artifacts:** `experiments/runs/run1_diamond_20260925T085845Z/` (299 MB, 22 PCAPs)

Calibration, not research data. The question is whether measured per-link traffic matches arithmetic done in advance — not what the network does under realistic load.

---

## 1. Design

Three deterministic CBR UDP flows on the validated Diamond-plus topology, routing profile `primary_r2`, no route changes.

| Flow | Path | Source port | Rate | Core links |
|---|---|---|---|---|
| **A** | h1 → R1 → R2 → R4 → h3 | 5101 → 5001 | 500 pps | c1, c2 |
| **B** | h2 → R1 → R2 → R4 → h4 | 5102 → 5002 | 250 pps | c1, c2 |
| **C** | h5 → R3 → R4 → h3 | 5103 → 5003 | 375 pps | c4 |

A and C both terminate on h3 and therefore bind different destination ports.

## 2. Expected values (computed before the run)

Wire bytes/packet = 1000 payload + 8 UDP + 20 IPv4 + 14 Ethernet = **1042**.

```
A  500 x 1042 x 8 = 4,168,000 bps      150,000 packets in-window
B  250 x 1042 x 8 = 2,084,000 bps       75,000 packets
C  375 x 1042 x 8 = 3,126,000 bps      112,500 packets

c1 (20 Mbps) = A+B = 6,252,000 bps  ->  31.26 % utilization, 225,000 packets
c2 (20 Mbps) = A+B = 6,252,000 bps  ->  31.26 % utilization, 225,000 packets
c4 (10 Mbps) = C   = 3,126,000 bps  ->  31.26 % utilization, 112,500 packets
c3, c5, c6         = no workload
```

All three loaded links land on the **same 31.26%** from different absolute rates on links of different capacity — so a hardcoded capacity anywhere would show as c4 reading 15.63% instead.

## 3. Per-link attribution — measured, not assumed

Per-flow packet counts on each link, classified by **5-tuple** from the captured packets, window-restricted:

| Link | Flow A | Flow B | Flow C |
|---|---|---|---|
| **c1** (`R1-c1`) | **149,969** | **74,984** | **0** |
| **c2** (`R2-c2`) | **149,974** | **74,987** | **0** |
| **c4** (`R3-c4`) | **0** | **0** | **112,478** |

`c1 = A+B`, `c2 = A+B`, `c4 = C`, with exact zeros elsewhere. This is read off the capture, not inferred from the routing table.

## 4. Measured vs theoretical

Window span 302.900 s containing 300 s of measured traffic, so theory is scaled by that duty cycle.

| Link | Flows | Exp. packets | Meas. packets | Exp. bytes | Meas. bytes | Meas. Mbps | Meas. util | **Error** | Other pkts |
|---|---|---|---|---|---|---|---|---|---|
| c1 | A+B | 225,000 | 224,953 | 234,450,000 | 234,401,026 | 6.1908 | 0.3095 | **0.021%** | 644 |
| c2 | A+B | 225,000 | 224,961 | 234,450,000 | 234,409,362 | 6.1911 | 0.3096 | **0.017%** | 638 |
| c3 | — | 0 | 0 | 0 | 0 | 0.0000 | 0.0000 | — | 4 |
| **c4** | C | 112,500 | 112,478 | 117,225,000 | 117,202,076 | 3.0955 | 0.3095 | **0.020%** | 647 |
| c5 | — | 0 | 0 | 0 | 0 | 0.0000 | 0.0000 | — | 3 |
| c6 | — | 0 | 0 | 0 | 0 | 0.0000 | 0.0000 | — | 4 |

"Other packets" is probe ICMP and ARP, **kept separate from the workload rate throughout**. Folding it in would quietly inflate every link.

All three measured utilizations sit at 0.3095–0.3096 against a nominal 0.3126, the difference being the 302.9 s window containing 300 s of traffic (300/302.9 = 0.9904; 0.3126 × 0.9904 = 0.3096).

## 5. Other measured values

| | |
|---|---|
| Flows sent / received | A 165,000/165,000 · B 82,500/82,500 · C 123,750/123,750 (whole run incl. warm-up) |
| Achieved rates | A 500.0, B 250.0, C 375.0 pps — exact |
| Sender errors | **0** on all flows |
| Late ticks | A 2, B 25, C 38 (of 165k/82.5k/123.75k) |
| Source ports | 5101 / 5102 / 5103 — bound as configured, distinct |
| RTT h1→h3 | min **44.083** ms (theory 44), avg 44.155, 0% loss, 302 samples |
| RTT h5→h3 | min **24.069** ms (theory 24), avg 24.114, 0% loss, 302 samples |
| Capture drops | **0** on all 22 interfaces |
| Counter cadence | 3,340 samples/iface, median **0.1000 s** (min 0.0193, max 0.1807) |
| Counter resets/wraps | none |
| Host CPU | mean 0.594%, peak **2.128%**; memory peak 4.248% |
| Cleanup | 0 namespaces, 0 veths, 0 tcpdumps |

Warm-up exclusion, verified from timestamps: A 165,000 → 150,013 in-window (14,987 excluded, 15,000 expected); B 82,500 → 75,006 (7,494 vs 7,500); C 123,750 → 112,511 (11,239 vs 11,250).

## 6. Discrepancies

**a) Measured ~0.02% below theory on all three loaded links.** Consistent in sign and magnitude across c1, c2, c4 — so it is a boundary effect, not per-link loss. The measurement window is delimited by counter-sample instants, which land up to one 100 ms sampling interval inside the traffic interval; at 750 pps that is up to ~47 packets on c1. Measured shortfalls are 47, 39 and 22 packets — exactly that scale. Zero loss is independently confirmed: every sink received every packet the sender sent.

**b) PCAP vs counters: byte-exact on 10/12 core interfaces; c4's pair off by −70 bytes (0.00006%).**

Diagnosed rather than tolerated. Instrumenting the cumulative difference per counter sample showed it **oscillating between 0, −1042 and −2084 throughout the run and returning to exactly 0 over the whole capture**, with zero drops and zero errors on every interface.

The mechanism is that the kernel counter increment and the libpcap timestamp for a given packet are **not atomic with respect to each other**. At 750 pps a packet crosses c1 every 1.33 ms, so at any instant 0–2 packets sit between "counted" and "captured". Whether a window boundary lands on a moment of zero skew is luck — Run 0-TC's byte-exact result was real but fortunate with only 4 interfaces.

*Validation change, stated openly:* the hard gate is the project's pre-existing Stage-1 rule (**≤0.5%**, unchanged) plus a **new** bound on skew in packets (≤3 per interface; worst observed 0.07). Byte-exactness is now reported as an observed statistic rather than required. This removes an extra gate I had added that over-specifies beyond both the project's own criterion and what non-atomic observers can guarantee. It is not a threshold loosened to force a pass — the 0.5% rule was never in danger, with worst observed 0.00006%.

**c) Counter cadence jitter widened** to 0.0193–0.1807 s (median still exactly 0.1000 s), against 0.0995–0.1005 s in Run 0-TC. Expected: the sampler now reads 22 interfaces across 6 namespaces per tick instead of 4 across 3. It reinforces the standing decision to record *actual* read timestamps rather than nominal ones.

**d) Late ticks rose with flow count** (A 2, B 25, C 38) yet achieved rates are exact to 0.1 pps. Three Python senders now contend for CPU. Worth watching as the workload grows, not a problem at 1,125 pps aggregate.

## 7. Validation by subsystem

| Subsystem | Result |
|---|---|
| Topology build + cleanup | **PASS** — 22 interfaces, zero residue |
| Traffic (3 flows, ports, rates, errors) | **PASS** |
| Capture (22 PCAPs, drops, timestamps) | **PASS** — 0 drops |
| Counters (cadence, monotonicity, resets) | **PASS** |
| Flow identity (5-tuple distinguishable) | **PASS** |
| **Link accounting (c1=A+B, c2=A+B, c4=C)** | **PASS** — ≤0.021% error |
| Measurement integrity (warm-up, window, PCAP/counter) | **PASS** |
| Bottleneck baseline (c4 = 10 Mbps, C ≈ 3.096 Mbps) | **PASS** |
| Resources (CPU, memory, process hygiene) | **PASS** |

## 8. Remaining issues

1. **Over-capacity HTB enforcement still untested** (open since Run 0-TC). c4 is confirmed at 10 Mbps and carrying 31% — the baseline is now established, so the next step can deliberately reroute onto it.
2. **Parquet still blocked** on `pyarrow`; artifacts remain CSV behind `tabular.write_table()`.
3. **PCAP volume: 292 MB for 5 minutes.** An 8-hour research run at this rate would be ~28 GB per run. Manageable on 955 GB free, but capture scope (22 interfaces vs core-only) should be a deliberate decision before long runs.
4. **Sender pacing under contention** — late ticks scale with flow count; re-measure when the 5-layer workload adds more generators.
5. `code/run0/` now holds the shared apparatus for all runs and is a misnomer; renaming is deferred to avoid churning working paths.
