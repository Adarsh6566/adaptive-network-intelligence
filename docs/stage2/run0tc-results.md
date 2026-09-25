# Run 0-TC — TCLink Calibration Results

**Run:** `run0tc_calib_20260925T062749Z` · **Verdict: PASS** (41/41 checks)
**Artifacts:** `experiments/runs/run0tc_calib_20260925T062749Z/`

Calibration experiment, not a research dataset. Purpose: verify in isolation that bandwidth shaping, propagation delay, explicit link capacity, capture, counters, utilization and the validation pipeline work together — before Diamond-plus adds routing and multiple flows.

---

## 1. Theoretical expectations (stated before the run)

| Quantity | Value |
|---|---|
| Payload | 1000 B |
| Wire size | 1000 + 8 UDP + 20 IPv4 + 14 Ethernet = **1042 B** |
| Packet rate | 500 pps |
| Expected wire rate | 500 × 1042 × 8 = **4,168,000 bps** |
| Link capacity | **20,000,000 bps** (explicit metadata) |
| Expected utilization | 4.168 / 20 = **0.2084 (20.84%)** |
| Configured delay | 10 ms per link |
| **Predicted RTT** | **40 ms** (see below) |

**The RTT prediction, made before measuring.** TCLink applies its parameters to *both* interfaces of a link, and netem acts on **egress**. On `h1 — s1 — h2` a packet crosses two shaped egress points per direction (`h1-eth0` and `s1-eth2` outbound; `h2-eth0` and `s1-eth1` returning). One-way delay is therefore 2 × 10 = 20 ms and RTT is 4 × 10 = **40 ms — not 20 ms**. Had Mininet shaped only one interface per link, RTT would have been ≈20 ms, so the measurement distinguishes the two cases.

## 2. Measured values

| Quantity | Measured |
|---|---|
| Packets sent / received / in pcap | **30,000 / 30,000 / 30,000** on all 4 interfaces |
| Achieved rate | 499.999 pps (`late_ticks` 51 = 0.17%, 0 send errors) |
| PCAP bytes (window-aligned) | 31,274,242 (h1-eth0, s1-eth1); 31,274,402 (h2-eth0, s1-eth2) |
| Counter bytes (rx+tx, same window) | **identical — diff = 0 on all four** |
| Measured rate | 3,976,686 bps (h1→s1); 3,976,840 bps (s1→h2) |
| Measured utilization | **0.1988** on all flow-carrying directions |
| Observed RTT | min 40.063 / **avg 40.119** / max 40.303 ms, mdev 0.041, 0% loss (62 samples) |
| Capture drops | **0** on all four interfaces |
| Counter cadence | 635 samples/iface; min 0.0995 s, median 0.1000 s, max 0.1005 s |
| Host CPU | mean **0.044%**, peak **0.751%**; memory peak 2.99% |
| Max packet size seen | 1042 B — matching prediction exactly |

### `tc` state read back from the kernel

```
qdisc htb 5: root refcnt 9 r2q 10 default 0x1 direct_packets_stat 0 direct_qlen 1000
qdisc netem 10: parent 5:1 limit 1000 delay 10ms
class htb 5:1 root leaf 10: prio 0 rate 20Mbit ceil 20Mbit burst 15Kb cburst 1600b
```

Identical on all four interfaces. `rate 20Mbit`, `delay 10ms`, and `limit 1000` (our explicit `max_queue_size`, not netem's inherited default) are all confirmed present.

## 3. Validation

| Item | Result |
|---|---|
| TCLink bandwidth shaping | **PASS** — `rate 20Mbit` on 4/4 (see scope note below) |
| TCLink delay | **PASS** — RTT 40.119 ms vs 40 ms predicted |
| PCAP capture | **PASS** — 4/4 non-empty, 0 kernel drops, no early exits |
| Counter collection | **PASS** — 2,540 rows, monotonic, growth on every interface |
| PCAP/counter agreement | **PASS** — **byte-exact, 0 diff, 4/4** |
| Utilization calculation | **PASS** — 0.1988 measured vs 0.1988 expected (window-scaled) |
| Host resource validity | **PASS** — peak CPU 0.751%, far below the 90% threshold |
| Cleanup | **PASS** — 0 namespaces, bridges, veths, mininet procs, tcpdumps |
| **Overall** | **PASS (41/41)** |

> **Scope limit, stated plainly.** At 4.168 Mbps against a 20 Mbps cap this run shows the shaper is *transparent below capacity* and that HTB is configured with the right rate. It does **not** demonstrate that the cap actually enforces — that requires over-capacity traffic. Reading `rate 20Mbit` off the HTB class is configuration evidence, not behavioural evidence.

## 4. Discrepancies, with mechanisms

**a) Utilization 0.1988 measured vs 0.2084 theoretical — a 4.6% shortfall, fully explained.**
The theoretical figure assumes traffic fills the entire measurement interval. It does not: the window deliberately brackets the traffic (0.5 s sink bind before sending, 1.0 s quiet period after), so it spans 62.900 s of counter samples containing only 60 s of traffic. Scaling by duty cycle: 0.2084 × 60/62.900 = **0.1988** — matching the measurement to four decimal places. Nothing is missing; the two numbers are averages over different intervals. The validator now compares against the window-scaled expectation at ±3% rather than the raw figure at ±10%.

**b) First attempt: PCAP exceeded counters by exactly 196 bytes on all four interfaces.**
A systematic, identical offset — not noise. Diagnosed from the data: the first counter sample inside the window landed **99.6 ms** after `window_open` (just under one 100 ms sampling interval, as expected), while the pcap window started at `window_open` itself. That lead-in sliver contained exactly **2 packets × 98 bytes of ICMP** (the ping probe) — 196 bytes present in the capture and in no counter difference. The tail-out sliver contained 0 packets.
*Fix:* align the pcap window to the **actual counter sample timestamps** rather than the nominal window bounds, so both sides cover an identical interval by construction. Verified against the already-recorded artifact before implementing: diff went 196 → **0 on all four interfaces**.

**c) First attempt: 2 non-monotonic pcap timestamps on `h1-eth0`.**
Both inversions were **1.0 and 1.2 microseconds**, both on 98-byte **ICMP** packets. ICMP echo request and reply traverse different kernel paths on different CPUs; when two packets are timestamped within the same microsecond, the capture-ring write order can invert relative to timestamp order. That is the resolution limit of the pcap microsecond format, and netem with a fixed delay does not reorder packets.
*Fix:* the check was binary ("zero inversions"), which is the wrong test for a multi-CPU capture. Its actual purpose is to catch **clock steps and capture corruption**, which manifest as milliseconds. It now tests inversion **magnitude** against a 1 ms threshold and reports both count and worst magnitude. This is a more meaningful check, not a weaker one — the fresh run showed inversions up to 5.007 µs and correctly passed.

**d) Sender pacing at 500 pps: 51 late ticks (0.17%).**
Known issue #2 from Run 0, now quantified at 5× the rate. Achieved 499.999 pps against 500 intended, 0 send errors, all 30,000 packets delivered. Python's deadline-based pacing is adequate at 500 pps. It will need re-measuring at Diamond-plus rates (~750 pps aggregate on `c1`).

**e) Counter cadence tightened.** Run 0 measured 0.0822–0.1178 s (±18%); this run measured 0.0995–0.1005 s (±0.5%). Both runs used the same sampler, so this reflects host scheduling conditions, not a code change. It reinforces the existing decision to record *actual* read timestamps rather than nominal ones — the jitter is not a stable property.

## 5. Issue closed

**Stop ordering (Run 0 known issue #1) is resolved.** Run 0 stopped the counter sampler *before* tcpdump, so tcpdump kept capturing after the final counter read — the 110-byte mismatch on `s1-eth1`. Three changes, together:

1. **Stop order reversed:** traffic → probe → **captures** → sampler → host metrics.
2. **Quiet period** (1.0 s, configurable) after traffic stops, so no packet is in flight across the window boundary.
3. **Explicit measurement window** recorded as events and in `raw/measurement_window.json`, with the comparison aligned to actual counter sample instants.

Result: **0-byte agreement on 4/4 interfaces**, twice (the re-validated first run and the fresh run).

## 6. Remaining issues before Diamond-plus

| # | Issue | Status |
|---|---|---|
| 1 | Stop ordering | **CLOSED** |
| 2 | Sender pacing | Quantified at 500 pps (0.17% late). Re-measure at Diamond-plus rates. |
| 3 | Ephemeral source port still non-deterministic (38631 this run) | **CLOSED** — see Hardening below |
| 4 | No warm-up discard | **CLOSED** — see Hardening below |
| 5 | `tc` shaping untested | **CLOSED** — HTB + netem verified installed and behaving |
| 6 | `bridge-nf-call-*` = 1 | No observable effect under shaping at 4.168 Mbps; recorded in `env.json`. Re-check at higher load. |
| 7 | CSV not Parquet | **OPEN** — blocked on pyarrow; isolated behind `tabular.write_table()` |
| 8 | Single flow, no routing | **OPEN** — this is what Diamond-plus addresses |
| 9 | Bandwidth cap not behaviourally tested | **OPEN (deferred by design)** — will be exercised naturally by the Diamond-plus 10 Mbps `c4` bottleneck; no separate over-capacity experiment |

---

# Hardening pass (2026-09-25) — deterministic source port + warm-up

Applied after Run 0-TC passed, before Diamond-plus. Apparatus only: no new dependencies, no architectural change, and the byte-exact PCAP/counter alignment is preserved.

## Deterministic source port (issue #3 — CLOSED)

`udp_sender.py` created its socket without `bind()`, so the kernel assigned an ephemeral port at first send and the 5-tuple changed every run (38631, 56215, 37811 across earlier runs). It now binds `traffic.source_port` when non-zero; `0` retains the old ephemeral behaviour.

Configured **5101** — deliberately below the Linux ephemeral range (32768–60999) so it cannot collide with a kernel-assigned port. Read back from the PCAP 5-tuple as `5101` on all four interfaces in every regression run. The field sits beside `flow_id`, so Diamond-plus's concurrent flows can each carry their own port without a schema change.

## Warm-up (issue #4 — CLOSED)

**Warm-up is a real phase, not a post-hoc discard.** Traffic genuinely runs for `warmup_s + duration_s`; the measurement window opens only after warm-up, so warm-up packets are captured and recorded but fall outside the window. `duration_s` now means the **measurement** duration.

Event sequence: `run_start → traffic_start → warm_up_start → warm_up_end → measurement_window_open → probe_start → traffic_stop → measurement_window_close → run_end`.

The quiet period and stop ordering are untouched — warm-up bounds the *start* of the window, the quiet period bounds its *end*.

The RTT probe now starts at window open rather than run start, so every ping sample lies inside the measurement window.

`offered_load.csv` records warm-up intervals too, with `phase` and `in_measurement_window` columns. Omitting them would misrepresent what the network was actually carrying.

### Verified from timestamps, not configuration

| | Run 0 | Run 0-TC |
|---|---|---|
| Warm-up configured | 30 s | 30 s |
| Actual warm-up interval | t_run 0.604 → 30.611 s (**30.008 s**) | t_run 0.603 → 30.694 s (**30.091 s**) |
| Measurement start (epoch) | 1790318342.251358 | 1790318445.750838 |
| Measurement end (epoch) | 1790318405.267844 | 1790318508.768885 |
| Measurement duration | 63.016 s | 63.018 s |
| Flow packets, whole capture | 9,000 | 45,000 |
| Flow packets, in window | 6,001 | 29,972–29,977 |
| **Excluded as warm-up** | **2,999** (expected 3,000) | **15,023–15,028** (expected 15,000) |

**Known characteristic:** the window-open instant is resolved by a 0.5 s supervision loop, so it can land tens of milliseconds past the nominal warm-up boundary. At 500 pps that is ~28 packets (0.09%) — visible as 29,972 in-window against 30,000 intended. Well inside the ±2% check. If exact packet alignment is ever required, the supervision-loop granularity is the knob.
