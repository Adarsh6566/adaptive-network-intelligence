# Diamond-plus Topology — Build and Validation

**Status: PASS (14/14)** on all three routing profiles.
**Artifacts:** `experiments/runs/diamondplus_topo_20260925T083049Z/` (primary) plus `..._alt_r3` and `..._alt_r5`.

Topology only — no research workload, no events, no degradation. The point is to understand and verify the network before putting an experimental workload on it.

---

## 1. Nodes and interfaces

**5 routers** (Linux network namespaces with `net.ipv4.ip_forward=1`), **5 hosts**, **6 core links**, **5 access links**, **22 interfaces**. There is **no switch** — hosts attach directly to router interfaces and LinuxBridge is not used.

Interface names are *assigned* deterministically (`R1-c1`, `R4-a3`, …) rather than left to Mininet's auto-numbering, then verified against the kernel. A name that encodes its link id makes every downstream artifact self-describing.

## 2. Addressing table

Core links are point-to-point `/30`s (`router_a` always `.1`, `router_b` always `.2`). Each host gets its own `/24`, so no router ever holds two interfaces in the same subnet. Host *N* is always `10.0.N.1`; its gateway is always `10.0.N.254`.

| Link | Node | Interface | IP | Subnet | Peer | Mbps | Delay |
|---|---|---|---|---|---|---|---|
| c1 | R1 | `R1-c1` | 10.100.1.1/30 | 10.100.1.0/30 | R2 | 20 | 10 ms |
| c1 | R2 | `R2-c1` | 10.100.1.2/30 | 10.100.1.0/30 | R1 | 20 | 10 ms |
| c2 | R2 | `R2-c2` | 10.100.2.1/30 | 10.100.2.0/30 | R4 | 20 | 10 ms |
| c2 | R4 | `R4-c2` | 10.100.2.2/30 | 10.100.2.0/30 | R2 | 20 | 10 ms |
| c3 | R1 | `R1-c3` | 10.100.3.1/30 | 10.100.3.0/30 | R3 | 20 | 10 ms |
| c3 | R3 | `R3-c3` | 10.100.3.2/30 | 10.100.3.0/30 | R1 | 20 | 10 ms |
| **c4** | R3 | `R3-c4` | 10.100.4.1/30 | 10.100.4.0/30 | R4 | **10** | 10 ms |
| **c4** | R4 | `R4-c4` | 10.100.4.2/30 | 10.100.4.0/30 | R3 | **10** | 10 ms |
| c5 | R1 | `R1-c5` | 10.100.5.1/30 | 10.100.5.0/30 | R5 | 20 | 25 ms |
| c5 | R5 | `R5-c5` | 10.100.5.2/30 | 10.100.5.0/30 | R1 | 20 | 25 ms |
| c6 | R5 | `R5-c6` | 10.100.6.1/30 | 10.100.6.0/30 | R4 | 20 | 25 ms |
| c6 | R4 | `R4-c6` | 10.100.6.2/30 | 10.100.6.0/30 | R5 | 20 | 25 ms |
| a1 | h1 | `h1-eth0` | 10.0.1.1/24 | 10.0.1.0/24 | R1 | 100 | 1 ms |
| a1 | R1 | `R1-a1` | 10.0.1.254/24 | 10.0.1.0/24 | h1 | 100 | 1 ms |
| a2 | h2 | `h2-eth0` | 10.0.2.1/24 | 10.0.2.0/24 | R1 | 100 | 1 ms |
| a2 | R1 | `R1-a2` | 10.0.2.254/24 | 10.0.2.0/24 | h2 | 100 | 1 ms |
| a3 | h3 | `h3-eth0` | 10.0.3.1/24 | 10.0.3.0/24 | R4 | 100 | 1 ms |
| a3 | R4 | `R4-a3` | 10.0.3.254/24 | 10.0.3.0/24 | h3 | 100 | 1 ms |
| a4 | h4 | `h4-eth0` | 10.0.4.1/24 | 10.0.4.0/24 | R4 | 100 | 1 ms |
| a4 | R4 | `R4-a4` | 10.0.4.254/24 | 10.0.4.0/24 | h4 | 100 | 1 ms |
| a5 | h5 | `h5-eth0` | 10.0.5.1/24 | 10.0.5.0/24 | R3 | 100 | 1 ms |
| a5 | R3 | `R3-a5` | 10.0.5.254/24 | 10.0.5.0/24 | h5 | 100 | 1 ms |

Every address was verified against the running kernel, not just the YAML.

## 3. Routing

Static routes only. A routing protocol's convergence timing is an *uncontrolled* variable, and we would have to infer from telemetry when a route changed — but inferring change from telemetry is precisely what this project evaluates.

**Exactly one profile is installed at a time.** Installing two would give the kernel equal-cost next hops and let it hash flows between them, and a hash-selected path is not a controlled path.

| Profile | Path | Character |
|---|---|---|
| **`primary_r2`** (active) | R1 → R2 → R4 | 20 Mbps throughout, 20 ms one-way |
| `alt_r3` | R1 → R3 → R4 | **crosses the 10 Mbps c4 bottleneck**, 20 ms one-way |
| `alt_r5` | R1 → R5 → R4 | 20 Mbps but 50 ms one-way |

`R1` routing table under `primary_r2` (verified from the kernel):

```
10.0.1.0/24    dev R1-a1  proto kernel scope link src 10.0.1.254
10.0.2.0/24    dev R1-a2  proto kernel scope link src 10.0.2.254
10.0.3.0/24    via 10.100.1.2 dev R1-c1      <- h3, via R2
10.0.4.0/24    via 10.100.1.2 dev R1-c1      <- h4, via R2
10.0.5.0/24    via 10.100.3.2 dev R1-c3      <- h5 behind R3, one hop over c3
10.100.1.0/30  dev R1-c1 ...   10.100.3.0/30 dev R1-c3 ...   10.100.5.0/30 dev R1-c5 ...
```

All three alternates were brought up and **verified to work**, not merely to exist in config:

| Profile | h1→h3 forwarding path (walked via `ip route get`) | Return path |
|---|---|---|
| `primary_r2` | h1 → R1 → **R2** → R4 → h3 | h3 → R4 → R2 → R1 → h1 |
| `alt_r3` | h1 → R1 → **R3** → R4 → h3 | h3 → R4 → R3 → R1 → h1 |
| `alt_r5` | h1 → R1 → **R5** → R4 → h3 | h3 → R4 → R5 → R1 → h1 |

`h5 → h3` stays `h5 → R3 → R4 → h3` under every profile — h5's traffic reaches R4 directly over c4 regardless of which R1↔R4 path is active. That is the "R3 is transit *and* source" property the topology was designed for: c3/c4 carry two processes with different drivers.

## 4. `tc` configuration, read back from the kernel

Verified on all **12** core interfaces (both ends of each link — TCLink shapes both):

| Link | Configured | Kernel reports (both interfaces) |
|---|---|---|
| c1 | 20 Mbps / 10 ms | `20.0Mbit / 10.0ms` |
| c2 | 20 Mbps / 10 ms | `20.0Mbit / 10.0ms` |
| c3 | 20 Mbps / 10 ms | `20.0Mbit / 10.0ms` |
| **c4** | **10 Mbps** / 10 ms | **`10.0Mbit / 10.0ms`** |
| c5 | 20 Mbps / 25 ms | `20.0Mbit / 25.0ms` |
| c6 | 20 Mbps / 25 ms | `20.0Mbit / 25.0ms` |

## 5. Connectivity and latency

**18 directed host pairs, 0% loss, on every profile.** Pairs: h1↔h3, h1↔h4, h2↔h3, h2↔h4, h5↔h3, h5↔h4, h1↔h5, h1↔h2, h3↔h4.

RTT minima match the arithmetic exactly. Expected RTT = 2 × (sum of shaped egress delays one way), since TCLink shapes both interfaces and netem acts on egress:

| Pair | Profile | Theoretical | **Measured min** | avg | max |
|---|---|---|---|---|---|
| h1→h3 | `primary_r2` | 2×(1+10+10+1) = **44 ms** | **44.201** | 51.764 | 89.209 |
| h1→h3 | `alt_r3` | **44 ms** | **44.287** | 51.740 | 88.612 |
| h1→h3 | `alt_r5` | 2×(1+25+25+1) = **104 ms** | **104.297** | 121.727 | 208.585 |
| h5→h3 | any | 2×(1+10+1) = **24 ms** | **24.17–24.18** | — | — |
| h1→h2 | any | 2×(1+1) = **4 ms** | **4.105–4.118** | — | — |

**Why avg exceeds min.** The first probe of each pair also pays for ARP resolution at every hop, so `max ≈ 2 × min` (89.2 vs 44.2). Averaged over a few probes that lifts the mean by ~1.34×. `min` is the clean propagation figure, and it matches the configuration to within 0.3 ms. `ping_count` was raised from 3 to 6 and the validator now records min/avg/max rather than avg alone.

## 6. Known limitations

**Implemented now:** topology, addressing, static routing with three verified profiles, TCLink shaping on core and access links, `ip_forward`, interface/address/tc/connectivity/path validation, artifact writing, clean teardown.

**Deliberately deferred to the next step:** the three-flow controlled workload and Run 1 calibration; the 5-layer realistic workload; the event scheduler (link failure, capacity change, routing change); missingness/degradation; flow records; ML.

**Genuinely open:**

- **HTB quantum warnings.** Mininet prints `sch_htb: quantum of class 50001 is big. Consider r2q change.` for the 100 Mbps access links — HTB's default `r2q=10` yields a large quantum at that rate. It is a warning, not an error, and access links are deliberately non-bottleneck, so it does not affect correctness at our rates. Left unchanged rather than tuned blind; revisit if access-link behaviour ever matters.
- **Over-capacity HTB enforcement** (open item #9 from Run 0-TC) is still untested. It will be exercised naturally when workload traffic is rerouted onto the 10 Mbps c4 under `alt_r3`.
- **Asymmetric routing is possible but not used.** Profiles set both directions consistently. If a future event changes only one direction, the return path will differ — that is a legitimate experiment, but it must be deliberate.
