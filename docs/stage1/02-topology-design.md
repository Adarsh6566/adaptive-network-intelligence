# Stage 1 — Part B: Topology Design

Covers Part 3. Three candidates, then a recommendation, then the routing decision that the topology forces.

---

## What the topology has to support

From Stage 0, the topology must make all of these *possible and observable*:

1. **Multiple monitored links** — enough that the forecasting problem is genuinely multivariate (target: 10–16 directed link series).
2. **Different utilization across links** — if every link carries the same load, there is no spatial structure to learn.
3. **Spatial relationships** — some links must share traffic so their utilizations correlate, and some must not, so the correlation matrix has structure rather than being all-ones or all-zeros.
4. **Congestion** — a deliberate bottleneck the traffic can actually saturate.
5. **Alternate paths** — at least two, ideally three, routes between a significant source–destination pair.
6. **Routing change without topology change** — the "nasty realistic case" from Stage 0.
7. **Link failure the network survives** — otherwise failure just means "everything stops," which teaches nothing.

And it must be small enough that you can hold the whole thing in your head and hand-verify any number the pipeline produces. That last requirement is not a comfort; it is what lets you catch bugs.

---

## Candidate 1 — Dumbbell

```
  h1 ─┐                     ┌─ h4
  h2 ─┼─ S1 ═══════════ S2 ─┼─ h5
  h3 ─┘    (bottleneck)     └─ h6
```

**Nodes:** 2 switches, 6 hosts.
**Links:** 6 access (100 Mbps, 1 ms) + 1 core (20 Mbps, 10 ms).
**Monitored:** 7 bidirectional = 14 directed, but only 1 is interesting.
**Paths:** exactly one, for every pair.

**Enables:** congestion (trivially — everything funnels through one link), TCP fairness dynamics, incast, clean validation of the capture pipeline.

**Cannot demonstrate:** alternate paths, routing change, survivable link failure, or any non-trivial spatial structure. The correlation matrix is degenerate: every access link's utilization is a component of the core link's, so correlations are near 1 by construction. A "graph model" on this topology is meaningless.

**Verdict:** *Not the experimental topology — but build it first anyway, as the pipeline test fixture.* With one bottleneck and known CBR sources you can verify by hand that captured bytes, derived counters, and computed utilization all agree. Debug the plumbing here, then move to the real topology. This is worth an afternoon and will save a week.

---

## Candidate 2 — Diamond

```
          R2
        /    \
  h1 ─ R1      R4 ─ h3
        \    /
          R3
```

**Nodes:** 4 routers, 2+ hosts.
**Links:** 4 core + access.
**Monitored:** 4 bidirectional = 8 directed.
**Paths R1→R4:** two, disjoint (via R2, via R3).

**Enables:** alternate paths, routing change (shift traffic from the R2 path to the R3 path by changing a route), survivable link failure, non-trivial correlation (R1–R2 correlates with R2–R4, not with R1–R3).

**Cannot demonstrate:** much depth. With 8 directed series the multivariate forecasting problem is small, and with only two paths the failure and reroute cases are nearly the same event. Every router is either pure source/sink or pure transit — no node is both, so there is no "transit link that also carries local traffic," which is where the interesting correlation structure in real networks comes from.

**Verdict:** the minimum viable research topology. Correct in structure, thin in content.

---

## Candidate 3 — Leaf-spine (2 spine, 4 leaf)

```
       SP1        SP2
      / | \ \    / / | \
    L1  L2  L3  L4   (each leaf → both spines)
```

**Nodes:** 6 switches + hosts per leaf.
**Links:** 8 core.
**Paths:** two equal-cost paths between any leaf pair, selected by ECMP hashing.

**Enables:** realistic datacenter structure, rich symmetry, 16 directed core series, genuine multi-path.

**Cannot demonstrate — and this is why I reject it for V1:** controlled routing. **ECMP assigns flows to paths by hashing the 5-tuple, and the hash is opaque to you.** Which path a given flow takes is effectively random, varies with kernel version, and changes when a flow's ephemeral port changes. That means:
- You cannot state "at time T I moved traffic from path A to path B," because you did not choose the path in the first place.
- Run-to-run variance increases, because different ephemeral ports → different hash → different link loads.
- Your ground-truth event label for a routing change becomes approximate.

The symmetry is also a liability: in a symmetric fabric, all core links look statistically alike, which is the opposite of the "different utilization across links" requirement.

**Verdict:** rejected for V1 on controllability grounds. ECMP is a legitimate future research direction — *"does hash-based multipath make drift harder to detect?"* is a real question — but it introduces uncontrolled variance at exactly the stage where you need control most.

---

## Recommended V1 topology — "Diamond-plus"

Candidate 2, extended with a third path and an asymmetric bottleneck, and with one router that is both transit and source.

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

Written out unambiguously:

**Routers:** R1, R2, R3, R4, R5

**Core links (the monitored set — 6 bidirectional, 12 directed series):**

| id | endpoints | capacity | delay | role |
|---|---|---|---|---|
| `c1` | R1–R2 | 20 Mbps | 10 ms | primary path, leg 1 |
| `c2` | R2–R4 | 20 Mbps | 10 ms | primary path, leg 2 |
| `c3` | R1–R3 | 20 Mbps | 10 ms | secondary path, leg 1 |
| `c4` | R3–R4 | **10 Mbps** | 10 ms | **deliberate bottleneck**, secondary path leg 2 |
| `c5` | R1–R5 | 20 Mbps | 25 ms | tertiary path, leg 1 (long) |
| `c6` | R5–R4 | 20 Mbps | 25 ms | tertiary path, leg 2 (long) |

**Access links (not the prediction target, but monitored):** 100 Mbps, 1 ms.
- h1, h2 → R1
- h3, h4 → R4
- h5 → R3   ← **R3 is transit *and* a traffic source. This is the node that creates interesting correlation structure.**

**Paths R1 → R4:**
- via R2: 20 ms, 20 Mbps min capacity
- via R3: 20 ms, **10 Mbps** min capacity
- via R5: 50 ms, 20 Mbps min capacity

### Why this specific design

**The capacities are deliberately unequal.** `c4` at 10 Mbps is half of everything else. That single asymmetry does a lot of work:
- It creates a bottleneck whose location you know in advance.
- It makes the three paths genuinely different, not interchangeable.
- **When `c1` fails and traffic reroutes onto the R3 path, it lands on a link half the size — so a link failure causes congestion on a link that did not fail.** That is precisely the spatially-structured, non-local step change Stage 0 asked for, and it is the kind of event where a naive per-link model should fail and a structure-aware one might not. It is the best single test case in the whole testbed.

**The delays are deliberately unequal.** The R5 path at 50 ms is long enough that TCP behaves measurably differently on it (larger bandwidth-delay product, slower recovery), so "same capacity, different path" is not the same experiment twice.

**h5 on R3 is the least obvious and most valuable choice.** It means `c3` and `c4` carry *both* transit traffic (R1→R4 rerouted) and local traffic (h5→anywhere). Their utilization is therefore a sum of two processes with different drivers. That is what makes:
- the cross-link correlation matrix non-trivial,
- a reroute event partially masked by local traffic (harder to detect — good),
- and per-link univariate models genuinely worse than multivariate ones, if anything is.

Without a node like h5, every link's load is explained by one source and the problem is close to trivial.

**Twelve directed core series** is the right dimensionality: large enough that "multivariate" means something and a correlation matrix has structure, small enough that you can print it and read it.

**Five routers plus five hosts** is ten namespaces. Trivial CPU load.

### The capacity decision, stated explicitly

Core links are **10–20 Mbps, not 1 Gbps**, and this is deliberate.

The prediction target is **utilization**, a ratio in [0,1]. A link at 40% utilization has the same normalized dynamics whether it is 20 Mbps or 10 Gbps. But the cost of running it does not:

| | 1 Gbps core | 20 Mbps core |
|---|---|---|
| Aggregate offered load | ~2–3 Gbps | ~50 Mbps |
| Mininet fidelity | marginal — at or past the envelope | comfortably inside |
| CPU contention risk | high | negligible |
| PCAP volume (header-only, 6 links, 8 h) | ~400 GB | **~9 GB** |
| `tcpdump` drop risk | significant | near zero |

Same science, ~40× less data, and the CPU-contention threat to validity from `01-testbed-concepts.md` §2 largely disappears. Keep packet sizes realistic (1500 B MTU); at 20 Mbps and 40% utilization that is still ~670 packets/second per link, so a 10-second bin contains ~6,700 packets — plenty for the law of large numbers to apply and for flow records to be meaningful.

**Do not scale down further.** Below ~5 Mbps, per-bin packet counts get small enough that quantization noise starts to dominate the signal you are trying to forecast.

---

## The routing decision

The topology has three paths. Something must choose between them. Three ways:

**Option A — Static routes.** Each router gets an explicit routing table (`ip route add 10.0.4.0/24 via 10.0.12.2`). A "routing change" is you rewriting the table at a time you choose.

**Option B — A real IGP (FRRouting / OSPF in each namespace).** Routers run a real link-state protocol, exchange hellos, detect failures, and reconverge on their own.

**Option C — OpenFlow controller (Ryu/POX) pushing rules to OVS.** Centralized, programmable forwarding.

### Recommendation for V1: static routes

This will look like the least realistic choice. It is the right one, for a reason worth internalising:

> **Protocol convergence timing is an uncontrolled variable.** With OSPF, a link failure produces a reroute at some time determined by hello intervals, dead timers, SPF hold-downs, and scheduling jitter. You would not know exactly when the routing changed — you would have to *infer* it from the telemetry. But inferring when something changed from telemetry **is the thing we are trying to evaluate.** Using an inferred quantity as a ground-truth label is circular.

With static routes, the event log records: `t=1847.302, routing_version 3→4, c1 path withdrawn, c3 path installed`. That is a label, not an estimate.

Better still, static routing lets you make **convergence delay an explicit experimental parameter.** Script a link failure as two logged events:

```
t = T           link c1 down          (carrier lost, packets to that next-hop blackhole)
t = T + Δ_conv  backup routes installed (traffic appears on c3/c4)
```

Now `Δ_conv` is a knob. You can run the same failure with Δ_conv ∈ {0.5 s, 2 s, 10 s} and ask how detection and adaptation respond to the length of the blackhole — a genuinely interesting question that a real IGP would answer only at whatever value its timers happened to produce.

**This is a case where less realism produces better science.** Say so in the write-up rather than apologising for it.

**When to revisit:** if a later research question becomes "how does a detector behave during real protocol convergence, including micro-loops and transient blackholes?", then FRRouting becomes necessary. That is a Version 2 question. Note it, do not build it.

**Why not OpenFlow:** it would work, and it is very scriptable. But it makes the network behave unlike a conventional IP network (flow-table semantics, controller round-trips on table miss, reactive vs proactive installation), adds a process that can itself fail and confound results, and buys nothing that static routes do not already give us.

### Practical note on implementation shape

Mininet has a standard pattern for this (`examples/linuxrouter.py`): a `Node` subclass with `sysctl -w net.ipv4.ip_forward=1`, one subnet per link, and explicit `ip route` entries. Each router is just a namespace with forwarding enabled. Hosts get a default route to their attached router.

Disable ECMP explicitly. Do not install multipath routes. One destination prefix, one next hop, always — so that at any instant you can state with certainty which link a given flow is on. If you want traffic on two paths simultaneously, achieve it by giving *different destination prefixes* different next hops, which is deterministic and inspectable, rather than by hashing.

---

## What to build first

1. **The dumbbell (Candidate 1)** as a throwaway fixture — verify that captured bytes, derived counters, and computed utilization all agree to within a fraction of a percent on known CBR traffic.
2. **Diamond-plus with static routes**, no traffic — verify every host can reach every host, and that `traceroute` shows the path you intended.
3. Only then, traffic.

Step 2 sounds trivial and is where most of the debugging time actually goes. A subnet typo produces a topology that mostly works, which is worse than one that does not work at all.
