# Run 0 — Results

**Run:** `run0_smoke_20260925T054452Z` · **Verdict: PASS** (30/30 checks)
**Artifacts:** `/root/ani/experiments/runs/run0_smoke_20260925T054452Z/` (WSL-native disk)

Run 0 is a disposable plumbing test, not research data. It answers one question: can the machinery build a tiny controlled network, generate known traffic, capture it, record counters, record offered load, record events, record the environment, and shut down cleanly?

---

## 1. What ran

Topology `h1 — s1 — h2`: 2 hosts, 1 LinuxBridge switch (`lxbr`, `controller=None`), **4 interfaces** (`h1-eth0`, `s1-eth1`, `s1-eth2`, `h2-eth0`), **2 Ethernet links**, **1 end-to-end path**. Interface names were discovered from the running network, not assumed, and asserted against the expected set before capture started.

One CBR UDP flow `h1 → h2`, 1000 B payload × 100 pps × 60 s, port 5001, seed 20260925.

**Predicted before the run:** wire bytes/packet = 1000 + 8 (UDP) + 20 (IPv4) + 14 (Ethernet) = **1042**; total = 6000 packets = **6,252,000 wire bytes** ≈ 0.83 Mbps.

## 2. The headline result — four independent views agree

| View | Packets | Bytes |
|---|---|---|
| Sender (`udp_sender.py` self-report) | 6000 | 6,000,000 payload |
| Sink (`udp_sink.py` self-report) | 6000 | 6,000,000 payload |
| PCAP, flow f1, **all four interfaces** | **6000** | **6,252,000** orig_bytes |
| Prediction from arithmetic | 6000 | 6,252,000 |

The flow-level PCAP figure is **exact on all four interfaces** — not approximately right, byte-identical to the value computed on paper before the run. The header-overhead model is confirmed.

### PCAP vs kernel counters

PCAP captures **both directions** on an interface, so the correct comparison is `total_orig_bytes` against `rx_delta + tx_delta`:

| Interface | PCAP orig bytes | rx+tx counter delta | diff |
|---|---|---|---|
| `h1-eth0` | 6,254,298 | 6,254,298 | **0** |
| `h2-eth0` | 6,254,228 | 6,254,228 | **0** |
| `s1-eth2` | 6,254,228 | 6,254,228 | **0** |
| `s1-eth1` | 6,254,408 | 6,254,298 | +110 (1 packet) |

Three of four agree **exactly**. The 110-byte discrepancy on `s1-eth1` is one packet captured after the counter sampler's final sample — a stop-ordering artifact, not a fidelity problem (see §5).

> My first pass at this compared PCAP against a *single* direction and showed a spurious 0.01–0.03% error. Comparing a bidirectional capture against a unidirectional counter is simply the wrong comparison. Recording it here because Run 1 depends on getting this calibration constant right.

## 3. Capture fidelity

| Interface | pcap bytes | packets captured | **dropped by kernel** | exit |
|---|---|---|---|---|
| `h1-eth0` | 674,776 | 6031 | **0** | 0 |
| `s1-eth1` | 674,888 | 6032 | **0** | 0 |
| `s1-eth2` | 674,690 | 6030 | **0** | 0 |
| `h2-eth0` | 674,690 | 6030 | **0** | 0 |

Zero kernel drops on every interface. The ~30 packets above 6000 are ARP and IPv6 link-local multicast. All four tcpdumps ran to SIGTERM and reported statistics; none died early.

## 4. Counters

2,484 rows (621 samples × 4 interfaces) at 100 ms. Cadence measured: **min gap 0.0822 s, median 0.1000 s, max 0.1178 s** — roughly ±18% jitter.

That jitter is the empirical justification for a decision already made in Stage 2 Part C: **record the actual read timestamp, never a nominal `k × 0.1`**. Dividing by the nominal interval here would introduce a load-correlated error, which is bias, not noise.

Namespace interfaces were read via `/proc/<pid>/net/dev` (h1 pid 539, h2 pid 541); root-namespace switch ports via `/proc/net/dev`. Confirmed working — this is the mechanism Diamond-plus will need for *every* monitored interface.

## 5. Bugs found and fixed

The 10-second shakeout caught both before the real run — which is exactly what a shakeout is for.

1. **Sink never wrote its stats.** The supervisor SIGTERMs the sink at teardown; it had no handler, so it died before writing `sink_stats.json` and the receive-side cross-check was silently unavailable. *Fix:* SIGTERM/SIGINT handler plus a `finally` block that writes stats unconditionally.
2. **Phantom residual process.** `pgrep -c -f 'mininet:'` reported 1 after a clean teardown — it was matching the `sh -c` wrapper running the check itself, whose command line contains the literal pattern. *Fix:* the bracket trick, `[m]ininet:`.

## 6. Known issues to resolve before Run 1

| # | Issue | Why it matters for Run 1 |
|---|---|---|
| 1 | **Stop ordering.** tcpdump and the counter sampler stop at different instants, leaving a 1-packet boundary discrepancy. | Run 1's PCAP-vs-counter agreement is a **rejection criterion** (≤0.5%). Stop the sampler *after* tcpdump, and truncate both to a common window using recorded stop times. |
| 2 | **Sender pacing: `late_ticks = 9`** of 6000 at 100 pps. | Run 1 needs ~750 pps on `c1`. Python pacing degrades with rate; measure `late_ticks` and `achieved_pps` at target rates before trusting the offered-load record. Consider batched sends. |
| 3 | **Ephemeral source port is not deterministic** (37811 this run, 49622 in the shakeout). | Flow identity should be stable across runs with the same seed. Bind a fixed source port. |
| 4 | **No warm-up discard.** Run 0 measures from t=0. | Part A specifies discarding the first 30 s. Run 1 must implement and apply it uniformly. |
| 5 | **`tc` shaping never exercised.** Run 0 used unshaped links. | Diamond-plus needs `TCLink` with `bw`/`delay`, explicit HTB `burst` and netem `limit` (defaults drop silently). Untested so far. |
| 6 | **`bridge-nf-call-*` = 1**, recorded in `env.json`. | Harmless at 0.83 Mbps with no firewall rules present. Re-check once shaping and higher rates arrive. |
| 7 | **CSV, not Parquet.** | Deliberate — `pyarrow` is uninstallable while WSL has no outbound TCP. Isolated behind `tabular.write_table()`; the swap is one function. |
| 8 | **Single flow, single direction, no routing.** | Run 1 needs 3 concurrent flows, static routes, and per-link attribution. |

## 7. Calibration constants observed

Part A asks Run 1 to produce three constants. Run 0 gives early readings:

- **Wire-overhead factor:** payload × 1.042 at 1000 B payloads — matched prediction exactly.
- **PCAP-vs-counter offset:** **0 bytes** when compared bidirectionally over a common window. Better than the "small systematic offset" Part A anticipated; the Ethernet FCS is evidently excluded from both.
- **Baseline capture-drop rate:** **0** on all interfaces at ~0.83 Mbps.

These are from a trivially-loaded 60-second run and must be re-measured at Run 1's rates.
