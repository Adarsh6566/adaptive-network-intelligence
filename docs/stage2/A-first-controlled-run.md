# Stage 2 — Part A: The First Controlled Run

**Scope:** what the first run is for, what it contains, what to watch while it runs, what it produces, and what makes you throw it away.
**Not in scope:** anything about inspecting the resulting files (Part B onward).

---

## A.0 The framing you need before anything else

The first run is **not a data-collection run. It is an instrument-calibration run.**

You are not trying to learn anything about networks. You are trying to answer one question:

> **Does my measurement chain report what actually happened?**

That distinction changes every design choice below. A research run asks the network a question you don't know the answer to. A calibration run asks the *apparatus* a question you already know the answer to, so that any disagreement is unambiguously the apparatus's fault.

This is why a chemist calibrates a thermometer in ice water before measuring a reaction. Ice water isn't interesting. It's *known*.

**The deliverable of Run 1 is not a dataset. It is three numbers:**

1. **The wire-overhead factor** — the ratio between the rate you asked the generator for and the bytes that actually appear on the wire.
2. **The PCAP-vs-kernel-counter offset** — how much these two independent byte accountings differ *when everything is working*, so that later you can distinguish "normal offset" from "capture is broken."
3. **The baseline capture-drop rate** — what `tcpdump` drops when the machine is comfortably idle.

Without those three constants, every later run produces numbers you cannot interpret. With them, every later run becomes checkable.

---

## A.1 The run ladder

Do not go straight to the Diamond-plus topology. Two steps.

### Run 0 — "one flow, one link" (throwaway, ~60 seconds)

The simplest thing that can possibly produce a file: two hosts, one switch, one link, one CBR UDP flow.

**Purpose:** prove the harness produces files at all, on the right interfaces, with plausible contents. This is a smoke test, not an experiment. Delete it afterwards.

**What it catches:** wrong interface names, `tcpdump` not starting, permissions problems, parquet writer misconfigured, the counter sampler reading the wrong namespace, the output directory not being created. Every one of these is a five-minute fix at this scale and a ruined eight-hour run later.

### Run 1 — "the calibration run" (~5 minutes, on Diamond-plus)

The real first run. Specified in full below.

**Why two steps instead of one:** Run 0 fails for *plumbing* reasons; Run 1 fails for *accounting* reasons. Mixing both classes of failure into one debugging session is how you spend a day chasing a wrong-interface-name bug while convinced your byte arithmetic is broken.

---

## A.2 Run 1 specification

### Topology

Diamond-plus exactly as fixed in Stage 1. No changes.

### Traffic — three constant-bit-rate UDP flows

**A "flow" here means:** one sender sending UDP packets of a fixed size at a fixed, steady rate to one receiver. Nothing adapts, nothing backs off, nothing retries.

| Flow | Path | Links used (forward) | Payload | Rate |
|---|---|---|---|---|
| **A** | h1 → h3 | c1, c2 | 1000 B | 500 packets/s |
| **B** | h2 → h4 | c1, c2 | 1000 B | 250 packets/s |
| **C** | h5 → h3 | c4 | 1000 B | 375 packets/s |

Plus **1 Hz ping probes** along each path (part of the standing harness).

### The arithmetic you must be able to do by hand

This is the whole point of the run, so work through it once, slowly.

A UDP packet carrying 1000 bytes of application data does not put 1000 bytes on the wire. Each layer adds a header:

```
  application payload                1000 bytes
+ UDP header                            8 bytes
+ IPv4 header                          20 bytes
+ Ethernet header                      14 bytes
─────────────────────────────────────────────────
  bytes on the wire per packet        1042 bytes
```

So for **Flow A** at 500 packets/s:

```
wire bytes per second = 1042 × 500          = 521,000 bytes/s
wire rate             = 521,000 × 8         = 4,168,000 bits/s   (4.168 Mbps)
bytes per 10 s bin    = 1042 × 500 × 10     = 5,210,000 bytes
```

Now the expected value of **every cell in your dataset**:

| Link | Capacity | Forward-direction flows | Wire rate | **Bytes / 10 s bin** | **Utilization** |
|---|---|---|---|---|---|
| **c1** R1→R2 | 20 Mbps | A + B = 750 pps | 6,252,000 bps | **7,815,000** | **31.26 %** |
| **c2** R2→R4 | 20 Mbps | A + B = 750 pps | 6,252,000 bps | **7,815,000** | **31.26 %** |
| **c3** R1→R3 | 20 Mbps | none | ~0 | ~0 (ping only) | **~0 %** |
| **c4** R3→R4 | 10 Mbps | C = 375 pps | 3,126,000 bps | **3,907,500** | **31.26 %** |
| **c5** R1→R5 | 20 Mbps | none | ~0 | ~0 (ping only) | **~0 %** |
| **c6** R5→R4 | 20 Mbps | none | ~0 | ~0 (ping only) | **~0 %** |
| all reverse | — | ping only | ~784 bps | ~980 | **~0.004 %** |

**Why these particular numbers were chosen** — every row is a different test:

- **c1, c2, and c4 all sit at 31.26 % utilization but carry different absolute rates on links of different capacity.** If your code has a hardcoded capacity anywhere, c4 will read 15.6 % instead of 31.26 % and you will see it instantly. This is the single most valuable property of the design.
- **c1 = A + B tests additivity.** Two independent flows sharing a link must sum exactly. If they don't, your binning is double-counting or dropping.
- **c3, c5, c6 must read zero.** They are the routing check. If traffic appears on c5, your static routes are not what you think they are, and you would never have noticed with realistic traffic.
- **Reverse directions are tiny but non-zero.** Exactly zero would be suspicious — it would suggest the reverse direction isn't being captured at all. The 1 Hz ping gives you a small known signal to confirm reverse capture works and to verify the configured `netem` delays (RTT should be ≈ 2× the sum of one-way link delays).

### Configuration

| Parameter | Value | Alternative considered | Why not that |
|---|---|---|---|
| Duration | **300 s** | 60 s | 60 s leaves ~3 usable 10 s bins after warm-up — too few to tell "stable" from "lucky" |
| | | 8 h | You will find bugs. Find them in 5 minutes, not 8 hours. |
| Warm-up discarded | **30 s** | none | ARP resolution, route-cache population, generator start-up ramp and capture-buffer warm-up all live in the first seconds. Establish the habit now so it is uniform later. |
| Traffic type | **CBR UDP** | Full layered workload | You cannot debug a measurement chain against data whose correct answer you don't know (see Q2) |
| Load level | **~31 % of capacity** | Near saturation | Congestion means sent ≠ forwarded ≠ received. You could not tell "my pipeline lost bytes" from "the network dropped bytes." Congestion is a *confound* for calibration; add it deliberately in Run 2. |
| Capture points | **Both ends of every core link** | One end per link | At 5 minutes the extra storage is free, and having two independent captures of the same link is an extra consistency check. Revisit for long runs after Run 2. |
| Snaplen | **96 bytes** | 64 bytes | 64 is enough for the 5-tuple and TCP flags over plain IPv4, and is right for long runs. Use 96 *for the calibration run only*, so you can confirm nothing you need is being truncated before committing to 64. |
| Events | **none** | — | This is the null run. Nothing should change. |
| Counter sampling | **100 ms** | 10 s | Fixed in Stage 1: cumulative counters aggregate losslessly, so Δ stays an offline parameter |
| Seeds | **fixed and recorded** | — | Even though CBR is deterministic, the habit and the plumbing must exist from run 1 |

---

## A.3 What to monitor *while it runs*

Not afterwards. A run that has already failed is wasted wall clock, and some failures are only diagnosable live.

| Watch | Healthy | Abort if |
|---|---|---|
| **PCAP file sizes on every interface** | All growing within the first 10 s | **Any file still 0 bytes after 10 s** — almost always a wrong interface name. This is the #1 Stage-2 failure and it is invisible post-hoc except as "that link carried no traffic." |
| **`tcpdump` process liveness** | All alive for the whole run | Any process exits early — you have a partial capture with no marker saying where it stopped |
| **Host CPU** | Low and flat (this workload is ~10 Mbps total; it should barely register) | Sustained > 70 %, or any spike > 90 % — everything downstream becomes suspect |
| **Disk free space** | Comfortable margin | Projected to fill — a truncated PCAP is worse than no PCAP because it looks valid |
| **Generator processes** | All three alive and sending | Any exits — your expected values are now wrong and you don't know from when |
| **Counter sampler cadence** | Samples arriving ~every 100 ms | Large gaps — the sampler is being starved, which means your validator is unreliable |

Interface naming deserves its own sentence: in Mininet, router-side interfaces have names like `R1-eth0`, and the mapping from your logical link id (`c1`) to the pair of interface names is fiddly to get right. **Verify the mapping explicitly before the run and assert it during the run.** A capture on the wrong interface produces a perfectly valid file full of the wrong traffic.

---

## A.4 Files the run must produce

```
runs/run_0001_diamondplus_calibration_seed1/
  manifest.yaml            fully resolved config, every default expanded
  manifest.sha256
  env.json                 kernel, OVS, Mininet, iproute2, tcpdump, Python,
                           deps, CPU/RAM, git commit + dirty flag, UTC start, NTP state
  README.md                one paragraph: this is the calibration run

  raw/                     ── immutable from the moment the run ends ──
    pcap/
      R1-eth1.pcap  R2-eth1.pcap  R1-eth2.pcap  R3-eth1.pcap  …
    counters/
      iface_counters_100ms.parquet
    probes/
      ping_rtt.parquet
    offered_load.parquet   what the generator INTENDED to send, per interval
    events.jsonl           see below
    capture_stats.json     per-interface: packets captured, packets dropped by kernel
    host_metrics.parquet   CPU / memory at 100 ms
    logs/                  stdout + stderr of every process
```

Two conventions worth fixing now, because changing them later means rewriting every downstream script:

**PCAP files are named by *interface*, not by link.** A link has two interfaces and you are capturing both. `c1` is a logical concept that exists in your manifest; `R1-eth1` is a thing that exists in the kernel. Keep the mapping in the manifest, and keep filenames tied to reality.

**`events.jsonl` exists even though this run has no events** — and it is not empty. It must always contain at least `run_start` and `run_end` records, written by the same process on the same clock as everything else. Those two lines are the authoritative run boundaries. "No file" and "empty file" and "file with two markers" are three different things to downstream code, and only the third is unambiguous.

---

## A.5 Rejection criteria

Decide these *before* you run, and write them into the validation script. Deciding afterwards, while looking at results you'd like to keep, is how selection bias enters a project.

### Hard reject — quarantine, do not analyse, do not repair

| # | Condition | Why it is unrecoverable |
|---|---|---|
| 1 | Any interface's kernel drop rate **> 0.1 %** | Ground truth is incomplete. You cannot reconstruct what was never captured. |
| 2 | Any expected PCAP file **missing or 0 bytes** | Wrong interface, or the capture never started |
| 3 | Any `tcpdump` **exited before run end** | Partial capture with no record of when it stopped |
| 4 | Host CPU **sustained > 70 %** or any bin **> 90 %** | Timing artifacts that look like both congestion and telemetry loss |
| 5 | Disk filled during the run | Silently truncated files |
| 6 | **Non-monotonic timestamps** anywhere (a clock step) | Every binning and alignment operation downstream assumes monotonic time |
| 7 | Measured rate on c1/c2/c4 differs from the table in A.2 by **> 5 %** (after accounting for header overhead) | Routing, generation, or accounting is wrong. Something fundamental is broken. |
| 8 | **Any traffic on c3, c5, or c6** beyond probe level | Static routes are not what the manifest says. Every path attribution downstream is wrong. |
| 9 | **Any packet loss at all** | This run is provisioned at 31 % of capacity. There is no legitimate reason for loss. Loss means something unmodelled is happening — a `netem` queue limit set too small, an MTU problem, an ARP failure. Find it now. |

### Soft — record, investigate, probably fine

- Ping RTT slightly above 2 × (sum of configured one-way delays): forwarding and processing add a little. Quantify the excess; it should be small and stable.
- Small reverse-direction byte counts: ARP and ICMP. Quantify them once so you know the floor.
- PCAP-vs-counter disagreement of a few tenths of a percent: this is the offset you are *measuring*. It is a result, not a failure — unless it is large or unstable.

> **The rule:** hard-reject conditions mean the run is quarantined, not deleted. Keep failed runs in `experiments/quarantine/`. How often runs fail, and why, is information about your testbed you will want later — and quietly re-running until one passes is a selection effect on your own data.

---

## A.6 Q&A

---

**Q: Why not just run the real 8-hour experiment and check it afterwards?**

**A:** Because every check is a *comparison against an expectation*, and with realistic traffic you have no expectation. If your dataset says c1 carried 8.3 Mbps, is that right? With the layered workload you have no idea. With three CBR flows you can compute 6.252 Mbps on paper and compare.

There is also a compounding problem. Suppose three things are wrong at once: `tcpdump` is dropping 2 %, the capacity column is stale, and forward/reverse direction is swapped on two links. Those errors interact, and the combined symptom looks like nothing in particular. One flow on one link isolates each of them.

**Why it matters:** an 8-hour run that turns out to be broken costs 8 hours, ~9 GB, and however long it takes you to notice — which might be Stage 3, after you have built analysis on top of it.

**What I should remember:** *You cannot debug a measurement pipeline against unknown data.*

---

**Q: Why constant-bit-rate UDP rather than realistic traffic?**

**A:** Two properties, and you need both.

**UDP is open-loop.** UDP just sends. There is no feedback, no acknowledgement, no rate adaptation. If you tell it 500 packets/s, it sends 500 packets/s. TCP, by contrast, is *closed-loop* — it adjusts its own rate based on what the network does to it. So with TCP, the rate on the wire is an outcome you observe, not an input you set, and you have no independent expectation to check against.

**Constant rate means the expected value is a single number.** Bursty traffic has a correct *distribution*, and checking a distribution requires statistics and judgement. Checking a constant requires arithmetic.

**Why it matters:** the entire value of Run 1 is that disagreement is unambiguous. Introduce anything stochastic or adaptive and disagreement becomes debatable.

**What I should remember:** *For calibration, you want traffic you command, not traffic that negotiates.*

---

**Q: Why does the run need traffic at all — why not capture an idle network?**

**A:** Because zero is a degenerate test. A completely broken pipeline that outputs zero for everything passes an idle-network check perfectly. You need a known **non-zero** value, and ideally several different non-zero values, to distinguish "measuring correctly" from "returning a default."

**Why it matters:** this generalises. Any validation whose expected answer is "nothing" will be passed by a component that does nothing.

**What I should remember:** *Test against known non-zero values, and against several different ones.*

---

**Q: Why three flows instead of one?**

**A:** Each one tests something different.

- **A alone** would verify basic byte accounting.
- **A + B sharing c1** tests **additivity** — two independent flows on one link must sum exactly. Catches double-counting and dropped packets in binning.
- **C on c4** tests **capacity normalisation**, because c4 is a 10 Mbps link while c1 is 20 Mbps. The rates were chosen so all three links land at the same 31.26 % utilization from different absolute byte counts. A hardcoded capacity shows up immediately as c4 reading 15.6 %.
- **c3, c5, c6 carrying nothing** tests **routing**. This is the cheapest and most decisive check in the whole run, and you would never get it from realistic traffic that goes everywhere.

**Why it matters:** each flow is a hypothesis about a different part of the chain. One flow tests one thing.

**What I should remember:** *Design the calibration traffic so that each link's expected value fails differently for each class of bug.*

---

**Q: Why keep the load well below capacity?**

**A:** Above capacity, links drop packets. Then bytes sent ≠ bytes forwarded ≠ bytes received, all legitimately — and you cannot tell "my pipeline lost bytes" from "the network dropped bytes, correctly."

Congestion is a phenomenon you want to *study*. It is a confound when you are *calibrating*.

**Why it matters:** Run 2 will deliberately overload a link. That is a real and necessary experiment — and it is also where you answer a question Run 1 doesn't need: *where exactly do dropped packets become visible?* A packet discarded by the shaper may or may not appear in the sender-side capture, depending on where the capture tap sits relative to the queue. **Do not assume; measure it** by overloading a link and comparing sender PCAP, kernel `tx_dropped`, and receiver PCAP. That comparison is the entire purpose of Run 2.

**What I should remember:** *Calibrate on a network that cannot lose anything. Study loss only once you trust the instrument.*

---

**Q: Why won't the measured rate exactly match what I asked the generator for?**

**A:** Because "4 Mbps" is ambiguous, and generators usually mean *payload*, while the wire carries payload **plus headers**.

With 1000-byte payloads, every packet is 1042 bytes on the wire — **4.2 % more than you asked for.** With smaller packets the overhead fraction is larger: at 100-byte payloads it is 42 %.

There is a second, subtler source: the kernel's `tx_bytes` counter and libpcap's recorded "original length" do not necessarily count identically — frame check sequence, VLAN tags, and where in the transmit path each is measured can differ slightly.

**Why it matters:** if you don't know about this, your first reaction to "I asked for 4 Mbps and measured 4.17" will be that the pipeline is broken. It isn't. But the only way to tell a 4.2 % header offset from a 4.2 % bug is to have measured the offset once, on a run where you knew the answer.

**What I should remember:** *Measuring the expected discrepancy is one of Run 1's three deliverables. "Expected" and "zero" are not the same thing.*

---

**Q: Why capture at both ends of each link?**

**A:** A link is a `veth` pair — two interfaces, one at each end, each with its own counters. Capturing on one interface already gives you both directions of that link, so one capture per link is sufficient for byte accounting.

Capturing at *both* ends gives you something extra: two independent observations of the same traffic. They should agree. When they don't, the difference is what the link lost — a direct loss measurement you cannot get any other way.

For Run 1 (5 minutes, no loss) that second capture is purely a consistency check, and it is essentially free. For 8-hour runs it doubles your storage, so the decision is worth revisiting — after Run 2 tells you where drops actually become visible.

**Why it matters:** it is an independent cross-check on the instrument, from a different point in the system.

**What I should remember:** *One capture per link is enough for volume. Two is what gives you loss.*

---

**Q: Why must `events.jsonl` exist and contain `run_start` / `run_end` when this run has no events?**

**A:** Three reasons.

The file's *absence* is ambiguous — it could mean "no events occurred" or "the logger failed." Two marker records remove the ambiguity.

The markers give you authoritative run boundaries **on the same clock as the packet timestamps**. Process start time, file creation time, and your shell's notion of "now" are all slightly different; you want one source of truth for when the run began.

And it exercises the code path. Whatever writes events during real runs should be running here too, so that its first use isn't during an experiment you care about.

**Why it matters:** the null run is a real experimental condition (it is what Stage 0's false-alarm hypothesis is measured against), not a placeholder. It deserves the same artifacts as any other run.

**What I should remember:** *Every run produces the same file set. "Nothing happened" is recorded explicitly, never by omission.*

---

**Q: What is the actual output of Run 1?**

**A:** Three calibration constants and a go/no-go decision. Not a dataset.

1. **Wire-overhead factor** — measured ratio of wire bytes to requested payload bytes.
2. **PCAP-vs-kernel-counter offset** — the baseline disagreement when everything works.
3. **Baseline capture-drop rate** — what `tcpdump` drops on an idle machine.

Write all three into the run's README and carry them forward. Every subsequent run's validation compares against them.

**Why it matters:** these constants are what turn "the two numbers differ by 0.3 %" from an unanswerable worry into a pass.

**What I should remember:** *Run 1 calibrates the instrument. Run 3 onward collects data. Don't confuse them.*

---

## A.7 What I must remember from Part A

1. **The first run calibrates the instrument; it does not collect data.**
2. **You cannot debug a measurement pipeline against unknown data.** Known input first, always.
3. **Test against known non-zero values** — a broken component passes any test whose answer is zero.
4. **Design calibration traffic so different bugs fail differently:** additivity (shared link), capacity normalisation (different-capacity links at equal utilization), routing (links that must read zero), direction (reverse must be small but non-zero).
5. **Keep the calibration run uncongested.** Loss is a confound now and a subject later.
6. **Offered rate ≠ wire rate.** Headers. Measure the factor; don't assume it's zero.
7. **Write the rejection criteria before the run**, not while looking at results.
8. **Quarantine failed runs, don't delete them.** Failure rate is data about your testbed.
9. **Every run produces the same file set**, including an `events.jsonl` with explicit start/end markers.
10. **Watch PCAP file sizes in the first ten seconds.** A zero-byte capture is the most common and most silent failure.

---

## A.8 What will later be implemented (Part A backlog)

Design only for now; this is the build list Part A implies.

| Component | Responsibility |
|---|---|
| **Manifest resolver** | Expand authoring YAML into one fully-resolved `manifest.yaml`, hash it |
| **Environment recorder** | Produce `env.json`: kernel, OVS, Mininet, iproute2, tcpdump/libpcap, iperf3, Python + deps, CPU/RAM, git commit + dirty flag, UTC start, NTP state |
| **Topology builder** | Stand up Diamond-plus from the manifest; assert the logical-link → interface-name mapping |
| **CBR UDP generator + sink** | Fixed payload size, fixed packet rate, seeded; writes `offered_load.parquet`. The minimal ancestor of the eventual layered generator. |
| **Capture supervisor** | One `tcpdump` per monitored interface with explicit snaplen and buffer; liveness monitoring; collects per-interface drop counts into `capture_stats.json` |
| **Counter sampler** | Read kernel interface counters at 100 Hz from the root namespace; record *actual* read timestamps, not nominal ones |
| **Probe runner** | 1 Hz ping per path → `ping_rtt.parquet` |
| **Host metrics sampler** | CPU/memory at 100 ms → `host_metrics.parquet` |
| **Event logger** | Append-only JSONL on the shared clock; writes `run_start` / `run_end` even with no events |
| **Live monitor** | Watches file growth, process liveness, CPU, disk; aborts the run on a hard-fault condition rather than wasting wall clock |
| **Post-run validator** | Evaluates every A.5 criterion, emits pass/fail plus the three calibration constants |

---

## A.9 Checklist before you build anything

- [ ] Logical link ids (`c1`…`c6`) mapped to concrete interface names, written into the manifest, and asserted at run time
- [ ] Expected-value table (A.2) recomputed by hand and stored in the run README
- [ ] Rejection criteria (A.5) written into the validator **before** the first run
- [ ] Quarantine directory exists
- [ ] Run 0 smoke test passes before Run 1 is attempted
- [ ] Disk space checked against projected PCAP volume × 2
- [ ] A plan for where the three calibration constants get recorded and carried forward

---

**Stop here.** Part B (inspecting raw PCAP) assumes Run 1 has completed and passed.
