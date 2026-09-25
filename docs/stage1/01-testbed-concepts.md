# Stage 1 — Part A: What a Controllable Testbed Is, and Whether Mininet Is One

Covers Parts 1–2 of the Stage 1 brief.

The governing question for every decision in this file:

> **Does this let me independently manipulate NETWORK BEHAVIOR and OBSERVABILITY while knowing the underlying ground truth?**

Realism is worth exactly as much as it contributes to that, and no more.

---

## 1. What a network testbed is

A **testbed** is an environment where you can run a network, intervene in it on purpose, observe what happened, and do it again. The last two words carry most of the weight. A network you can watch but not intervene in is a *measurement study*. A network you can intervene in but not repeat is an *anecdote*.

### The four options, and what each one gives and forbids

**1. A real physical network** — actual hardware, actual cables, actual traffic.

*Gives you:* the only source of genuinely real behaviour — real ASIC forwarding, real buffer sizes, real firmware bugs, real user traffic, real failures with real timing.

*Forbids:* almost everything this project needs.
- **No ground truth.** You cannot know the true byte count on a link independently of the instrumentation you are trying to study. The thing you want to validate against *is* the thing under test.
- **No interventions.** You cannot fail a production link at 14:00 on a Tuesday to see what your detector does.
- **No repetition.** Tuesday happens once.
- **Confounded everything.** Every measured change has an unknown number of simultaneous causes.

For this project a real network is not a better version of a testbed. It is a fundamentally different instrument that cannot answer our question.

**2. A network simulator** — e.g. ns-3, OMNeT++. Software models packets, queues, protocols, and time as *data structures*. There is no real kernel, no real TCP stack, no real clock. Simulated time advances by processing an event queue, so a simulated hour can take ten seconds or ten days of wall clock.

*Gives you:* perfect ground truth (every queue occupancy, every drop, every packet is a variable you can print), perfect determinism (same seed → bit-identical run), scale beyond hardware, and the ability to simulate 10 Gbps links on a laptop.

*Forbids:*
- You are studying a **model of** TCP, not TCP. ns-3's TCP is a reimplementation; behaviour under edge cases diverges from Linux.
- Real tools do not run. No `tcpdump`, no `iperf3`, no `ip route`. You write everything in the simulator's API.
- **Telemetry realism is the specific casualty.** SNMP polling delay, counter wrap, collector backpressure, exporter timeouts — the exact mechanisms this project is about — do not exist unless you write models of them, at which point you are studying your model of missingness rather than missingness.

**3. A network emulator** — e.g. Mininet, Containernet, GNS3. **Real** software (real Linux kernel, real TCP/IP stack, real `tcpdump`, real `iperf3`) running on **virtualized** network resources, in **real time**.

*Gives you:*
- Real protocol stacks, so TCP does what Linux TCP does.
- Real tooling, so your measurement pipeline is the same code you would run on hardware.
- **Interventions on demand**, scripted to the second.
- **Ground truth**, because you own every interface and can capture on all of them simultaneously.
- **Repetition**, because the whole thing is a script.

*Forbids:*
- Performance fidelity beyond the host machine's capacity.
- Hardware behaviour — no ASICs, no real switch buffers, no line cards.
- Bit-for-bit determinism. Real kernel scheduling means two runs of the same script differ. (See `05-experimental-method.md`; this is a measurable quantity, not a disaster.)

**4. A virtualized testbed** — full VMs or containers with a virtual switch (KVM + OVS, cloud VPCs, CloudLab). Essentially emulation with heavier isolation and more realistic separation of control planes.

*Gives you:* stronger isolation, real routing daemons per node, closer-to-production operational surfaces.

*Forbids:* nothing in principle, but the cost is substantial — resource overhead per node, slower iteration, far more moving parts to make reproducible. For a first version this buys realism you do not yet need at a cost in controllability you cannot yet afford.

### Why emulation is the right choice here

The project needs four things simultaneously, and only emulation gives all four:

| Requirement | Real net | Simulator | **Emulator** | Full VMs |
|---|---|---|---|---|
| Ground truth on every link | ✗ | ✓✓ | **✓** | ✓ |
| Scripted interventions at known times | ✗ | ✓✓ | **✓** | ✓ |
| Repeatable runs | ✗ | ✓✓ | **✓ (statistically)** | ✓ |
| **Real telemetry tooling and real failure modes** | ✓✓ | ✗ | **✓** | ✓✓ |
| Cost to set up and iterate | high | low | **low** | high |

The deciding row is the fourth. This project is *about telemetry*. A simulator would force you to invent a model of how telemetry fails, and then your findings about missingness would be findings about your invention. An emulator lets you run the real `tcpdump`, observe the real kernel drop counter, read the real `/sys/class/net/*/statistics/*` files, and see the real ways they go wrong.

> **One honest caveat.** We are deliberately *not* using real telemetry failures as the treatment either — Stage 0 decided to apply degradation offline as a seeded mask, precisely so it is controlled and reproducible. So why does telemetry realism matter? Because the emulator lets you **calibrate** your synthetic degradation against observed real behaviour: run a real SNMP poller once, see how its poll intervals actually jitter and how it actually fails under load, and make your mask generator mimic that. Realism enters as a *reference*, not as the experimental mechanism. That distinction is worth keeping straight.

---

## 2. Mininet, evaluated honestly

### What Mininet actually is

Mininet is a Python library plus a CLI that builds a network out of standard Linux kernel features. It is not a simulator and it is not a virtual machine manager. It is a thin, clever wrapper around four primitives.

**Network namespaces — "each host gets its own network stack."**
A Linux namespace partitions a kernel resource. A *network* namespace gives a process its own private set of network interfaces, its own routing table, its own ARP table, its own firewall rules, its own socket space. Two processes in different network namespaces on the same machine see completely separate networks, even though they share one kernel.

That is what a Mininet "host" is: **a shell running in its own network namespace.** It is not a VM and not a container. Concretely, it means `h1` and `h2` can both have an interface called `eth0` with different IPs and neither knows the other exists except through the links you create.

*What they do NOT get:* separate filesystems, separate process trees, separate CPU accounting, or separate clocks. Mininet hosts share `/`, share `/proc`, share the host's CPUs, and share one clock. Each of those has consequences — and the shared clock is a large *advantage* for us (see `03-ground-truth-telemetry-time.md` §6).

**veth pairs — "the virtual cable."**
A `veth` (virtual Ethernet) device is created as a *pair* of interfaces. Anything transmitted into one end appears at the other. Put one end in `h1`'s namespace and the other end in the switch's namespace, and you have a cable. A Mininet link is exactly one veth pair.

This matters practically: **a link has two interfaces with separate counters, and you can capture on either end.** Capturing at both ends of the same link lets you measure what that link actually dropped, by difference. That is a free, exact loss ground truth you would never get on real hardware.

**Open vSwitch — "the switch."**
By default Mininet switches are Open vSwitch instances using the **kernel datapath**, living in the root namespace. Packets are forwarded by kernel code, not by a userspace loop, so forwarding is fast and reasonably realistic at modest rates.

OVS can run in two modes that matter to us:
- **Standalone / MAC-learning:** behaves like an ordinary L2 switch. Zero configuration.
- **OpenFlow, under a controller:** forwarding rules are pushed from a program. Full control, but adds a controller as a dependency and makes the network behave unlike a conventional IP network.

**`tc` (traffic control) — "the link constraints."**
Mininet's `TCLink` attaches Linux queueing disciplines to the veth interfaces:
- **HTB** (hierarchical token bucket) to enforce a bandwidth cap.
- **netem** to add delay, jitter, and loss.

This is how a veth pair that would otherwise run at many Gbps becomes "a 20 Mbps link with 10 ms delay."

### How a packet actually travels

`h1` pings `h3` across `R1 → R2 → R4`:

1. Application in `h1`'s namespace writes to a socket. Linux TCP/IP in that namespace builds the packet, consults `h1`'s routing table, picks `h1-eth0`.
2. `h1-eth0` is one end of a veth pair. The kernel moves the packet to the other end, `R1-eth0`, in `R1`'s namespace.
3. On the way out of `R1`'s egress interface, the packet meets `tc`: HTB decides whether there is a token available (rate limiting; if not, it queues or drops), then netem holds it for the configured delay.
4. `R1` has `ip_forward=1`, so it does a route lookup, decrements TTL, rewrites the L2 header, and sends out the interface toward `R2`.
5. Repeat per hop.
6. `h3`'s namespace receives it, delivers to the socket.

**Everything in that path is real Linux code.** The queue that builds under congestion is a real `tc` queue. The drops are real drops. The TCP that backs off is real Linux TCP.

### What Mininet gives us

- **Real Linux TCP/UDP**, including real congestion control (CUBIC by default), real retransmission timers, real slow start.
- **Real measurement tooling.** `tcpdump`, `iperf3`, `ss`, `ip -s link`, `/sys/class/net/*/statistics/*` all work.
- **Exhaustive observability.** You own every interface on every node. Simultaneous capture on all of them is a shell loop.
- **A shared, synchronized clock.** All namespaces read the same kernel clock. Timestamps from different interfaces are directly comparable with no NTP, no PTP, no clock-skew correction. **In a real multi-device network this alone would be a research project.**
- **Scriptable interventions** — link down, capacity change, route change — in one line each, at a time you choose.
- **Fast iteration.** A topology starts in seconds. You can run twenty experiments in a day.
- **Low cost.** One laptop.

### What Mininet does NOT reproduce — be explicit

| Dimension | Reality | Mininet | Does it matter to us? |
|---|---|---|---|
| **Topology realism** | Arbitrary; ours is a designed abstraction anyway | Faithful — you get the graph you specify | **No issue.** We *want* a designed topology. |
| **Packet forwarding** | ASIC, line rate, fixed-function pipeline | Kernel OVS datapath, software, shares CPU | Minor. Forwarding *semantics* are right; forwarding *performance* is not. |
| **Link constraints** | Physical rate, hardware serialization | HTB token bucket; burst parameter matters a lot and defaults can misbehave | **Yes.** HTB bursts are not switch buffers. Queue dynamics differ, so *loss and latency micro-behaviour* is approximate. Utilization averages are fine. |
| **Latency** | Propagation + serialization + queuing | netem adds a fixed delay; **netem has its own packet limit (default 1000) that can drop silently** | **Yes.** Must be configured deliberately, not left at defaults. |
| **Congestion** | Real switch buffers, real AQM, real incast | `tc` queue with a chosen discipline and depth | Qualitatively right (queue builds, delay rises, drops happen); quantitatively a model. |
| **CPU** | Forwarding is offloaded to hardware; host CPU irrelevant | **All hosts, all switches, all traffic generators, and all `tcpdump` processes share your CPUs** | **Yes — this is the serious one. See below.** |
| **Hardware behaviour** | Buffer carving, ASIC quirks, optics, firmware | None | Out of scope. |
| **Routing** | Distributed protocols with real convergence timers | None by default — it is a flat L2 network until you configure L3 | **Yes.** Requires a deliberate decision (see `02-topology-design.md` §4). |
| **Telemetry realism** | SNMP agents, exporters, collectors, their failures | Raw kernel counters; no agent, no exporter, no collector | Fine, **because we derive telemetry offline by design.** But it means the realism of our missingness model is *our* responsibility, not the emulator's. |

### The one limitation that could invalidate results

**CPU contention masquerading as network congestion.**

Every Mininet host, switch, traffic generator, and capture process runs on the same CPUs. If the machine saturates:

- A traffic generator gets descheduled → it sends late → the receiver sees a gap → **your telemetry shows a traffic dip that the "network" never caused.**
- A `tcpdump` process falls behind → the kernel drops packets before capture → **your ground truth is wrong, silently.**
- OVS or a softirq thread is starved → forwarding latency spikes → **looks exactly like queuing delay.**

For most Mininet users this is an annoyance. **For this project it is a threat to validity**, because the entire research question is "did the network's behaviour change, or did my observation of it change?" — and CPU contention produces artifacts that look like *both*, at the same time, with no label.

Three mitigations, all of which belong in the design rather than in a troubleshooting section later:

1. **Run far inside the machine's envelope.** Mininet's own guidance is that results hold only while aggregate demand is below host capacity. Concretely: keep total offered load in the tens of Mbps, not hundreds. **Because our prediction target is *utilization* — a ratio — absolute link speed is almost irrelevant to the research question.** A 20 Mbps link at 40% utilization produces the same normalized dynamics as a 10 Gbps link at 40%, at 1/500th the CPU and storage cost. This is the single best decision available and we take it. (See `02-topology-design.md` §3.)
2. **Record host CPU utilization alongside the network telemetry**, at the same cadence, and **flag every time bin in which CPU exceeded a threshold as `ground_truth_suspect`.** Do not silently include those bins. This converts an invisible confound into a labelled, filterable column.
3. **Record `tcpdump`'s kernel-drop count per interface** and treat any run above a small threshold as failed. `tcpdump` reports this on exit; it is the fidelity metric for your ground truth and there is no excuse for not having it.

### Verdict

**Yes, Mininet is appropriate for Version 1** — not because it is realistic, but because it is the cheapest environment that provides real protocol stacks, real tooling, total observability, a shared clock, and scripted interventions at the same time.

It should be *chosen with its boundary stated*: we are studying **the relative behaviour of forecasting and detection methods under controlled treatments**, not the absolute performance of networks. Absolute error numbers from this testbed do not transfer to a production ISP and we will never claim they do. Comparative findings — "method A degrades faster than method B under MNAR" — are the transferable output, and those are exactly what a controlled environment is good at producing.

Two conditions on that verdict, to be re-examined later, not now:
- If the research question later requires **realistic routing convergence dynamics**, add FRRouting in the namespaces (Mininet supports it; it is a Version 2 concern).
- If it later requires **scale beyond ~30 nodes or rates beyond ~1 Gbps aggregate**, Mininet is the wrong tool and ns-3 or a cluster becomes the right one. Neither is a Stage 1 problem.
