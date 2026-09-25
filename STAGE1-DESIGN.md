# Stage 1 — Testbed Design

**Status:** design only. No implementation. Covers Parts 11–14 of the Stage 1 brief; detail lives in `docs/stage1/`.

**The test every decision below was measured against:**

> Does this let me independently manipulate **NETWORK BEHAVIOR** and **OBSERVABILITY** while knowing the underlying ground truth?

Realism is worth exactly as much as it contributes to that.

---

## A. Concepts you need to understand

Ordered by when you will need them. Each links to where it is explained.

**Before you touch a keyboard**

| # | Concept | Why it blocks you | Where |
|---|---|---|---|
| 1 | Testbed vs simulator vs emulator — what each forbids you from studying | Determines whether your findings mean anything | [`01`](docs/stage1/01-testbed-concepts.md) §1 |
| 2 | **Network namespaces** — a process with its own network stack, routing table, and interfaces | This is what a Mininet "host" *is* | [`01`](docs/stage1/01-testbed-concepts.md) §2 |
| 3 | **veth pairs** — the virtual cable; two interfaces, two counters, capturable at either end | This is what a Mininet "link" *is*, and why two-ended monitoring is free | [`01`](docs/stage1/01-testbed-concepts.md) §2 |
| 4 | **Open vSwitch** kernel datapath, standalone vs OpenFlow mode | This is what a Mininet "switch" *is* | [`01`](docs/stage1/01-testbed-concepts.md) §2 |
| 5 | **`tc`: HTB for rate, netem for delay/loss** — and that netem has its own packet limit that drops silently | This is how a link gets a capacity and a delay; defaults will bite you | [`01`](docs/stage1/01-testbed-concepts.md) §2 |
| 6 | **CPU contention produces artifacts that look like congestion *and* like telemetry loss** | The one Mininet limitation that can invalidate this specific project | [`01`](docs/stage1/01-testbed-concepts.md) §2 |
| 7 | **Cumulative counters** — difference two reads to get a rate; a missed poll corrupts two intervals | The entire SNMP missingness model rests on this | [`03`](docs/stage1/03-ground-truth-telemetry-time.md) §5 |
| 8 | **PCAP truncation preserves original length** — snaplen 64 costs you payload, not byte accuracy | Makes full-fidelity ground truth affordable | [`03`](docs/stage1/03-ground-truth-telemetry-time.md) §4 |
| 9 | **The packets → flows → counters ladder is one-directional** | Why ground truth must be captured at the top and why "collect more later" is false | [`03`](docs/stage1/03-ground-truth-telemetry-time.md) §4 |
| 10 | **Open-loop (UDP) vs closed-loop (TCP): with TCP you do not know the demand** | Determines whether you have ground truth about *behavior* at all | [`04`](docs/stage1/04-traffic-and-events.md) §7 |

**While building**

| # | Concept | Where |
|---|---|---|
| 11 | Linux L3 routing in a namespace: `ip_forward`, one subnet per link, explicit `ip route` | [`02`](docs/stage1/02-topology-design.md) §routing |
| 12 | Why ECMP is disabled in V1 (hash-selected paths are not controlled paths) | [`02`](docs/stage1/02-topology-design.md) Candidate 3 |
| 13 | `tcpdump` kernel drops, and cross-validating PCAP against kernel counters | [`03`](docs/stage1/03-ground-truth-telemetry-time.md) §4 |
| 14 | Bin boundary discipline: store `t_start` **and** `t_end`, never one timestamp plus a convention | [`03`](docs/stage1/03-ground-truth-telemetry-time.md) §6 |
| 15 | Utilization = bytes ÷ (capacity × Δ), and **capacity is time-varying** | [`03`](docs/stage1/03-ground-truth-telemetry-time.md) §5 |
| 16 | ON/OFF heavy-tailed sources → bursty aggregate traffic; Poisson is too smooth to be realistic | [`04`](docs/stage1/04-traffic-and-events.md) §7 |
| 17 | Independent / dependent / control variables, and the single-factor cells | [`05`](docs/stage1/05-experimental-method.md) §9 |
| 18 | Statistical (not bit-for-bit) reproducibility, and measuring the run-to-run noise floor | [`05`](docs/stage1/05-experimental-method.md) §10 |

---

## B. Testbed design

### Topology — "Diamond-plus"

Five routers, six monitored core links (12 directed series), five hosts. Full rationale and the two rejected candidates in [`02-topology-design.md`](docs/stage1/02-topology-design.md).

```
                   R2
                 /    \
       h1 ── R1          R4 ── h3
       h2 ──  │ \      /  │ └── h4
              │   R3 ─    │
              │    │      │
              └─  R5  ───┘
                   │
                  h5
```

| Link | Endpoints | Capacity | Delay |
|---|---|---|---|
| `c1` | R1–R2 | 20 Mbps | 10 ms |
| `c2` | R2–R4 | 20 Mbps | 10 ms |
| `c3` | R1–R3 | 20 Mbps | 10 ms |
| `c4` | R3–R4 | **10 Mbps** | 10 ms |
| `c5` | R1–R5 | 20 Mbps | 25 ms |
| `c6` | R5–R4 | 20 Mbps | 25 ms |
| access ×5 | h*→R* | 100 Mbps | 1 ms |

**The three design choices that do the work:**

1. **`c4` is half-capacity.** When `c1` fails and traffic reroutes via R3, it lands on a smaller link — so **a link failure causes congestion on a link that did not fail.** That non-local, spatially structured step is the best single test case in the testbed.
2. **h5 hangs off R3**, which is also transit. `c3`/`c4` therefore carry two processes with different drivers, which is what makes the cross-link correlation matrix non-trivial and gives multivariate models something to beat univariate ones with.
3. **Core links are 20 Mbps, not 1 Gbps.** The target is *utilization*, a ratio — a link at 40% behaves identically at any absolute speed. But 20 Mbps means ~9 GB of PCAP for an 8-hour run instead of ~400 GB, keeps Mininet comfortably inside its fidelity envelope, and largely removes the CPU-contention threat to validity. Same science, ~40× less data.

### Routing — static routes, deliberately

Not OSPF, not OpenFlow. Protocol convergence timing is an *uncontrolled variable*, and you would have to infer when routing changed from telemetry — but inferring change from telemetry is the thing we are evaluating. Using an inferred quantity as a ground-truth label is circular.

Static routes make convergence an **explicit parameter**: script a failure as two logged events, `link down` at `T` and `backup route installed` at `T + Δ_conv`, and sweep `Δ_conv`. This is a case where less realism produces better science; state it rather than apologise for it.

### Ground truth — two tiers

| Tier | Source | Role |
|---|---|---|
| **Primary** | Header-only PCAP (snaplen 64) on every monitored link | Exact byte/packet accounting with exact timestamps; basis for all derived telemetry |
| **Validator** | Kernel interface counters at 100 Hz | Independent check that `tcpdump` did not drop; source of `drops`/`errors` that PCAP cannot see |

The validator is also the realistic telemetry model — the same stream that proves the ground truth honest is the thing we later degrade.

**Non-negotiable checks:** record `tcpdump`'s kernel-drop count per interface; cross-validate `Σ(PCAP original lengths)` against `Δ(kernel tx_bytes)` per interval. If they disagree beyond a calibrated offset, the run is compromised and must be quarantined, not analysed.

### Time

- **Sample counters at 100 ms; treat Δ as a derived parameter.** Cumulative counters aggregate losslessly, so one run supports Δ ∈ {1, 5, 10, 30, 60} s with no re-running. Δ = 10 s is the primary analysis interval; the others are a free sensitivity analysis.
- **Inject a compressed diurnal cycle** (one "day" ≈ 20 min). Without periodic structure, `seasonal-naive` — the baseline everything in Stage 0 is scored against — has nothing to exploit and half the ladder is untestable.
- **Run length ≥ 8 hours** → 2,880 bins per link at Δ=10 s, enough for train/val/test with events in the test window.

---

## C. Recommended tools

| Purpose | Tool | Why | Why not the alternative |
|---|---|---|---|
| Emulation | **Mininet** (+ `LinuxRouter` pattern) | Real kernel, real stacks, real tooling, shared clock, scripted interventions | ns-3 forces you to model telemetry failure rather than observe it; full VMs cost controllability |
| Switching | **Open vSwitch**, standalone mode | Default, kernel datapath, no controller dependency | OpenFlow adds a failure-prone process and non-IP-like semantics |
| Routing | **Static `ip route`** | Deterministic, exactly-timed changes, convergence as a parameter | FRR/OSPF gives uncontrolled convergence timing — a confound, not realism, at this stage |
| Link shaping | **`tc` HTB + netem** via Mininet `TCLink` | Standard; configure burst and netem `limit` explicitly | Defaults drop silently |
| Calibration traffic | **`iperf3`** | One command for exactly-known CBR/bulk; verifies the whole pipeline end to end | Not an experimental generator — no arrival process, no size distributions |
| Experimental traffic | **Custom seeded Python generator** (evaluate D-ITG/MGEN as an alternative) | You need the *intended demand* recorded as ground truth, in your own schema; one seed controls everything | Off-the-shelf generators give realism but not a demand log you control |
| Latency/loss probing | **`ping`** at 1 Hz per path | Independent measurement stream; sanity-checks `netem` | — |
| Capture | **`tcpdump -s 64 -n -w -B <big>`** | Header-only keeps original length; `-n` avoids DNS stalls | — |
| Counters | Read `/sys/class/net/*/statistics/*` from the **root namespace** | Router/switch-side interfaces live there, so one process reads all of them | Entering namespaces per read adds cost and jitter |
| Storage | **Parquet** | Columnar, compressed, typed, fast to re-bin; no database to operate | CSV loses types and is huge; a database is operational overhead with no benefit here |
| Config | **YAML**, resolved and hashed per run | Version-controllable; the resolved manifest is the reproducibility artifact | — |
| Isolation | Container or VM image with a **recorded digest** | Kernel/OVS version changes alter queueing behaviour months later | — |

---

## D. Experimental architecture (Part 11)

```
════════════ ONLINE  (wall clock, once per run, non-reproducible bit-for-bit) ════════════

   manifest.yaml ──┬──► Topology builder ──► Mininet: 5 routers, 5 hosts, 6 core links
      + seeds      │                          static routes, tc HTB + netem
                   │
                   ├──► Traffic generators (seeded)  ──┐
                   │      background / diurnal /       │
                   │      stochastic / elastic / probe │
                   │                                   ▼
                   ├──► Event scheduler  ──────►  PACKET FORWARDING
                   │      traffic | workload |         │
                   │      capacity | failure |         │
                   │      routing | recurring          │
                   │           │                       │
                   │           ▼                       ▼
                   │     events.jsonl            tcpdump ×6 ──► raw/pcap/
                   │     offered_load.parquet    counters@100ms ─► raw/counters/
                   │                             ping@1Hz ──────► raw/probes/
                   └──► env.json                 host CPU@100ms ─► raw/host_metrics.parquet
                                                 drop counts ────► raw/capture_stats.json

                        ┌──────────────────────────────────────────┐
                        │  raw/  is IMMUTABLE from this point on   │
                        └──────────────────────────────────────────┘

════════════ OFFLINE  (deterministic, repeatable, cheap) ════════════

   raw/ ──► Validation ────────────► derived/validation.json
        │     PCAP bytes vs counter deltas
        │     tcpdump drop rate, CPU-suspect bins
        │
        ├──► PCAP → per-link byte/packet series @100ms ──► derived/links_100ms.parquet
        │       └─► re-bin ──► links_dt{1,5,10,30,60}s.parquet     ← Δ is a free parameter
        │
        ├──► PCAP → flow records (5-tuple, timeouts) ───► derived/flows_ipfix.parquet
        │
        ├──► PCAP → cumulative SNMP-style counter model ► derived/counters_snmp_model.parquet
        │
        └──► join with capacity / topology_version / routing_version /
             traffic_regime / event labels  ─────────────►  THE DATASET

                                    │
                                    ▼
   ┌──── mask_seed (separate namespace) ────┐
   │  Degradation generator                  │
   │   MCAR / MAR / MNAR × rate              │──► observability/<regime>/…
   │   missing | sampled | delayed |         │      masked inputs + mask + config
   │   noisy | corrupted                     │      (ground-truth target UNTOUCHED)
   └─────────────────────────────────────────┘
```

**The boundary is the point.** Ground-truth generation finishes before degradation begins, so the two cannot confound each other. Degrading telemetry *during* a run would perturb the network itself — a dead collector frees CPU, which changes traffic timing — and the treatment would contaminate the measurement.

**Consequence:** one 8-hour run yields unlimited observability regimes for seconds of CPU each. Stage 0's entire missingness factorial costs **one** emulator run.

---

## E. Implementation plan

No code here — this is the order of work and the check that closes each step. Do not start a step before the previous one's check passes.

| # | Step | Exit check |
|---|---|---|
| **1** | **Dumbbell fixture** (2 switches, 6 hosts, one 20 Mbps bottleneck). Throwaway. | `iperf3` CBR UDP at a known rate; PCAP-derived bytes, counter-derived bytes, and computed utilization all agree within 0.5%. **Debug the plumbing here, not on the real topology.** |
| **2** | **Diamond-plus topology + static routes. No traffic.** | Every host reaches every host; `traceroute` shows the intended path for each prefix; `tc` settings verified by `iperf3` (measured capacity ≈ configured) and `ping` (measured RTT ≈ 2× configured delay). |
| **3** | **Capture harness** — `tcpdump` ×6, counter sampler at 100 Hz, ping probes, host metrics, unified event logger. | A 5-minute run under `iperf3` load produces all raw artifacts; drop count = 0; PCAP-vs-counter agreement within the calibrated offset. |
| **4** | **Traffic generator** — five layers, seeded, with `offered_load.parquet` written each interval. | Same seed twice → intended-demand logs identical; realized traffic statistically similar. Measured utilization tracks intended demand on uncongested links. |
| **5** | **Derivation pipeline** — PCAP → links@100ms → re-binned Δ; PCAP → flows; PCAP → SNMP counter model; join to dataset. | Delete `derived/`, regenerate, get **byte-identical** files. Automate this check. Re-binning consistency: Σ(1 s bins) = 10 s bin, exactly. |
| **6** | **Event harness** — the six events from [`04`](docs/stage1/04-traffic-and-events.md), each with a pre-written `expected_effect`. | Each event, run in isolation in a 30-min pilot, produces the predicted telemetry signature, at the logged timestamp, within one bin. |
| **7** | **Degradation mask generator** — MCAR/MAR/MNAR × rate × {missing, sampled, delayed, noisy, corrupted}. Cumulative-counter semantics, so a missed poll corrupts two intervals. | Same mask seed → identical mask. Measured missingness rate matches the requested rate. MNAR masks demonstrably correlate with true utilization. Ground-truth target column is bit-identical across all regimes. |
| **8** | **Reference runs** — the null run (8 h, no events) plus one run per event type, 3 seeds each; then 5 repeats of one identical config. | All pass validation thresholds. **Run-to-run noise floor measured and written down.** |
| **9** | **Dataset characterisation** — the numbers Stage 2 depends on. | Persistence and seasonal-naive MAE are non-trivial; autocorrelation and seasonal structure present; **cross-link correlation matrix computed** (this decides whether Stage 0's SRQ4 is worth asking at all). |

**Step 1 and Step 2 look trivial and are where the time actually goes.** A subnet typo produces a topology that mostly works, which is worse than one that does not work at all.

---

## F. Stage 1 success criteria

Stage 1 is complete when every box below is demonstrable, not asserted.

**Testbed**
- [ ] Topology starts from `manifest.yaml` reproducibly; teardown is clean (no leaked namespaces or veths between runs)
- [ ] All host pairs reachable; `traceroute` matches intended paths for every prefix
- [ ] Measured capacity per link ≈ configured (within 5%); measured RTT ≈ configured
- [ ] `netem` `limit` and HTB `burst` set explicitly, not left at defaults

**Traffic**
- [ ] Controlled TCP and UDP traffic generated on schedule
- [ ] Same seed → identical intended-demand log
- [ ] Intended demand recorded per interval as ground truth, separate from measured throughput
- [ ] Compressed diurnal cycle visible in the data; ≥20 full periods per run

**Events**
- [ ] All six event types trigger on schedule: traffic change, workload mix, capacity change, link failure (carrier **and** black-hole), routing change, recurring regime
- [ ] Each produces its pre-written predicted telemetry signature, within one bin of its logged timestamp
- [ ] A null run with zero events exists and passes validation

**Ground truth**
- [ ] PCAP captured on all six core links, header-only, with `original length` preserved
- [ ] `tcpdump` kernel-drop rate < 0.1% on every interface
- [ ] PCAP bytes vs kernel counter deltas agree within 0.5% (after calibrating the expected header offset)
- [ ] Event log timestamps on the same clock as packet timestamps
- [ ] Host CPU recorded; `ground_truth_suspect` bins < 1% of the run
- [ ] **Run-to-run noise floor measured** across 5 repeats of one configuration

**Telemetry**
- [ ] Interface counters derived offline with cumulative semantics (a missed poll corrupts two intervals)
- [ ] Flow records derived offline with documented active/inactive timeouts
- [ ] Δ re-binning is exactly consistent across {1, 5, 10, 30, 60} s
- [ ] Degradation masks reproducible from `mask_seed`; requested rate ≈ achieved rate; MNAR masks correlate with true utilization
- [ ] Ground-truth target identical across every observability regime

**Reproducibility**
- [ ] `derived/` and `observability/` regenerate byte-identically after deletion — automated check
- [ ] `env.json` records kernel, OVS, Mininet, Python, deps, hardware, git commit
- [ ] Failed runs quarantined, not deleted; failure rate known

**Dataset characterisation**
- [ ] Persistence MAE and seasonal-naive MAE computed — **neither ≈ 0 nor ≈ signal σ**
- [ ] Lag-1 and seasonal autocorrelation reported
- [ ] **Cross-link correlation matrix computed and inspected**

### Dataset schema

One row per (link, time bin). Your draft with the gaps filled:

```
── identity & provenance ──────────────────────────────────────
run_id                 str
link_id                str        "c1"…"c6", "a1"…"a5"
src_node, dst_node     str
direction              str        "fwd" | "rev"  (one row each; 12 core series)

── time (half-open interval, stored explicitly) ───────────────
t_start, t_end         float      run-relative seconds
t_start_utc            timestamp
bin_index              int
delta_s                float      the Δ this file was binned at

── ground truth (from PCAP — NEVER degraded) ──────────────────
bytes_true             int
packets_true           int
capacity_bps           float      ← TIME-VARYING. Event C changes it.
utilization_true       float      bytes_true × 8 / (capacity_bps × delta_s)

── telemetry-model inputs (degraded downstream) ───────────────
bytes_obs              int        may be NaN
utilization_obs        float      may be NaN
counter_cumulative     int        the SNMP-style raw value
poll_t                 float      ACTUAL read time, not nominal
poll_missing           bool
poll_gap_s             float      >delta_s when a poll was lost

── composition (from derived flow records) ────────────────────
flow_count             int        active in this bin
new_flows              int
tcp_bytes, udp_bytes   int
mean_packet_size       float

── link health ────────────────────────────────────────────────
drops, errors          int        from counters; PCAP cannot see egress drops
rtt_p50, rtt_p95       float      from ping probes on paths using this link
link_up                bool

── context / structure ────────────────────────────────────────
topology_version       int
routing_version        int
path_role              str        "primary" | "secondary" | "tertiary" | "access"

── labels ─────────────────────────────────────────────────────
traffic_regime         str        "baseline" | "surge" | "udp_heavy" | "backup" …
event_id               str|null   the intervention active/most recent
time_since_event_s     float
offered_load_bps       float      INTENDED demand (open-loop layers only)

── validity ───────────────────────────────────────────────────
ground_truth_suspect   bool       CPU saturated, or capture drops in this bin
capture_drop_rate      float
```

**Four columns that are easy to omit and expensive to add later:**
- `capacity_bps` per bin — without it, Event C reads as a phantom 2× traffic surge
- `poll_t` (actual, not nominal) — dividing by the nominal interval is a load-correlated bias, not noise
- `offered_load_bps` — the only ground truth you have about *demand* as opposed to *outcome*
- `ground_truth_suspect` — converts an invisible CPU confound into a filterable column

---

## Part 12 — What we should NOT build in Stage 1

| Not yet | Why it is premature |
|---|---|
| **GNN** | You have not computed the cross-link correlation matrix. If correlations are near zero there is no spatial structure to exploit and the model is unjustifiable. Stage 0 H4 makes graph value *conditional*; Step 9 is what tests the condition. |
| **Transformer / LSTM / GRU** | Nothing to compare them against. Without persistence and seasonal-naive numbers from real data, any result is uninterpretable. |
| **Drift detector** | Detection delay is measured relative to a labelled event and a stable error baseline. You have neither until Steps 6 and 9 pass. |
| **Adaptive model** | Nothing to adapt. And "adaptive beats static" requires a matched-compute periodic-retraining baseline that does not exist yet. |
| **Uncertainty model** | Calibration is measured against ground truth under treatment. The treatment generator is Step 7. |
| **RL / autonomous routing** | Closing the loop adds a control problem, a safety problem, and an evaluation problem, and it changes the data-generating process you are trying to characterise. Explicitly out of scope per Stage 0 §17. |
| **LLM agents** | No defensible connection to the research question. |
| **Network digital twin** | Different goal (high-fidelity whole-network simulation), vastly larger scope, unsettled evaluation standards. |
| **Production monitoring platform** (Prometheus/Grafana/TSDB) | Operational overhead with zero research value. Parquet files and a notebook answer every Stage 1 question. |
| **A real SNMP daemon or IPFIX exporter** | Stage 0 chose offline derivation for reproducibility. Running real exporters reintroduces uncontrolled timing. *One* calibration comparison against a real poller is worthwhile — to tune the realism of your mask generator — but it is not the pipeline. |
| **FRRouting / OSPF** | Uncontrolled convergence timing. Revisit only if convergence dynamics become a research question. |
| **ECMP / multipath** | Hash-selected paths are not controlled paths. Adds variance exactly where control is most needed. |
| **Dashboards, web UI, distributed setup** | This is an experiment, not a product. |

---

## Where this sits

Stage 0 defined the question. Stage 1 builds the instrument. **Stage 1 produces no ML results and should not** — its output is a validated, reproducible dataset generator plus the two numbers (persistence/seasonal-naive error, and the cross-link correlation matrix) that determine whether Stage 2's questions are worth asking.

Next after this: implementation, step by step, starting with the dumbbell fixture.
