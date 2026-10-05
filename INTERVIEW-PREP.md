# Interview Preparation — Adaptive Network Intelligence

Everything you need to defend this project in an interview. Every answer here is **true to what was actually built** — no embellishment. If you don't know something, the honest answer is always better than a guess, and this project gives you plenty of real material.

**The single most important framing:** this is a *research apparatus*, deliberately built before any ML. If an interviewer expects "and then I trained a model", the answer is that building a trustworthy instrument first is the point, and you can explain exactly why.

---

## 0. The pitches

### 30 seconds

> Network forecasting models run on telemetry. When telemetry degrades — missed polls, sampling, collector failures — the model's inputs change even if the network itself is perfectly stable. So *observability change looks exactly like behaviour change*, and an adaptive system will retrain in response to its own broken plumbing. I'm building a controlled testbed where I can manipulate network behaviour and telemetry quality **independently**, with exact ground truth, to measure whether those two can be told apart. Right now the instrument is calibrated to within 0.02%; the machine learning comes after.

### 2 minutes

Add, in this order:

1. **Why it's hard.** Forecasting under clean data is solved-ish. Drift detection is mature. Missing-data imputation is mature. The *interaction* is under-examined — and it's where real systems fail.
2. **Why a testbed and not a public dataset.** You can't inject a controlled link failure into a historical trace. I need interventions and ground truth, which only an emulator gives.
3. **The key experimental-design move.** Capture full packet data once as immutable ground truth, then generate every degraded telemetry view *offline* as a seeded, reproducible mask. Ground truth survives degradation, so I can always score against truth even when the model's inputs are 60% missing. And a whole factorial of missingness regimes costs **one** emulator run, not one run per cell.
4. **Where it stands.** Topology verified on three routing profiles, three-flow calibration passing at ≤0.007% per-link error with zero capture drops, and an offline derivation layer (packets → 10 s bins → rate → utilization) validated against a known answer. Calibration reproduced four days later after a reboot.
5. **Why the derivation layer got its own validation.** A second, independently written implementation of the same arithmetic reproduced the original validator's byte totals **exactly** — 234,401,026 against 234,401,026 — once both were given the same measurement window. That is the strongest evidence I have that the numbers are real and not an artifact of one code path.
6. **The first controlled event.** I fail a link mid-run and the traffic reroutes onto a deliberately half-capacity link. Every predicted value came out exactly: the rerouted link goes from 31.26% to **93.78%** utilization, standard deviation zero across thirteen bins, while the flow that was already on it was never touched. That is a non-local change — a link fails and a *different* link congests — which is the case a per-link model cannot see coming.

### If they hand you a whiteboard

Draw this and talk through it:

```
        R2                  c1,c2: 20 Mbps        A: h1->h3  500 pps  via c1,c2
      /    \                c3:    20 Mbps        B: h2->h4  250 pps  via c1,c2
    R1      R4              c4:    10 Mbps  <--   C: h5->h3  375 pps  via c4
      \    /                c5,c6: 20 Mbps
        R3
   R1 -- R5 -- R4     h1,h2->R1   h3,h4->R4   h5->R3
```

Then say the two sentences that show you designed it rather than copied it:

- **"c4 is deliberately half capacity, so when c1 fails and traffic reroutes through R3, a link failure congests a link that *didn't* fail."** That's a non-local, spatially structured change — the case where a per-link model should fail and a structure-aware one might not.
- **"h5 hangs off R3, which is also a transit router, so c3 and c4 carry two processes with different drivers."** Without that, every link's load has exactly one explanation and the cross-link correlation matrix is degenerate — nothing for a multivariate model to exploit.

---

## 1. Networking fundamentals

### What is a network namespace? What is a veth pair?

A **network namespace** partitions the kernel's networking: its own interfaces, routing table, ARP table, firewall rules, socket space. Two processes in different namespaces see completely separate networks on one kernel. A Mininet "host" is a shell in its own network namespace — *not* a VM, *not* a container. They share the filesystem, CPUs and clock.

A **veth pair** is the virtual cable: two interfaces created together, where anything transmitted into one end appears at the other. Put one end in h1's namespace and the other in R1's, and you have a link. One Mininet link = one veth pair.

*Follow-up they may ask:* "What does sharing the clock buy you?" — **Timestamps from different interfaces are directly comparable with no NTP, no PTP, no skew correction.** On real hardware, aligning timestamps across devices to millisecond accuracy is its own research project. It's a genuine gift of emulation.

### What are TCLink, HTB and netem?

`TCLink` is Mininet's shaped link. Underneath it attaches Linux queueing disciplines to the veth interfaces:
- **HTB** (Hierarchical Token Bucket) enforces a bandwidth cap — `rate 20Mbit`.
- **netem** adds delay, jitter and loss — `delay 10ms`.

I set `max_queue_size` explicitly because **netem's default packet limit is 1000 and it silently tail-drops** — a default you inherit rather than choose.

### Why is your measured RTT 40 ms when you configured 10 ms?

This is the best single question to be ready for, because it shows you understand the tool rather than trusting it.

**TCLink applies its parameters to *both* interfaces of a link, and netem acts on *egress*.** On `h1 — s1 — h2`, a packet crosses two shaped egress points in each direction. So one-way delay is 2 × 10 = 20 ms and RTT is 4 × 10 = **40 ms**.

I stated that prediction *before* running and measured 40.119 ms. If Mininet had shaped only one interface per link, it would have been ≈20 ms — so the measurement distinguishes the two cases. On Diamond-plus the same arithmetic gives 44 ms for h1→h3 (1+10+10+1, doubled) and I measured 44.083 ms min.

*Why min and not average?* The **first probe of a pair also pays for ARP resolution at every hop**, so `max ≈ 2 × min` and a short average is inflated. Min is the clean propagation figure.

### Why LinuxBridge and not Open vSwitch?

For Run 0 I needed a switch. OVS on WSL2 means loading a kernel datapath module and running `ovs-vswitchd` under systemd — a known friction point, and pointless risk for a smoke test. LinuxBridge is a MAC-learning bridge that needs no controller.

**And more importantly: Diamond-plus has no switches at all.** R1–R5 are routers — namespaces with `ip_forward=1` — with hosts attached directly. So OVS was never needed by this project.

*Gotcha worth mentioning:* the switch name is `lxbr`, not `lb`, and `--controller none` is required, because Mininet's default controller lookup searches for a binary that ships with OVS.

### Why static routes instead of OSPF?

This looks like the less serious choice. It isn't.

**Protocol convergence timing is an uncontrolled variable.** With OSPF, a link failure produces a reroute at some time determined by hello intervals, dead timers and SPF hold-downs. I wouldn't *know* when routing changed — I'd have to infer it from telemetry. But **inferring change from telemetry is exactly the thing this project evaluates**, so using an inferred quantity as a ground-truth label would be circular.

Static routes also make convergence delay an *explicit experimental parameter*: I script a failure as two logged events, `link down` at T and `backup installed` at T+Δ, and sweep Δ. A real IGP would give me whatever its timers happened to produce.

*This is a case where less realism produces better science* — say that, and say you'd move to FRRouting if convergence dynamics ever became the research question.

### Why did you disable ECMP?

**Hash-selected paths are not controlled paths.** ECMP assigns flows to paths by hashing the 5-tuple; the hash is opaque, varies by kernel version, and changes when an ephemeral port changes. I couldn't say "at time T I moved traffic from path A to B" if I never chose the path. It also inflates run-to-run variance. I install exactly one routing profile at a time for the same reason.

### Explain your addressing scheme.

Core links are point-to-point `/30`s: `10.100.<link>.0/30`, router_a always `.1`, router_b always `.2`. Each host gets its **own `/24`** so no router ever holds two interfaces in the same subnet — host N is `10.0.N.1`, gateway `10.0.N.254`.

*Why not one /24 per router?* h1 and h2 both attach to R1 over separate veth pairs. If both were in one subnet, R1 would have two interfaces in the same subnet, which needs bridging or proxy ARP. Separate /24s keep it clean and explicit at the cost of longer routing tables — a good trade when explicitness is the goal.

### Packet vs flow vs counter telemetry — what's lost at each step?

**Packets → flows** destroys: intra-flow timing (a flow reported as "4 MB over 10 s" might have been smooth or a single 50 ms burst — *the record cannot tell you which*), the packet size distribution, ordering and retransmissions.

**Flows → counters** destroys: attribution entirely. You know 8.4 MB crossed the link; you know nothing about its composition. One elephant and a thousand mice look identical.

**The direction is absolute.** You can always compute counters from packets; you can never recover flows from counters. That's why ground truth must be captured at the top of the ladder, and why "we'll collect more telemetry later" is false.

### What's the difference between throughput, goodput, bandwidth and utilization?

- **Bandwidth/capacity** — the maximum rate. A static property.
- **Throughput** — bytes actually delivered per unit time. An *achieved* rate.
- **Goodput** — useful application bytes, excluding retransmissions and headers.
- **Utilization** — `bytes / (capacity × interval)`, dimensionless, in [0,1].

### What is MCAR / MAR / MNAR and why do you care?

- **MCAR** — missingness independent of everything. Benign; mean-imputation is unbiased.
- **MAR** — depends on *observed* variables. Recoverable by conditioning.
- **MNAR** — depends on the *unobserved value itself*. **The collector falls behind and drops polls precisely when the network is busiest, so the samples you lose are systematically the high ones.** Not fixable by imputation in general, and the bias is invisible from inside the data.

**Why it matters here:** most simulated missingness in the literature is MCAR because it's trivial to implement. Real missingness correlates with load. My testbed can make drop probability an explicit function of true utilization, so I can test whether methods that look robust under MCAR degrade sharply under MNAR at the same rate. That's cheap for me and, I believe, under-examined.

---

## 2. Measurement and ground truth

### What is "ground truth" here, and why can't you just use the monitoring system?

Ground truth is the record of what actually happened on the wire, obtained **independently of the telemetry mechanism under study**.

If you define ground truth as "what the monitoring system reported", then when you degrade the monitoring system you have no fixed reference. Concretely: apply 40% missingness, impute, forecast, and score against *observed* targets — at 40% missingness you only score the bins you happened to observe, and under MNAR those are the low-load, easy ones. **Your error would improve as missingness got worse.** You'd publish a robustness result with the sign flipped.

### Why is snaplen 96 enough? Doesn't truncating lose bytes?

No — and this is a nice detail to have ready. **A pcap record stores both the captured length and the *original* length.** So truncating the payload costs you the payload, not the byte accounting. 96 bytes keeps the Ethernet, IP and TCP/UDP headers — everything needed for the 5-tuple, sizes and protocol. That's what makes header-only capture viable as ground truth at all.

### How do you know tcpdump didn't miss packets?

Two ways, and I do both.

1. **tcpdump reports its own kernel-drop count on exit.** I record it per interface; it's the fidelity metric for the ground truth and I treat >0.1% as a run rejection. Run 1 had **zero drops on all 22 interfaces.**
2. **Cross-validate against kernel interface counters.** The counter is incremented by the forwarding path and is unaffected by whether tcpdump kept up. So `Σ(pcap original lengths)` should equal `Δ(counter bytes)`. If they disagree, tcpdump dropped packets.

### Why read `/proc/<pid>/net/dev` instead of `/sys/class/net/`?

**Namespace interfaces don't appear in root's `/sys/class/net/`.** `h1-eth0` lives inside h1's namespace. Reading `/proc/<pid>/net/dev` for that namespace's PID gives its counters as a plain file read — no shell round-trip per sample. At 100 ms × 22 interfaces that difference is decisive. It also matters beyond Run 0: in Diamond-plus *every* monitored interface is in a namespace.

### Why record cumulative counters raw instead of rates?

Because that's what real SNMP counters are, and it reproduces the failure mode that matters: **a missed poll corrupts two intervals, not one.** If you poll at t=10, 20, 30 and lose t=20, you don't lose one interval — you get a single 20-second delta. Generating rates directly would quietly erase the most characteristic property of real SNMP missingness and make my missingness model easier than reality in exactly the wrong direction.

### Why actual timestamps rather than nominal `k × 0.1 s`?

Because the jitter is real and measurable — 0.019 to 0.181 s under 22-interface load. Dividing by the nominal interval would introduce an error that **correlates with system load, and therefore with traffic**. That's bias, not noise.

### Why must capacity be metadata rather than inferred?

Because utilization = rate ÷ capacity, and inferring capacity from observed throughput makes it circular. There's also a sharp experimental reason: one of my planned events *halves a link's capacity*. Raw bytes barely change, but utilization doubles because the denominator changed. **If the pipeline doesn't know capacity changed, a model reading only utilization sees a 100% traffic surge that never happened.** That's an observability failure producing a phantom behaviour change — the project's central question in one scripted event.

### Explain warm-up, measurement window and quiet period.

Three distinct things, often confused:

- **Warm-up (30 s)** — traffic genuinely flows but is *outside* the window. Not a post-hoc discard. It lets ARP caches, route caches, qdisc token buckets and generator pacing settle. It bounds the window's **start**.
- **Quiet period (1 s)** — traffic has stopped but capture and counters still run, so the link drains and no packet is in flight across the boundary. It bounds the window's **end**.
- **Stop order** — traffic → probes → **captures** → counters → host metrics. Captures must stop *before* the sampler.

Verified from timestamps, not config: 45,000 packets generated, 29,972 in-window, **15,028 excluded** against 15,000 expected.

---

## 3. Research framing (the ML side)

### What's your research question, precisely?

> Under controlled degradation of telemetry and controlled changes in network behaviour, can a forecasting system reliably distinguish a change in the network's behaviour from a change in its own observability — and does acting on that distinction yield better short-horizon link-utilization forecasts than observability-agnostic adaptation **at equal computational budget**?

**Point out that it can be answered *no*.** That's deliberate. My original phrasing was "how can we build a system that…", which is an engineering goal with no wrong answer.

### Why not just train a GNN? / Why no ML yet?

Several honest reasons, and this is a question you should *welcome*:

1. **Naive baselines are brutally strong in time-series forecasting.** Network traffic is highly autocorrelated and diurnal. `ŷ(t+1) = y(t)` is a formidable one-step competitor, and seasonal-naive often beats published deep-learning results. Start with a GNN and you get a number with nothing to compare it to.
2. **The research question is comparative.** I'm not asking "how low can MAE go" — I'm asking *how different model families degrade under missingness and drift*. That's meaningless without the simple families. **The baselines aren't a warm-up; they're half the result.**
3. **Simple models may win under exactly these conditions.** A Kalman filter handles missing observations natively — it skips the update and propagates uncertainty. A plausible headline finding is "beyond ~40% MNAR missingness, a linear state-space model beats a GRU." You only get that by building both.
4. **Scale.** My testbed has 6 core links. GNNs earn their keep on large graphs with shared structure and inductive transfer. On 12 directed series you can hand a flat model every neighbour's lags as columns and it has *the same information*.

### When *would* a graph model be justified?

Three conditions, and I wrote them as a falsifiable hypothesis: (a) measurable spatial correlation exists, (b) a flat model given neighbour features *can't* capture it, or (c) you need inductive transfer to topologies unseen in training. Condition (c) is the strongest argument here, because topology change is one of my planned perturbations — a flat model has a fixed input width and literally cannot accept a new node.

I also hypothesised that a graph model may be **worse** than a flat one when the assumed topology is *wrong* — which is one of my own conditions, since partial topology information is a form of incomplete observability.

### What is concept drift, and how is it different from covariate shift?

- **Covariate shift:** P(X) changes, P(Y|X) stays the same. *Your model is still correct; it's being asked about a region it saw less often.*
- **Concept drift:** P(Y|X) changes. *Your model is now wrong.*

Operationally decisive: covariate shift may need more data; concept drift needs a new model. Detectors that only watch P(X) can't tell them apart and will fire on harmless shift.

**And: seasonality is NOT drift.** A diurnal cycle is predictable non-stationarity. A detector that fires on every evening peak is broken.

*Best example from my design:* swap TCP-heavy to UDP-heavy traffic while **holding total offered bytes constant**. P(X) barely moves — utilization looks the same — but the relationship between utilization and loss changes completely, because UDP doesn't back off. Nearly pure concept drift with almost no covariate shift.

### Why MAE and not MAPE?

**MAPE degenerates here.** Link utilization approaches zero at night and during idle periods, so percentage error explodes or divides by zero. It would make night-time results meaningless and averages garbage. I use MAE and RMSE for absolute error, and **MASE / skill-vs-seasonal-naive** as the scale-free headline — raw MAE isn't comparable across links, missingness levels or time periods.

### How would you evaluate a drift detector?

Never on detection delay alone — that's trivially gamed by lowering the threshold. You need:

- **Detection delay at a matched false-alarm rate** (calibrate thresholds to a common ARL₀ on stationary data first). A detector is a *family* of operating points, not a point — so it's a delay-vs-false-alarm curve, like an ROC.
- **False alarms per stationary hour**, and missed detections.
- **And the one that actually matters:** the downstream forecast error of the adaptation policy each detector drives. A detector with beautiful curves that triggers unhelpful retraining is useless.

### What's the trap in claiming "adaptive beats static"?

It's nearly tautological, and most papers that claim it are comparing against *no* adaptation. **The honest comparison is against periodic retraining at equal total compute.** If drift-triggered retraining uses 12 retrains and blind periodic uses 12 retrains and they tie, the detector added nothing — and you should say so.

### What's your actual expected contribution?

**Empirical and methodological, not architectural** — and say that plainly rather than overclaiming:

- A reproducible benchmark where observability degradation and behavioural drift are *independently manipulable* over a single immutable ground-truth capture.
- A factorial characterisation of how model families degrade across missingness-rate × mechanism × drift-type, including **breakdown and crossover points**.
- Direct measurement of the masquerade effect.

**Do not claim novelty** — the literature survey isn't done, and you should say so if asked. A rigorous benchmark that changes what people believe is worth more than a marginal architecture nobody reproduces.

---

## 4. War stories — the bugs

These are your best material. Interviewers ask "tell me about a hard bug" and most candidates have nothing specific. You have nine, each illustrating a different lesson. If you only remember two, make them **(f)** and **(h)** — breaking a passing measurement with your own instrumentation, and a validation suite that passed a corrupted artifact because two of its checks could not detect what they appeared to check.

### (a) The instrument was broken, not the network

Diamond-plus topology validation failed with `h1 -> h3` — the path walk wasn't hopping through routers. **The routing was correct all along.** `iproute2` colourises its output when it thinks it has a terminal, and Mininet's `node.cmd()` gives it one. So `raw.split()` produced `'\x1b[0mvia'` instead of `'via'`, and my next-hop branch never matched. Fixed by stripping ANSI at the boundary.

**Lesson:** the validation step earned its keep by catching a broken *instrument*, not a broken network. When a measurement disagrees with expectation, the measuring tool is a suspect too.

### (b) Two wrong hypotheses, overturned by data

Run 1 showed PCAP exceeding counters by exactly 1042 bytes — one packet — on one interface.

- **Hypothesis 1: window boundary race.** Refuted — the last packet was 1.9 *seconds* before the window end, and the offset survived moving either boundary.
- **Hypothesis 2: a packet captured but never counted.** Refuted — over the whole capture the two agreed *exactly*, with zero drops and errors.
- **Actual mechanism**, found by instrumenting the cumulative difference at every sample: it **oscillates between 0, −1042 and −2084 throughout the run and returns to exactly 0.** The kernel counter increment and the libpcap timestamp aren't atomic with respect to each other. At 750 pps a packet crosses every 1.33 ms, so 0–2 packets always sit between "counted" and "captured". Whether a window boundary lands on zero skew is luck.

**Lesson:** I was wrong twice and the data corrected me both times. Also — the earlier byte-exact result wasn't skill, it was 4 interfaces at a lower rate.

*Be ready for the follow-up:* "So did you just loosen the threshold to pass?" **No** — the hard gate stayed at the project's pre-existing 0.5% rule (worst observed 0.00006%). I *removed* an extra byte-exact gate I'd added myself, which over-specified beyond what two non-atomic observers can guarantee, and *added* a new bound on skew in packets. Removing an unjustified gate and documenting the mechanism is different from relaxing a real one.

### (c) The 196-byte offset, identical on four interfaces

Systematic, not noise. The first in-window counter sample landed 99.6 ms after the window opened — just under one sampling interval — while the pcap window began at the nominal boundary. That sliver held exactly **2 × 98-byte ICMP packets**. Fixed by aligning the pcap window to *actual counter-sample timestamps*, and I **verified the fix against already-recorded data before implementing it**: 196 → 0 on all four interfaces.

**Lesson:** a discrepancy identical across independent interfaces is systematic, and systematic means findable.

### (d) Ordering bugs you can't see without asking

- **tcpdump exited 1 on all 17 router interfaces** — `CaptureManager` was handed `net.hosts`, which on Diamond-plus contains only the 5 hosts. Router interfaces fell through to a root-namespace subprocess where `R1-c1` doesn't exist.
- **A phantom residual process** — `pgrep -c -f 'mininet:'` reported 1 after a clean teardown. It was matching the `sh -c` wrapper running the check itself. Fixed with the bracket trick `[m]ininet:`.
- **The sink never wrote its stats** — SIGTERM'd at teardown with no handler.

**Lesson (and the real one):** every one of these was caught by a 10–25 second shakeout run before a 5-minute or 8-hour run. *You cannot debug a measurement pipeline against unknown data* — that principle is why Run 0 exists at all.

### (e) The same ANSI escape bug, a second time

Building the warm-up link-identification sweep, `ping` reported **0% loss on all 12 links** while every peer MAC came back `None`. Same root cause as (a): `iproute2` colourises, so `lladdr\s+<mac>` never matched because an escape sequence sat between them.

**Lesson:** a bug class I had already found and fixed in one place came back in another, because I fixed the *instance* and not the *category*. The honest version of this answer is that I should have wrapped every `iproute2` call at a single boundary the first time. Both sites now strip ANSI, and that is the kind of fix that should have been made once.

### (f) The fix corrupted the run it was meant to fix

The derivation layer needs to know which *direction* a captured frame travelled. `tcpdump` on `R1-c1` sees both, so direction comes from matching the source MAC to the capturing interface — and that binding is learned from ARP. In Run 1 it worked on c1/c2/c4 because workload crossed them, and failed on c3/c5/c6 which carried no ARP at all: **6 of 12 directed links underivable.**

So I added a warm-up sweep that pings every core link after flushing its neighbour entry, guaranteeing ARP inside the capture. Three failures followed, in order:

1. **Sequentially it took 12.5 s against a 5 s warm-up**, delaying the measurement window and putting every per-link rate ~50% low.
2. **Parallelised to 0.33 s, the shakeout *still* failed at 2.3%** where the same config passed at 0.409% without the sweep. The pre-change artifact settled it: flow A had 166 more packets excluded than baseline, and 166 packets at 500 pps is 0.33 s — exactly the sweep duration. Cause: flushing neighbour entries **out from under flows that were already running** stalled forwarding while ARP re-resolved.
3. Fixed by moving the sweep to *before* traffic starts. Nothing to stall, and caches are warm before the first workload packet.

**Lesson:** I broke a passing measurement while adding instrumentation to it, and the thing that caught it was having a **pre-change artifact from the same config** to diff against. Not reasoning — a baseline. That is the argument for keeping immutable run artifacts in the first place.

### (g) A latent bias the sweep exposed

Chasing (f) turned up something that had nothing to do with it. Phase deadlines were computed from `t0 + 0.5 s` — a *nominal guess* at when the traffic generators start. Any growth in setup time silently shortened warm-up and moved the window boundary. The sweep just made the error big enough to notice.

Anchoring the deadlines to **measured** sender start made the shakeout more accurate than it had ever been: **0.089% against a 0.409% pre-existing baseline.**

**Lesson:** the bias was there through Run 0, Run 0-TC and three passing Run 1s. It passed every gate because nothing had stressed the assumption. A validation suite only tests the failure modes you thought of — and an unrelated change is one of the better ways to find the ones you didn't.

### (h) A validation suite that passed a corrupted artifact

The first attempt at Run 2 produced a measurement window of **10,016 seconds containing 303 seconds of traffic**, and *every check in the suite passed it*.

The host had suspended mid-run. `CLOCK_MONOTONIC` froze; `CLOCK_REALTIME` kept time and jumped +9505 s on resume. Packet timestamps come from realtime, so binning produced ~970 phantom empty bins that diluted the post-event mean from 0.9378 to 0.0121.

Why nothing caught it is the interesting part. "Measurement window recorded" only asserts `close > open`. "Counter timestamps monotonic" tests `t_run_s` — which is monotonic *by construction*, so it is structurally incapable of detecting a realtime step. Two checks that looked like clock checks and were not.

Fixed by recording both clocks with an explicit `clock_skew_s`, and detecting divergence two redundant ways — one reading that field, one independently scanning the counter series. The second path is what caught it, because the artifact predated the field.

**Lesson, and say this one out loud:** I did not repair the timestamps. libpcap timestamps cannot be un-stepped, so a run whose clock moved is not a measurement. The right response was to make it *detectably invalid* and discard it. Knowing which failures are unfixable is part of the job.

### (i) The same mistake, a third time

Warm-up exclusion came up short by an identical **2.77 s** across all three flows. Identical across flows means a shared origin, not per-flow behaviour. Host CPU had peaked at 37.5% against 3.9% on a quiet run, and under that contention the generators took 2.77 s to emit their first packet — while the phase origin was stamped the instant `start_sender()` *returned*.

The lineage is the embarrassing part and the useful part:

```
t0 + 0.5 s              a nominal guess at sender start
start_sender() returned a proxy for sender start
tx_packets moves        the thing itself
```

Each version looked correct until something stressed it. The first was exposed by adding a sweep, the second by a busy machine.

**Lesson:** "anchor to the measured thing, not to a proxy for it" is a principle I had already learned once in this project and still applied incompletely. Afterwards warm-up exclusion came out at **2500/2500** — exact, and better than every earlier run, which had been quietly absorbing tens of milliseconds of the same error the whole time.

---

## 4b. Stage 2 Part B — the derivation layer

Expect "what do you actually *do* with the captures?" This is the answer.

```
PCAP -> per-packet records -> 10 s bins -> rate -> utilization
          (orig_len)      (egress only)      x8/Δ    ÷ capacity (from config)
                                 |
      kernel counters -----------+-> independent cross-check, NOT the source
```

Five points worth having ready:

**Byte accounting uses `orig_len`, not captured length.** At snaplen 96 those differ by an order of magnitude. `orig_len` is the true on-wire size, which is exactly why header-only capture is viable as ground truth.

**Direction is derived, not assumed.** A per-interface byte total is bidirectional and therefore not a directed measurement. Each direction comes from its **egress** interface only, which makes the PCAP figure and the kernel's `tx_bytes` describe the same quantity so the cross-check compares like with like.

**Capacity comes from configuration and is carried in the output.** Inferring it from throughput would make utilization circular. Storing only the ratio would make a later capacity change indistinguishable from a traffic change — and changing capacity is a planned experiment.

**Counters are the cross-check, never the source.** Two independent observers disagreeing is information; one observer agreeing with itself is not.

**The result:** across all 30 complete 10 s bins on c1, c2 and c4, workload utilization is exactly `0.31260000`, standard deviation **0**. PCAP and counters agreed **byte-exactly in 30/30 bins**, summed difference 0 B.

*The reconciliation is the part to lead with.* My independent numbers differed from the original validator by 0.0293%. Not a bug — two different window definitions, both defensible: mine uses the declared window, the validator narrows to the first and last in-window *counter sample*. Re-deriving over the validator's own window reproduced its byte totals **exactly, 0.0000% on all three links**. Two independently written implementations agreeing to the byte is much stronger evidence than either one passing its own test.

*If they ask about the guess I deleted:* when ARP was absent, my first version picked whichever candidate MAC's packet count best matched the kernel's `tx_packets`. On silent links it "resolved" **both ends of c3 to the same MAC** — physically impossible. I deleted the fallback rather than tuning it. Those directions now report `direction_unresolved` with empty PCAP columns; the counter columns stay populated, because `tx_bytes` is directional by construction. **Explicitly missing beats confidently wrong**, and that is the whole thesis of a project about degraded observability.

---

## 4c. Run 2 — the controlled event

The headline experiment. Have these numbers cold.

**What I did.** Took the calibrated three-flow workload and changed exactly one thing: c1 fails at t = 153.7 s. A and B lose their path, reroute `R1→R3→R4`, and land on the 10 Mbps c4 that already carries C.

| Link | Pre | Post | Predicted |
|---|---:|---:|---:|
| c1, c2 | 0.312600 | 0.000000 | 0 |
| c3 | 0.000000 | 0.312600 | 0.3126 |
| **c4** | 0.312600 | **0.937800** | **0.9378** |

Standard deviation **zero** across 14 pre and 13 post complete bins. Events fired within **0.17 ms** of schedule.

**Why failure and routing change are two events, not one.** Taking c1 down withdraws the connected `/30`, so R1's static route stops resolving and A/B blackhole at the ingress router until `alt_r3` is installed. I made that gap an explicit configured `convergence_delay_s` rather than whatever the code happened to take — measured 1.999978 s — so the outage is a controlled quantity. It cost exactly 1005 and 503 packets, which is 2 s of each flow's rate.

**The detail that proves the timing.** Bin 15 spans 150–160 s with the failure at 153.7 s, so c1 carried traffic for 3.7 s of it. Predicted 0.37 × 0.3126 = **0.115662**; measured **0.115662**. Six decimal places, from a completely independent path — the event label from the scheduler, the utilization from captured packets.

**The result most likely to catch you out.** At 93.78% utilization, RTT rose by **0.106 ms** and there was **zero** congestion loss.

If you present that as "congestion appeared", an interviewer who knows queueing theory will stop you. The correct reading is the opposite: queue growth at high utilization is a property of **burstiness**, not of utilization alone. Three CBR flows arrive almost periodically — close to D/D/1, where the queue stays near empty even at 94%. A real network at 94% with bursty arrivals would look nothing like this. The honest sentence is *"my workload is deliberately unrealistic, and this result is a property of that, not a finding about networks."*

The minimum RTT was **44.100 ms before and after**, which is the clean part: both paths cross two 10 ms core links, so nominal delay is identical and any change is queueing by construction. That separation was designed in, not discovered.

**Ground truth is a label, not an observation.** `ground_truth_events.json` records what we *caused*. A change detector will later be scored against it, and a label inferred from the same telemetry the detector reads would be circular reasoning dressed as evaluation.

---

## 4d. Stage 3 — auditing my own apparatus

Three stories from reading all 7,173 lines after the pilot passed. The common thread is
that none of these would have been caught by making an existing check stricter.

### War story 10 — "PASS 27/27" did not mean what it sounded like

The Stage 3 pilot passed every check its validator had. Auditing the validator afterwards
showed that **none of the 27 checks compared the packet capture against the kernel
counters** — the one comparison in the whole project where two genuinely independent
observers are made to agree, and the one `validate_run1.py` had carried since Run 1.
Every check interrogated a single observer: capture drop rate, counter cadence, generator
fidelity, process liveness.

So the headline number was true and misleading at the same time. Adding the check at the
same 0.5 % bar put the answer at **0.0080 %** worst across eight loaded directions, which
is a good result — but it was a good result nobody had looked up. The lesson I actually
take from it is about check *coverage* rather than check *strictness*: a passing suite
tells you what it tested, and the thing worth auditing is the gap between that and what
you believed it tested. A validator built by copying the apparatus checks out of an older
one inherits the older one's shape, not its judgement.

### War story 11 — three timestamps, one of which was not a timestamp

`ping_rtt.csv` from the 31-minute pilot has **3,604 rows and two distinct values in its
`t_wall_utc` column**, both a few milliseconds after the measurement window *closed*.
`t_run_s` was reconstructed correctly from (probe start, sequence number, interval);
`t_wall_utc` was set to `datetime.now()` inside the *parser*, which runs after teardown.
Joining RTT samples to 10-second bins by wall clock would have put all 3,604 of them in a
single bin outside the window.

What makes it a good story is that it is invisible to every plausible check. The column
is populated, correctly formatted, monotonic-ish, and the right type. Nothing is missing.
The failure is only detectable by asking whether the two time columns in the same table
describe the same instants — which is the kind of question you have to think to ask.
I found it by diffing what each column *claims to mean* against where its value comes
from, not by validating either column on its own.

### War story 12 — a config knob that did nothing, recorded as if it had

`workload.step_s` was written into every schedule artifact's metadata. Five separate
places in the schedule generator treat the step *index* as seconds — the diurnal
argument, the ON/OFF countdown, the Poisson arrival horizon, the event step index, the
offered-bps denominator. At the configured 1.0 the two agree and nothing is wrong. At any
other value the artifact would have recorded a step size the schedule did not use, and
the diurnal period — the single most important structural property of the workload —
would have been wrong by exactly that factor, with the configured value still printed in
the metadata next to it.

I did not make it work. I made it refuse: the per-second replayers assume one-second
steps too, so honouring it in the generator alone would have desynchronised intended
demand from emitted demand, which is worse than not supporting it. A parameter that is
recorded but not honoured is a lie in the artifact; a parameter that raises is just a
limitation.

## 5. Hard questions

### "Isn't Mininet unrealistic? Why should I believe any of this?"

I chose it **with its boundary stated**. It gives real Linux TCP, real `tcpdump`, total observability, a shared clock and scripted interventions — simultaneously, which nothing else does. A simulator would force me to invent a model of how telemetry fails, and then my findings about missingness would be findings about my invention.

What I explicitly do **not** claim: absolute error numbers that transfer to a production ISP. What I *do* claim: **comparative** findings — "method A degrades faster than method B under MNAR" — which is what a controlled environment is good at.

The serious limitation is CPU contention: every host, switch, generator and tcpdump shares my CPUs, and if the machine saturates, a descheduled generator looks like a traffic dip and a starved tcpdump silently drops packets. That's why I run at 20 Mbps instead of 1 Gbps (utilization is a *ratio*, so normalized dynamics are identical at ~40× less data), and why I record host CPU per sample and flag suspect bins. Run 1 peaked at 2.1%.

### "Your testbed is 5 routers. Real networks have thousands."

Correct, and I state it as a limitation. The scale constrains one specific finding — whether graph models help — and I've written that hypothesis *conditional on scale*. It doesn't constrain the missingness findings, which are about the relationship between an observation process and a model, not about node count.

### "What if someone has already published this?"

Entirely possible, and **my literature survey isn't done** — that's the most overdue item in the project, and I've flagged it as unverified in my own document rather than pretending otherwise. If the masquerade result exists, I want to know now, not in month six. What I'd still have is a reproducible benchmark and apparatus, which is useful independently.

### "You've built a lot of infrastructure and no models. Isn't that procrastination?"

Fair challenge. Two answers.

First, the *substance*: my research question is comparative, so the instrument's trustworthiness is the experiment's validity. If PCAP and counters disagreed by 5% I'd have no idea whether a forecasting result meant anything.

Second, the *evidence*: the calibration caught four real bugs that would have silently corrupted every downstream number — a 17-interface capture failure, a stop-ordering error, a warm-up that wasn't excluded, and non-deterministic flow identity. Each would have produced plausible-looking data.

I'd also concede the real risk honestly: it's possible to over-engineer apparatus indefinitely. My guard is that each step has a written exit criterion and I stop when it's met.

### "What's a decision you deliberately haven't made yet?"

Row granularity for the modelling dataset, and I can say exactly why it's still open. Part B produced a link×time table with topology columns attached, so three options are all reachable:

- **link × time** — simple, inspectable, natural for classical forecasting. Topology isn't represented, which quietly rules out anything that reasons over it.
- **graph snapshot × time** — represents topology natively. Heavier, and it *assumes* structure matters before that's been shown.
- **canonical link telemetry + derived views** — keep the physical series as source of truth, project link-time / graph-time / node-time views on demand. More machinery, defers the commitment.

Stage 0 said don't assume GNNs are necessary. This is where that stops being a philosophical position and becomes a schema — pick link-rows and you've *silently* ruled out the graph hypothesis in a data-loading function.

So the c1-failure event runs first, because it settles it empirically: flow C degrades while its path, its rate and its links are all unchanged. A model seeing only C's own history cannot predict that; one seeing topology can. That turns a plausibility argument into a measurement.

**Why this is a good answer:** it shows you know a data-format choice can foreclose a research question, and that you'd rather buy information than guess.

**What the experiment then returned.** c4's own pre-event history is 14 bins of `0.312600` with variance **exactly 0** — nothing in it anticipates a 3× step, because the cause isn't in c4's past. A graph snapshot at the same instant does contain it: c1 → 0 and c3 rising in the *same bin*, c3 and c4 adjacent through R3.

So the information exists in one view and not the other. Stop there. It does not follow that a graph model would exploit it, or that a GNN is required — and saying so would undo the credit you just earned for not guessing.

### "Explain this to a non-technical stakeholder."

> Imagine a system that predicts traffic jams from road sensors. Some sensors break. The predictions get worse — but the system can't tell whether the roads changed or its sensors did. If it "adapts" to broken sensors, it throws away something that was working. I'm building a controlled environment where I can break the sensors and change the traffic *independently*, and know the truth in both cases, so I can measure whether the system can tell the difference.

### "What would you do differently?"

Three things, honestly.

Start the **literature survey in parallel with Stage 0** rather than deferring it. It's the one item that's slipped, and it's the one that could change the framing.

Decide **capture scope earlier.** 22 interfaces gives complete byte accounting, but it's ~300 MB per 5-minute run — 999 MB of PCAP across 191 files already, and ~28 GB for a single 8-hour run. Worse, I put the captures into git before thinking about it, and packet captures don't delta-compress, so every future run adds its full size to history permanently.

Wrap **`iproute2` output at one boundary** the first time. I fixed the ANSI-escape bug in the path tracer, then hit the identical bug four days later in the link sweep — because I'd fixed the instance instead of the category.

---

## 6. Numbers to have ready

| Quantity | Value |
|---|---|
| Wire bytes per packet | **1042** = 1000 payload + 8 UDP + 20 IPv4 + 14 Ethernet |
| Flows | A 500 pps, B 250 pps, C 375 pps |
| Expected link rates | c1 = c2 = 6.252 Mbps; c4 = 3.126 Mbps |
| Expected utilization | **31.26% on all three** (from different rates on different capacities) |
| **Measured error, best run** | **c1 0.007%, c2 0.004%, c4 0.007%** (was 0.021% on the first) |
| Per-flow on c1 | A 149,969 · B 74,984 · **C 0** |
| Per-flow on c4 | A 0 · B 0 · **C 112,478** |
| Capture drops | **0** on all 22 interfaces, every run |
| RTT h1→h3 | min 44.083 ms (theory 44) |
| RTT h5→h3 | min 24.069 ms (theory 24) |
| CPU peak | 2.1% when left alone; 9.3% when I read files over the 9P mount mid-run |
| Counter cadence | 100 ms nominal; measured 0.019–0.181 s, median exactly 0.1000 |
| Run 1 validation | **35/35** |
| Topology validation | 14/14 on each of 3 routing profiles |
| **Derivation validation** | **41/41** — 15 unit checks + 26 known-answer checks |
| **Derived utilization, complete bins** | exactly **0.31260000**, sd **0**, across 30 bins × 3 links |
| **PCAP vs counters** | byte-exact **30/30 bins**, summed difference **0 B** |
| Independent vs original validator | **0.0000%** over the same window (234,401,026 both) |
| Direction resolution | **12/12** directed links, sweep cost 0.329 s of a 30 s warm-up |
| **Run 2 validation** | **50/50** |
| **c4 after c1 fails** | predicted **0.9378**, measured **0.937800**, sd **0** over 13 bins |
| c1/c2 after failure | 0.000000 · c3 rises 0 → 0.312600 |
| Event firing accuracy | within **0.17 ms** of schedule; convergence delay 1.999978 s |
| Transition bin check | 0.37 × 0.3126 = 0.115662 predicted, **0.115662** measured |
| RTT at 93.78% | mean +**0.106 ms**, min unchanged at 44.100, **zero** congestion loss |
| Outage cost | A 1005, B 503 packets = exactly 2 s of each flow's rate |
| Code | 22 modules, ~5,000 lines, zero third-party runtime deps beyond PyYAML |
| Artifacts | 35 runs, 2.3 GB on disk — but `.git` is **39 MB** (captures compress ~9:1) |

**If you remember one number:** all three loaded links land on the same **31.26%** utilization from *different* absolute rates on *different* capacities. That's not a coincidence — I designed the rates that way, because a hardcoded capacity anywhere in the pipeline would immediately show as c4 reading 15.63% instead.

**If you remember a second:** the derived utilization per bin is `0.31260000` with standard deviation **zero** — which is why Run 1 is a *unit test for the pipeline* and not a forecasting dataset. A constant predictor scores perfectly on it. Say that before they work it out.

---

## 7. What's next (they will ask)

1. ~~Derivation pipeline~~ — **done**, 41/41, reconciled byte-exactly against an independent implementation.
2. ~~Controlled events~~ — **done**, 50/50. c1 failure → reroute → c4 at 93.78%, every predicted value exact.
3. **Realistic workload** with a compressed diurnal cycle. This is now the binding constraint: Run 2 gives one discontinuity, but the background either side of it is still a constant, so seasonal-naive has no period to exploit and half the baseline ladder stays untestable.
4. **Deliberate over-capacity on c4.** Run 2 reached 93.78% *without loss or meaningful queueing*, so what happens above capacity is still genuinely untested — and 93.78% is not an answer to it.
5. **First MCAR degradation mask**, then MAR and MNAR.
6. **Baseline ladder** — persistence → seasonal-naive → EWMA → ARIMA/Kalman → gradient-boosted trees → GRU → spatio-temporal graph, each earning its place with a measured gain at matched tuning budget.

---

## 8. Things not to say

- ❌ "It's novel." — The survey isn't done. Say "I believe this combination is under-examined, and I'm verifying that."
- ❌ "I used a GNN." — You deliberately haven't, and the reason is the strongest part of your story.
- ❌ "It's 99.9% accurate." — There is no model yet. The 0.007% is *measurement calibration error*, not predictive accuracy. Conflating them will be caught, and it's the single fastest way to lose the room.
- ❌ "My utilization series has zero variance, which shows how stable it is." — It shows the workload is **constant by design**. Own it as a fixture before they find it.
- ❌ "Mininet is realistic." — It's *controlled*. Different claim, and the honest one.
- ❌ "The pipeline was byte-exact." — Be precise: byte-exact **per complete bin**, and the residual sits in the final partial bin where the counter's sample-aligned span doesn't match the bin edges. Overclaiming precision on a measurement project is worse than the discrepancy.
- ❌ "I drove the link to 94% and it handled it fine." — It handled **constant-rate** traffic fine. Queue growth comes from burstiness, not utilization alone. Say the caveat before they do.
- ❌ "The reroute caused congestion." — It caused a 3× load increase and **0.106 ms** of extra latency with zero loss. Calling that congestion invites a queueing-theory question you will then lose.
- ❌ "This shows you need a graph model." — It shows the *information* exists in a graph view and not a link-local one. Whether a model exploits it is an experiment you haven't run.
- ❌ Bluffing on a mechanism. You have documented cases of being wrong twice on one bug, of re-introducing a bug class you'd already fixed, and of breaking a passing measurement with your own instrumentation. **That's a stronger signal than knowing everything.**

---

## 9. Questions worth asking them

- How do you handle missing or delayed telemetry in your own monitoring — imputation, or does the model see the gaps?
- When a model degrades in production, how do you currently tell a data-pipeline problem from a genuine distribution shift?
- Do you retrain on a schedule or on a trigger? Have you compared them at matched cost?

These are genuine open questions in the project, so the conversation stays real rather than performative.
