# Adaptive Network Intelligence Under Changing and Incomplete Observability

A research project on short-horizon network forecasting when telemetry is incomplete **and** network behaviour is changing — and on whether a system can tell those two apart.

**Status: Stage 2 in progress. Run 1 (Diamond-plus calibration) passed 33/33 with per-link error ≤ 0.021%.**
No ML, no drift detection, no degradation yet — by design. The apparatus is being calibrated first.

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
| **Run 0** | Plumbing validation (`h1 — s1 — h2`, 1 flow) | ✅ PASS 30/30 |
| **Run 0-TC** | TCLink calibration (shaping + delay) | ✅ PASS 41/41 |
| **Hardening** | Deterministic source ports, 30 s warm-up | ✅ PASS (both regressions) |
| **Diamond-plus** | 5-router topology + static routing | ✅ PASS 14/14 × 3 profiles |
| **Run 1** | Diamond-plus calibration, 3 flows | ✅ **PASS 33/33** |
| Stage 2 · Parts B–I | Derivation pipeline, dataset, MCAR degradation | ⬜ Next |
| Stages 3–6 | Baselines → drift detection → adaptation → uncertainty | ⬜ Not started |

**Roughly a fifth of the total project.** The foundation and the instrument are built; the research itself has not begun.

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

### Run 1 — Diamond-plus calibration (33/33 PASS)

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

---

## 6. Repository layout

```
ani/
|- README.md                      this file
|- CHANGELOG.md                   every change, chronologically
|- INTERVIEW-PREP.md              study guide for explaining this project
|- STAGE0-FOUNDATION.md           research question, hypotheses, metrics, scope
|- STAGE1-DESIGN.md               testbed design and exit criteria
|
|- code/run0/                     the shared apparatus (18 modules, ~3,300 lines)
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
|   |- probes.py                  ping RTT probes
|   |- host_metrics.py            CPU/memory validity sampling
|   |- pcap_reader.py             stdlib pcap parser with time-window filtering
|   |- events.py                  events.jsonl on the shared clock
|   |- tabular.py                 the ONE place output format is decided (CSV today)
|   |- validate.py                Run 0 / Run 0-TC validation
|   |- validate_run1.py           Run 1 per-link attribution validation
|
|- configs/                       every experimental constant lives here
|   |- diamond_plus.yaml          topology, addressing, routing profiles
|   |- run1_diamond.yaml          Run 1 (extends diamond_plus.yaml)
|   |- run0.yaml, run0_tc.yaml, run0_shakeout.yaml, run1_shakeout.yaml
|
|- docs/
|   |- stage0/    networking foundations . definitions . methods . research framing
|   |- stage1/    testbed concepts . topology . ground truth . traffic . method
|   |- stage2/    Part A . Run 0 . Run 0-TC . Diamond-plus . Run 1 results
|   |- environment/offline_packages.md
|
|- experiments/runs/              19 artifacts, 374 MB - IMMUTABLE, never edited
```

> `code/run0/` now holds the shared apparatus for every run and is a misnomer. Renaming is deferred to avoid churning working import paths.

### Artifact structure

```
run1_diamond_20260925T085845Z/
|- manifest.yaml + manifest.sha256   fully resolved config, all defaults expanded
|- env.json                          kernel, OVS, Mininet, Python, deps, hardware, git
|- README.md                         what this run was
|- validation.txt / .json            every check, pass/fail, with evidence
|- link_attribution.json             expected vs measured, per link
|- raw/                              IMMUTABLE
   |- pcap/            22 header-only captures (snaplen 96)
   |- counters_100ms/  3,340 samples/interface
   |- probes/          ping RTT series + summary
   |- host_metrics/    CPU/memory
   |- events.jsonl     run_start, warm_up_*, window_*, traffic_*, run_end
   |- offered_load.csv intended demand, tagged warmup/measurement
   |- tc_config.json   kernel qdisc/class read back
   |- capture_stats.json / measurement_window.json / generator_stats.json
   |- logs/
```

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
| 8 | Over-capacity HTB enforcement untested | **OPEN** — will be exercised by rerouting onto c4 |
| 9 | PCAP volume: 292 MB / 5 min → ~28 GB for an 8-hour run | **OPEN** — capture scope needs a deliberate decision |
| 10 | WSL has no outbound TCP (host security software) | **OPEN** — install-time only; offline `.deb` procedure documented |
| 11 | **Literature survey has no citations** | **OPEN and overdue** — Stage 0 §16 is a map of areas, explicitly unverified |

---

## 8. What comes next

1. **Stage 2 Parts B–F** — the derivation pipeline: PCAP → counters → utilization → analysis dataset, built against data whose every number is hand-checkable.
2. **Controlled events** — link failure, capacity change, routing change, recurring regime. Rerouting onto c4 also closes issue #8.
3. **The realistic 5-layer workload** and the compressed diurnal cycle, without which `seasonal-naive` has no period to exploit and half the baseline ladder is untestable.
4. **Stage 2 Part I** — the first MCAR degradation mask.
5. **The literature survey.** Not code, and overdue.

**Explicitly not yet:** GNNs, transformers, drift detectors, adaptation, uncertainty estimation, RL, LLM agents. Stage 0 §18 lists why each is premature.

---

## 9. Environment

Windows 11 host → WSL2 Ubuntu 26.04 "resolute" · kernel 6.18.33.2-microsoft-standard-WSL2 · Python 3.14.4 · Mininet 2.3.0 · tcpdump 4.99.6 / libpcap 1.10.6 · 8 CPUs, 23 GB RAM.

Open vSwitch is **not** installed and not needed — Diamond-plus uses namespace routers, and Run 0's switch is LinuxBridge (`--switch lxbr`, `--controller none`).

Packages were installed offline from Windows-downloaded `.deb` files, because WSL has no outbound TCP on this machine. See [`docs/environment/offline_packages.md`](docs/environment/offline_packages.md).
