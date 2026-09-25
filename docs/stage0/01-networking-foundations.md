# Stage 0 — Part A: Networking Foundations

Covers Parts 1–3 of the Stage 0 brief. Every concept ends with **why it matters here**, meaning: how it constrains what we can measure, predict, or deliberately degrade in this project.

---

## 1. What a computer network actually consists of

A network is **a set of machines that move bounded chunks of bytes between each other over shared media, using addresses to decide where each chunk goes next.** Everything else is detail on top of that sentence.

Keep one structural split in your head for the entire project:

- **Data plane** — the per-packet machinery: forward a packet out a port. Runs at line rate, billions of times a second. This is where load, queuing, and loss physically happen.
- **Control plane** — the slow machinery that decides *how* the data plane forwards. Routing protocols, configuration. Operates on seconds-to-hours timescales.

This split is the origin of one of our core modelling problems: **traffic state changes continuously and fast; topology and routing state change rarely and discretely.** Trying to predict both with one model is a category error. We will not do it.

---

### Hosts
**Simple:** An endpoint that originates or consumes traffic — laptop, server, phone, container.
**Example:** A laptop at `10.0.0.5` requesting a video.
**Why it matters here:** Hosts generate *demand*. When we inject "a new application" or "a traffic surge" as a controlled perturbation, we do it by changing what hosts send. Hosts are our experimental treatment lever.

### Switches (Layer 2)
**Simple:** Forwards frames within a local network using MAC addresses, learning which MAC sits behind which port by watching source addresses.
**Example:** An office switch connecting 24 desktops.
**Why it matters here:** Switch ports are the cheapest and most universally available measurement point in any network (byte/packet counters per port). Most of our telemetry will come from here.

### Routers (Layer 3)
**Simple:** Forwards packets *between* networks using IP addresses. Picks the next hop by longest-prefix match on the destination IP, decrements TTL, rewrites the link-layer header.
**Example:** Your home router between `192.168.1.0/24` and your ISP.
**Why it matters here:** Routers choose paths. A routing change silently reroutes traffic, so a link's load can jump with **zero change in user demand**. Our drift detector must tell those two causes apart — one of the hardest and most interesting parts of the project.

### Links
**Simple:** The connection between two interfaces. Has a **capacity** (bits/sec) and a **propagation delay**.
**Example:** A 1 Gbps Ethernet cable; a 10 Gbps fibre span.
**Why it matters here:** A link is our primary unit of observation and, most likely, our primary prediction target. "Link load at time t" is well-defined, directly measurable, and has unambiguous ground truth.

### Interfaces (ports / NICs)
**Simple:** The attachment point of a device to a link. A link has two interfaces, one at each end. **Counters live on interfaces, not on links.**
**Example:** `eth0` on a host; `GigabitEthernet0/1` on a router.
**Why it matters here:** This is practical, not pedantic. A link's two endpoints give you *two* semi-independent measurements of the same traffic. Comparing them is a free consistency check and a free way to detect a failed collector — which we need, because "is my telemetry broken, or did the network change?" is this project's central question.

### Packets
**Simple:** A bounded chunk of bytes with a header (addressing/control) and a payload. Networks move packets, not "streams". Streams are an illusion maintained by the endpoints.
**Example:** ~1500 bytes on Ethernet (the MTU). A TCP payload is typically 1460 bytes (1500 − 20 B IP header − 20 B TCP header).
**Why it matters here:** The packet is the atomic event. Every higher-level measurement — flow records, byte counters, latency samples — is an *aggregate or a sample* of packets. Understanding exactly what was discarded in that aggregation **is** the study of incomplete observability.

### IP addresses
**Simple:** A globally meaningful 32-bit (IPv4) or 128-bit (IPv6) identifier for an interface. **End-to-end**: unchanged across the whole path, absent NAT.
**Example:** `142.250.183.14`. The prefix `10.0.0.0/8` covers 16.7M addresses.
**Why it matters here:** IPs define *who talks to whom*. That is the raw material for any graph representation we might build — nodes and edges come from address pairs.

### MAC addresses
**Simple:** A 48-bit identifier meaningful only on a single link. **Rewritten at every router hop.**
**Example:** `00:1a:2b:3c:4d:5e`.
**Why it matters here:** Mostly as a warning. MACs tell you nothing about end-to-end relationships. Build a graph from MACs and you get a per-segment picture, not a communication picture. Use IPs for communication structure.

### TCP
**Simple:** A connection-oriented transport giving the application a reliable, ordered byte stream, which **regulates its own sending rate based on inferred congestion**.
**Example:** 3-way handshake (SYN, SYN-ACK, ACK), then data with sequence numbers and ACKs. On loss, the sender shrinks its congestion window and slows down.

**Why it matters here — the single most important item in Part 1.** TCP makes observed throughput a **closed-loop, endogenous** quantity. What you measure on a link is not "how much the user wanted to send"; it is the *equilibrium of demand meeting capacity under feedback*. A saturated link reads ~100% utilization whether offered load is 1.01× or 5× capacity. Our prediction target is therefore **a measurement of an outcome, not a measurement of demand**, and we must say so explicitly in writing. Ignoring this is how people produce beautiful forecasts of a quantity that is physically pinned to a ceiling.

### UDP
**Simple:** A connectionless transport. Send a datagram; no reliability, no ordering, **no built-in rate control**.
**Example:** DNS queries; QUIC (which reimplements reliability and congestion control in userspace over UDP); real-time voice and video.
**Why it matters here:** UDP flows are closer to open-loop, so their observed rate is closer to true demand. A network whose TCP/UDP mix shifts has a shifting relationship between demand and measurement — a realistic, fully controllable source of behavioural drift for our experiments.

### Ports
**Simple:** A 16-bit number identifying which socket on a host a packet belongs to.
**Example:** `443` = HTTPS, `53` = DNS, `22` = SSH. Clients use high ephemeral ports.
**Why it matters here:** Ports are the cheapest proxy for "which application". Injecting "a new application" in our testbed operationally means "traffic appears on a port number never seen before" — an *unseen categorical feature value*, which is a concrete and controllable form of distribution shift.

### Flows
**Simple:** All packets sharing the same **5-tuple** — (src IP, dst IP, src port, dst port, protocol) — usually within a timeout window.
**Example:** One HTTPS connection from `10.0.0.5:51234` to `142.250.183.14:443`.
**Why it matters here:** The flow is the standard unit of operational telemetry. It sits between packets (too much data) and link counters (too little detail), and it is the natural source of graph *edges*.

### Throughput
**Simple:** Bytes actually delivered per unit time — an **achieved** rate. Distinguish from **goodput** (useful application bytes, excluding retransmissions and headers).
**Example:** A link carries 400 Mb in 1 s → 400 Mbps.
**Why it matters here:** Our leading candidate prediction target. Cheap, unambiguous, universally instrumented.

### Bandwidth / capacity
**Simple:** The **maximum** rate a link can carry. A static property.
**Example:** 1 Gbps.
**Why it matters here:** It is the normaliser — raw byte counts across links of different capacity aren't comparable, utilization is. It is also the hard ceiling that makes throughput truncated and non-linear near saturation.

### Latency
**Simple:** Time for a packet to get from A to B. Four additive components: `propagation` (distance ÷ signal speed — fixed) + `transmission` (packet size ÷ link rate — fixed per size) + `queuing` (waiting behind other packets — **variable**) + `processing` (tiny).
**Example:** 20 ms RTT to a nearby CDN; 180 ms across an ocean.
**Why it matters here:** Only the *queuing* term carries load information, and it is the only term that moves. Latency is therefore a genuine load signal — but noisy, heavy-tailed, and requiring either clock synchronisation (one-way) or active probing (RTT). That measurement cost is why I do not recommend it as our first target.

### Jitter
**Simple:** Variation in latency across packets of the same flow.
**Example:** Packets arriving 20, 23, 19, 45, 21 ms apart.
**Why it matters here:** Jitter is essentially a *derivative* of queue occupancy, so it is an early-warning congestion signal. Potentially a useful input feature; a poor prediction target (its definition varies and it is very noisy).

### Packet loss
**Simple:** Packets that never arrive. Overwhelmingly caused by **buffer overflow at a congested egress interface**; also by bit errors (mostly wireless) and explicit policing.
**Example:** 0.1% loss on a congested uplink.
**Why it matters here:** The classic congestion indicator, but a **terrible first prediction target**: it is zero almost all the time, then spikes. Near-zero variance plus extreme sparsity makes regression metrics meaningless and makes every model look excellent by predicting zero forever. Revisit it later as an extreme-event/classification problem, if at all.

### Congestion
**Simple:** Offered load exceeds available capacity somewhere, so queues build and eventually overflow.
**Example:** Three 1 Gbps hosts all sending toward one 1 Gbps uplink.
**Why it matters here:** Congestion is a **derived judgement, not a measurement**. There is no `congestion` counter on any device. If we ever "predict congestion", we are predicting a threshold *we chose* on a quantity we measured. State that explicitly; never let it masquerade as a first-class observable.

### Link utilization
**Simple:** `utilization = bytes_in_interval / (capacity × interval)` — a dimensionless fraction in [0, 1].
**Example:** 450 MB over 10 s on a 1 Gbps link → (450 × 8) Mb ÷ (1000 Mb/s × 10 s) = 36%.
**Why it matters here:** Capacity-normalised, comparable across heterogeneous links, bounded, and directly derivable from interface counters. **This is my recommended prediction target.**

### Network topology
**Simple:** The graph of which devices connect to which over which links. Note there are several *different* topologies in the same network: the **physical** one, the **L2** one (after spanning tree prunes loops), and the **L3/routing** one (the paths traffic actually takes).
**Example:** A 3-tier datacenter: hosts → leaf switches → spine switches.
**Why it matters here:** Topology is the candidate graph structure for a GNN. But *which* topology? The physical graph is not the graph traffic flows on. Getting this wrong invalidates any graph model. We must define which topology we mean, in writing, before building anything.

### Routing
**Simple:** The control-plane process of computing forwarding tables. Intra-domain: OSPF / IS-IS (link-state, shortest path over configured weights). Inter-domain: BGP (policy-driven). **ECMP** splits traffic across equal-cost paths by hashing the 5-tuple.
**Example:** A link fails; OSPF reconverges in about a second; traffic shifts to a backup path.
**Why it matters here:** Routing is the *mechanism* by which topology change becomes traffic change. A link failure is not primarily "one link goes to zero" — it is "that load reappears, redistributed, on other links, near-instantaneously, as a step change." That is a sharp, well-defined, injectable drift event with a known ground-truth cause and timestamp. It is probably our single best experimental perturbation.

### Network telemetry
**Simple:** Measurements that devices and collectors produce and export about themselves and the traffic they carry.
**Example:** An interface byte counter polled every 30 s; a flow record exported when a connection closes.
**Why it matters here:** Telemetry is our **X**. The entire research problem is what happens when X becomes partial, delayed, sampled, or noisy.

### Network monitoring
**Simple:** Collecting a **predefined** set of metrics and alerting on **predefined** thresholds. You decided in advance what questions you would ask.
**Example:** Page me if any link exceeds 80% for five minutes.
**Why it matters here:** Our data collection is monitoring. Its predefined-ness is precisely the limitation that creates structural blind spots.

### Network observability
**Simple:** The degree to which internal state can be **inferred** from external outputs. A property of the system, not a product you buy. Borrowed loosely from control theory: a system is observable if its state can be reconstructed from its outputs over a finite window.
**Example:** With per-interface counters you can infer link load; you *cannot* infer which host caused it. The system is observable with respect to load, unobservable with respect to attribution.
**Why it matters here:** This is the project's title concept, and you should use it in the strict sense above, not the marketing sense. Our framing is: **treat the degree of observability as an experimental variable we sweep, rather than a fixed condition we suffer under.**

---

## 2. What actually happens when an application communicates

Concretely: laptop `10.0.0.5` streams video from a CDN edge at `142.250.183.14`.

**1. Name resolution.** The browser asks DNS for the hostname — a small UDP exchange on port 53 (or DNS-over-HTTPS on 443). It gets back an IP, typically of a *nearby CDN edge*, not the origin server. Already relevant to us: the same logical service can resolve to a different server IP between sessions, changing the observed communication graph with no change in user behaviour at all.

**2. Connection setup.** TCP 3-way handshake to `142.250.183.14:443`, then a TLS handshake. (Increasingly this is QUIC: TLS-equivalent security over UDP/443, fusing both steps.) Everything after this point is **encrypted**. The network sees *that* you talk to that IP, how much, and when — but not what.

**3. The adaptive-bitrate request loop.** Modern streaming (DASH/HLS) chops video into segments of ~2–10 s, each encoded at several bitrates. The player repeatedly estimates available throughput, checks its playback buffer, chooses a bitrate, and issues an HTTP GET for the next segment. **Traffic is therefore bursty and closed-loop:** a few seconds of intense transfer, then idle while the buffer drains.

**4. Segmentation and encapsulation.** The server's response is a byte stream. TCP cuts it into segments ≤ MSS (~1460 B); each gets a TCP header, then an IP header, then a link-layer frame header for the first hop.

**5. Forwarding, hop by hop.** At each router: longest-prefix-match lookup on the destination IP → choose egress interface → decrement TTL → rewrite the L2 header with the *next hop's* MAC → enqueue on the egress interface's queue → transmit.

**6. Queuing — where all the interesting physics lives.** If packets arrive at an egress interface faster than it can transmit them, the queue grows. Growing queue = growing latency. Full queue = drops.

**7. The feedback loop closes.** The client's ACKs report loss and delay back to the server. TCP shrinks its congestion window, so the server slows. The player observes lower throughput and requests a *lower bitrate* for the next segment. Less traffic. The queue drains.

> **The consequence that governs this whole project:** measured link load at time *t* is the *output of a control loop*, not an exogenous input. It is bounded above by capacity, it is self-correcting, and interventions we make (dropping packets, failing a link) change the very quantity we are trying to predict. Every claim we make about "predicting traffic" must be honest that we are predicting a closed-loop observable.

### What could be observed, at each level

| Level | What you see | Typical volume | Typical mechanism |
|---|---|---|---|
| **Packet** | Every header, timing to µs, optionally payload | Enormous (GB/min per Gbps link) | `tcpdump` / PCAP, SPAN port |
| **Flow** | Per-5-tuple: bytes, packets, start/end, TCP flags | Moderate (KB–MB/min) | NetFlow / IPFIX / conntrack |
| **Host** | Per-process sockets, app metrics, CPU, NIC counters | Small | eBPF agents, `/proc/net/dev`, node exporters |
| **Link / interface** | Cumulative in/out bytes, packets, errors, discards, queue depth | Tiny (tens of bytes per poll) | SNMP, gNMI streaming, `ethtool -S` |
| **Application** | Request latency, chosen bitrate, rebuffer events, error rates | Small, but needs app cooperation | App instrumentation, OpenTelemetry |
| **Topology / control plane** | Adjacencies, link state, routing tables, interface up/down | Tiny, event-driven | LLDP, OSPF/BGP feeds, controller API, syslog |

### Tradeoffs between these levels

- **Fidelity vs volume.** Packet level answers every question and is unaffordable at scale. Link level answers few questions and is free. Flow level is the usual compromise and is where most real operational data lives.
- **Fidelity vs privacy and legality.** Payload capture is often prohibited outright; even flow records are personal data in many jurisdictions. Link counters are anonymous by construction. **This is a real reason telemetry is incomplete in practice, not a hypothetical one.**
- **Encryption caps the ceiling.** With TLS/QUIC, even full packet capture cannot recover application semantics. "More telemetry" therefore does *not* monotonically buy more understanding.
- **Deployability.** Link counters exist on effectively every managed device built in the last thirty years. Per-packet in-band telemetry needs programmable switches. A method that only works with exotic telemetry is a method nobody can run.
- **Attribution vs aggregation, and its irreversibility.** Aggregating upward destroys attribution permanently. You can always compute link load from packets; you can never recover flows from link counters. **Our degradation experiments must respect this directionality** — it is what makes "incomplete observability" a structural problem rather than a data-cleaning problem.

---

## 3. Network telemetry in detail

**Telemetry** = measurements a device or collector produces about itself and the traffic it handles, exported elsewhere for storage and analysis.

Networks generate it because operators must answer four questions they cannot answer by inspecting the configuration: *Is it up? Is it fast enough? Who is using it? What changed?*

### The sources

- **PCAP / packet capture.** A timestamped copy of raw packets, via `tcpdump`/`libpcap` on a host or a switch SPAN/mirror port. Complete but enormous — and on a busy link the *capture host itself* drops packets, so your "ground truth" has holes.
- **NetFlow / IPFIX.** NetFlow (Cisco-origin) and its IETF standardisation **IPFIX** export one record per flow: 5-tuple, byte and packet counts, start/end timestamps, TCP flags, ingress/egress interface, sometimes next-hop and AS. Records are exported when a flow ends *or* when an active timeout fires — so **records arrive late, and long flows are reported in chunks.**
- **sFlow.** Different in kind: 1-in-N *packet sampling* plus periodic counter export. Statistically unbiased in the mean, but very noisy for small flows, and estimate variance grows with N.
- **SNMP.** The oldest and most universal mechanism. A collector **polls** each device for named counters (OIDs). The key ones are `ifInOctets`/`ifOutOctets` (32-bit, and they **wrap**, a real source of corrupted samples) and the 64-bit `ifHCInOctets`/`ifHCOutOctets`. Counters are **cumulative**, so you must difference consecutive polls to get a rate — which means **one missed poll corrupts two intervals, not one.** Remember this; it is the difference between a toy missingness model and a realistic one.
- **Streaming telemetry (gNMI / NETCONF+YANG).** Push-based: subscribe once, the device streams updates at sub-second intervals. Lower overhead and better timestamps; far less common on older gear.
- **In-band network telemetry (INT / P4).** Packets carry per-hop queue depth and timestamps inserted by the switches themselves. Extremely high fidelity; requires programmable data planes; adds per-packet overhead. Research-grade and rare in production.
- **Interface statistics generally.** Beyond octets: packet counts, error counts, **discard counts**, queue depth, CPU/memory. Discards are the closest thing to a free, direct congestion measurement you will get.
- **Logs (syslog, event streams).** Semi-structured text events: interface up/down, protocol adjacency changes, configuration commits, hardware faults. **Asynchronous and event-driven, not periodic.** They are the ground truth for *why* something changed, which makes them our best source of drift labels.
- **Latency measurements.** Almost always **active**: inject probes and time them (ICMP `ping`, UDP probes, TWAMP/OWAMP, path discovery via `traceroute`). Passive one-way latency needs synchronised clocks (PTP/NTP) at precision you usually don't have. Note the awkwardness: **latency is measured by adding traffic**, perturbing the thing being measured.
- **Flow records — what is actually inside one.** Minimally: src/dst IP, src/dst port, protocol, byte count, packet count, first/last timestamp, ingress/egress interface index, union of TCP flags, ToS/DSCP. Note what is *absent*: no payload, no per-packet timing, no intra-flow rate profile. A 10-second flow reported as "4 MB" might have been perfectly smooth or a single 50 ms burst — **and the record cannot tell you which.** That is intrinsic, permanent incomplete observability, not a collection failure.

### Comparison

| Telemetry source | What it tells us | Granularity | Advantages | Limitations | Useful for our project? |
|---|---|---|---|---|---|
| **PCAP** | Everything on the wire: headers, exact timing, sizes | Per-packet, µs | Highest fidelity; every other source can be derived from it | Enormous volume; capture host drops under load; privacy/legal limits; payload encrypted anyway | **Yes — as offline ground truth only.** Capture once in the testbed, derive all other views from it. Never a live model input. |
| **NetFlow / IPFIX** | Who talked to whom, how much, when | Per-flow, seconds | Realistic (what operators actually have); yields communication structure → graph edges | Late and chunked export; no intra-flow rate shape; heavy when there are many small flows | **Yes — the realistic mid-tier input**, and the natural source of a communication graph if we ever need one |
| **sFlow** | Sampled packets + interface counters | 1-in-N packets | Low overhead; scales to high rates; standardised | Noisy for small flows; needs N-scaling to estimate volume; variance grows with N | **Yes — it *is* a built-in form of partial observability.** Sampling rate N is a natural experimental knob. |
| **SNMP counters** | Cumulative bytes/packets/errors per interface | Per-interface, 30–300 s poll | Universal; tiny volume; unambiguous; anonymous by construction | Coarse in time; cumulative (a missed poll corrupts two intervals); 32-bit wrap; polling costs device CPU | **Yes — primary input and primary target.** The most defensible choice for a first prototype. |
| **gNMI streaming** | The same counters, pushed | Per-interface, 100 ms–10 s | Finer-grained, better timestamps, lower overhead | Limited device support; more complex pipeline | Optional. Use only if the emulator supports it cheaply. |
| **INT / P4** | Per-hop queue depth and per-packet delay | Per-packet, per-hop | Directly measures the congestion mechanism itself | Needs programmable hardware; per-packet overhead; rare | **No for now.** Out of scope; note as future work. |
| **Logs / syslog** | Discrete events: link down, adjacency loss, config change | Event-driven | The *causal explanation* for step changes | Unstructured; inconsistent; can themselves be lost | **Yes — as drift ground-truth labels**, not as model features. Essential for measuring detection delay. |
| **Active probes (ping/TWAMP)** | End-to-end or per-hop delay and loss | Per-probe, 1 s–1 min | Directly measures user-perceived quality | Adds load; probes may take a different path than real traffic; ICMP is deprioritised by routers so it can mislead; one-way needs clock sync | Secondary input feature; **not the first prediction target** |
| **Host / app metrics** | Application-level quality of experience, socket state | Per-request | Ground truth for "does the user actually care?" | Requires app cooperation; unavailable for third-party traffic | Useful in a testbed where we control the apps; do not build the core method around it |
| **Topology / controller state** | Adjacency graph, routing tables | Event-driven | Defines the graph; identifies reroute events | Often stale; the control-plane view is not always the actual forwarding behaviour | **Yes — required** if we ever justify a graph model, and required to label topology-change drift |

### The design decision this table forces, and we make it now

**Capture full PCAP in the emulator as immutable ground truth, then derive SNMP-style interface counters and IPFIX-style flow records from it offline.**

Then every observability degradation becomes a *deterministic, reproducible transformation of a fixed ground-truth log* — a mask we apply, with a seed — rather than an accident of collection we cannot repeat. This gives us:

1. Ground truth to evaluate against even when the model's inputs are 60% missing.
2. Byte-identical reproducibility across missingness regimes, so differences in results are attributable to the treatment and nothing else.
3. The ability to run a **factorial design** (missingness level × missingness mechanism × drift type) over a single expensive capture rather than one capture per cell.

This is the single most important experimental-design decision in the project, and it belongs here in Stage 0, before any code exists.
