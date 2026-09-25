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
4. **Where it stands.** Topology verified, three-flow calibration passing at ≤0.021% per-link error, zero capture drops.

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

These are your best material. Interviewers ask "tell me about a hard bug" and most candidates have nothing specific. You have four, each illustrating a different lesson.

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

---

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

### "Explain this to a non-technical stakeholder."

> Imagine a system that predicts traffic jams from road sensors. Some sensors break. The predictions get worse — but the system can't tell whether the roads changed or its sensors did. If it "adapts" to broken sensors, it throws away something that was working. I'm building a controlled environment where I can break the sensors and change the traffic *independently*, and know the truth in both cases, so I can measure whether the system can tell the difference.

### "What would you do differently?"

Honestly: start the literature survey in parallel with Stage 0 rather than deferring it. It's the one item that's slipped, and it's the one that could change the framing. I'd also decide capture scope earlier — 22 interfaces gives complete accounting but 292 MB per 5 minutes, which is ~28 GB for an 8-hour run.

---

## 6. Numbers to have ready

| Quantity | Value |
|---|---|
| Wire bytes per packet | **1042** = 1000 payload + 8 UDP + 20 IPv4 + 14 Ethernet |
| Flows | A 500 pps, B 250 pps, C 375 pps |
| Expected link rates | c1 = c2 = 6.252 Mbps; c4 = 3.126 Mbps |
| Expected utilization | **31.26% on all three** (from different rates on different capacities) |
| **Measured error** | **c1 0.021%, c2 0.017%, c4 0.020%** |
| Per-flow on c1 | A 149,969 · B 74,984 · **C 0** |
| Per-flow on c4 | A 0 · B 0 · **C 112,478** |
| Capture drops | **0** on all 22 interfaces |
| RTT h1→h3 | min 44.083 ms (theory 44) |
| RTT h5→h3 | min 24.069 ms (theory 24) |
| CPU peak | 2.128% |
| Counter cadence | 100 ms nominal; measured 0.019–0.181 s, median 0.1000 |
| Run 1 validation | **33/33** |
| Topology validation | 14/14 on each of 3 routing profiles |
| Code | 18 modules, ~3,300 lines, zero third-party runtime deps |

**If you remember one number:** all three loaded links land on the same **31.26%** utilization from *different* absolute rates on *different* capacities. That's not a coincidence — I designed the rates that way, because a hardcoded capacity anywhere in the pipeline would immediately show as c4 reading 15.63% instead.

---

## 7. What's next (they will ask)

1. **Derivation pipeline** — PCAP → counters → utilization → analysis dataset, built against data whose every number is hand-checkable.
2. **Controlled events** — link failure, capacity change, routing change, recurring regime. Rerouting onto c4 also finally tests whether HTB *enforces* its cap rather than merely being configured with one.
3. **Realistic workload** with a compressed diurnal cycle — without periodic structure, seasonal-naive has nothing to exploit and half the baseline ladder is untestable.
4. **First MCAR degradation mask**, then MAR and MNAR.
5. **Baseline ladder** — persistence → seasonal-naive → EWMA → ARIMA/Kalman → gradient-boosted trees → GRU → spatio-temporal graph, each earning its place with a measured gain at matched tuning budget.

---

## 8. Things not to say

- ❌ "It's novel." — The survey isn't done. Say "I believe this combination is under-examined, and I'm verifying that."
- ❌ "I used a GNN." — You deliberately haven't, and the reason is the strongest part of your story.
- ❌ "It's 99.9% accurate." — There is no model yet. The 0.021% is *measurement calibration error*, not predictive accuracy. Conflating them will be caught.
- ❌ "Mininet is realistic." — It's *controlled*. Different claim, and the honest one.
- ❌ Bluffing on a mechanism. You have four documented cases of being wrong and letting data correct you. **That's a stronger signal than knowing everything.**

---

## 9. Questions worth asking them

- How do you handle missing or delayed telemetry in your own monitoring — imputation, or does the model see the gaps?
- When a model degrades in production, how do you currently tell a data-pipeline problem from a genuine distribution shift?
- Do you retrain on a schedule or on a trigger? Have you compared them at matched cost?

These are genuine open questions in the project, so the conversation stays real rather than performative.
