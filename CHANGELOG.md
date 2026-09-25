# Changelog

Every change to this project, newest first. Each entry records what changed, why, and what evidence closed it.

Convention: bugs are recorded **with their wrong hypotheses**, not just their fixes. A wrong first guess that the data overturned is the most useful thing in an engineering log.

---

## 2026-09-25 — Raw captures brought into version control (reversal)

### `.gitignore`
- Removed the `*.pcap` / `*.pcapng` exclusion added earlier the same day. All 81 captures — **362.4 MB** — are now tracked.
- **Why the reversal:** the exclusion optimised for clone size, which is the wrong thing to optimise for here. The captures are the project's ground truth. Every byte-accounting result, every per-link attribution, the entire non-atomic-observer-skew investigation — all of it is checkable *only* against the raw packets. Committing the conclusions while leaving out the evidence makes the record unfalsifiable, which for a measurement project is worse than a large repository.
- **Cost, accepted knowingly:** a full clone is now ~372 MB, and pcaps neither diff nor delta-compress, so every future run adds its full size to history permanently. Git LFS is the migration path if that becomes painful. Largest single file is 30.9 MB, inside GitHub's 100 MB hard limit and below the 50 MB warning threshold.
- `.gitattributes` already marked `*.pcap binary`, verified with `git check-attr` before pushing: `text: unset, binary: set`. Git performs no conversion on them.

---

## 2026-09-25 — Version control and editor configuration

The project had **no version control at all** — ~3,300 lines of working apparatus, five stages of documentation and 19 run artifacts living in exactly one place, on a virtual disk, on one machine. A single `wsl --unregister` would have ended it.

### New files
- `.vscode/settings.json` — pins the interpreter to `/usr/bin/python3` and adds `/usr/lib/python3/dist-packages` to the analysis path, because Mininet is installed system-wide via apt and *not* in a venv. Excludes `raw/pcap/**` and `raw/counters_100ms/**` from search (a project-wide find otherwise crawls 362 MB), while deliberately leaving `manifest.yaml`, `env.json`, `validation.txt` and `link_attribution.json` searchable — cross-run grep over those is how runs get compared.
- `.vscode/tasks.json` — the four run commands as tasks. The **default** build task is the cheap topology check, not a full run: a 6-minute run that writes a ~300 MB immutable directory should not be one keystroke away from an accidental Ctrl+Shift+B.
- `.vscode/extensions.json` — recommends `ms-vscode-remote.remote-wsl`. Without it VS Code opens the project over a `\\wsl.localhost` share, with Windows Python and a PowerShell terminal, and every `mininet` / `fcntl` / `pwd` import resolves as an error.
- `.gitignore` — excludes `*.pcap` only: 362 MB across 81 files, **97% of the tree**. The captures stay on disk and are never deleted; they are simply not in version control. Everything needed to *interpret* a run is committed — resolved manifest, `env.json`, validation output, link attribution, the 100 ms counter series, capture and window statistics.
- `.gitattributes` — see below. This one is load-bearing.

### Bug caught before the first commit: EOL normalisation would have rewritten the artifacts

The first `.gitattributes` used a blanket `* text=auto eol=lf`. Staging then printed 28 warnings of the form *"CRLF will be replaced by LF the next time Git touches it"* — all of them against files under `experiments/runs/`.

The artifact CSVs are written by Python's `csv` module, which terminates lines with **CRLF** per RFC 4180. Blanket normalisation would have stored LF blobs, so any clone would contain artifacts differing byte-for-byte from the run that produced them, and the digests in `manifest.sha256` would have stopped meaning anything. The record would still *look* fine — which is what makes it dangerous.

Fixed with `experiments/runs/** -text`, disabling EOL conversion for that subtree while source and docs stay LF. Verified rather than assumed: SHA-256 of the staged blob compared against SHA-256 of the file on disk for 8 artifact CSVs — all identical — and the blob confirmed to still carry CRLF terminators while `run0.py` and `README.md` carry LF.

### Repository
`git init` (Linux git inside WSL, so file modes and line endings are native), 467 files, 10.1 MB staged. Pushed to **`Adarsh6566/adaptive-network-intelligence`**, private.

The push must be run by **Windows** git over `\\wsl.localhost`, not by git inside WSL: WSL still has no outbound TCP (confirmed again here — `/dev/tcp/github.com/443` times out), the same Trellix-related condition that forced the offline `.deb` install during environment setup. Commits are made inside WSL; only the network step crosses to Windows.

---

## 2026-09-25 — Documentation

### `README.md`, `CHANGELOG.md`, `INTERVIEW-PREP.md`
- Rewrote `README.md`: it still claimed "Stage 1, design only, no implementation", which was five stages stale.
- Added this changelog and an interview study guide.

---

## 2026-09-25 — Run 1: Diamond-plus calibration ✅ PASS 33/33

Three deterministic CBR UDP flows on the validated topology. **Per-link error ≤ 0.021%.**

### New files
- `configs/run1_diamond.yaml` — Run 1 config; `extends: diamond_plus.yaml` so the topology is defined once.
- `configs/run1_shakeout.yaml` — 5 s + 15 s variant; finds bugs in 25 s instead of 5.5 min.
- `code/run0/validate_run1.py` — per-link attribution validation (296 lines).

### Modified
- `manifest.py` — added `_derive_flows()` normalising traffic into a `flows` list (a bare `traffic:` block becomes a one-element list, so Run 0 configs keep working); derives per-flow expectations and a `link_expectations` map from each flow's *declared* `expected_core_links`. Added `_load_with_extends()` for config inheritance: mappings deep-merge, lists replace wholesale.
- `traffic.py` — multi-flow: one sender + one sink process per flow, per-flow stats files, offered-load rows tagged by flow. `sender_alive()` now means *every* sender is alive, because one dying mid-run would skew link accounting rather than merely reduce it. Added `_host_ip()` — a multi-interface node's `.IP()` is whichever interface Mininet happens to consider first.
- `run0.py` — topology class, expected interfaces and validator are now all selected from config, so one runner drives both Run 0 and Run 1. Multi-probe support. README builder made flow-aware.

### Bugs found by the 25-second shakeout
1. **tcpdump exited 1 on all 17 router interfaces.** `CaptureManager` was being handed `net.hosts`, which on Diamond-plus contains only h1–h5. Router interfaces fell through to a root-namespace `subprocess`, where `R1-c1` does not exist. Fixed by passing `net.node_lookup()`.
2. **`KeyError: 'sender'`** in the README builder, which still assumed a single `traffic` block.

### Investigation: PCAP vs counters, −1042 bytes on R2-c1
Two hypotheses were formed and **both were wrong**; the data settled it.

- *Hypothesis 1 — window boundary race.* Refuted: the last packet was 1.9 **seconds** before the window end, and the offset survived moving either boundary.
- *Hypothesis 2 — a packet captured but not counted.* Refuted: over the whole capture the two agreed **exactly** (diff = 0), with zero drops and zero errors on every interface.
- *Actual mechanism*, found by instrumenting the cumulative difference per counter sample: it **oscillates between 0, −1042 and −2084 throughout the run and returns to exactly 0**. The kernel counter increment and the libpcap timestamp for a packet are not atomic with respect to each other; at 750 pps a packet crosses c1 every 1.33 ms, so 0–2 packets always sit between "counted" and "captured". Whether a window boundary lands on a moment of zero skew is luck — Run 0-TC's byte-exact result was real but *fortunate* with only 4 interfaces.

**Validation change, stated openly:** the hard gate is the project's pre-existing Stage-1 rule (**≤ 0.5%**, unchanged) plus a **new** bound on skew in packets (≤ 3/interface; worst observed 0.07). Byte-exactness became a reported statistic. This removed an extra gate added in Run 0-TC that over-specified beyond both the project's own criterion and what non-atomic observers can guarantee. Not a threshold relaxed to force a pass — worst observed was 0.00006%.

### Results
| Link | Flows | Meas. packets | Meas. Mbps | Util | Error |
|---|---|---|---|---|---|
| c1 | A+B | 224,953 / 225,000 | 6.1908 | 0.3095 | 0.021% |
| c2 | A+B | 224,961 / 225,000 | 6.1911 | 0.3096 | 0.017% |
| c4 | C | 112,478 / 112,500 | 3.0955 | 0.3095 | 0.020% |

Per-flow on c1: A = 149,969, B = 74,984, **C = 0**. On c4: A = 0, B = 0, **C = 112,478**.
0 capture drops on 22 interfaces · CPU peak 2.128% · RTT min 44.083 / 24.069 ms.

---

## 2026-09-25 — Diamond-plus topology ✅ PASS 14/14 × 3 profiles

### New files
- `configs/diamond_plus.yaml` — 5 routers, 6 core links, 5 access links, full addressing table, three routing profiles, validation expectations.
- `code/run0/topology_diamond.py` — `DiamondPlusNet(Run0Net)` and `LinuxRouter(Node)`; static-route installation; `trace_path()` which walks `ip route get` hop by hop.
- `code/run0/topo_check.py` — topology-only runner with `--profile` and `--cli`.

### Modified
- `topology.py` — two one-line changes to make `Run0Net` subclass-friendly without altering its behaviour: a `node_lookup()` hook, and a `None`-guard on `switch_node` for switchless topologies.
- `manifest.py` — skip traffic-expectation derivation when a config has no traffic block.

### Design decisions
- **Subclass, not rewrite.** `discover_interfaces()`, `tc_config_snapshot()`, `verify_expected_interfaces()` and `stop()` are topology-agnostic and inherited unchanged.
- **Interface names are assigned** (`R1-c1`, `R4-a3`) rather than left to Mininet auto-numbering, then verified against the kernel. Better than Run 0's "discover, never assume" — the name now encodes its link id.
- **`trace_path()` over `traceroute`** — needs no extra package, does not depend on ICMP time-exceeded, and reads the actual FIB.
- **Static routes over OSPF** — protocol convergence timing is an uncontrolled variable, and inferring "when did the route change" from telemetry is circular for this project.

### Bug: path trace reported `h1 -> h3` instead of hopping through routers
**The routing was correct all along.** `iproute2` colourises when it believes it has a terminal, and Mininet's `node.cmd()` gives it one — so `raw.split()` produced `'\x1b[0mvia'` instead of `'via'` and the next-hop branch never matched. It was also littering `routing_tables.json` with escape codes. Fixed by stripping ANSI at the boundary.

> The topology-validation step earned its keep by catching a broken **instrument**, not a broken network.

### Also
- `ping_count` 3 → 6, and the validator now records min/avg/max RTT. A 3-probe average is dominated by first-packet ARP (`max ≈ 2 × min`); `min` is the clean propagation figure.

### Results
RTT minima matched theory exactly: `primary_r2` 44.201 ms (theory 44), `alt_r3` 44.287 (44), `alt_r5` 104.297 (104), h5→h3 24.17 (24), h1→h2 4.11 (4). 18 directed host pairs at 0% loss on every profile. `tc` confirmed on all 12 core interfaces.

### Known limitation left open
HTB prints `quantum of class ... is big. Consider r2q change.` on the 100 Mbps access links (default `r2q=10`). A warning, not an error; access links are deliberately non-bottleneck. Left untuned rather than changed blind.

---

## 2026-09-25 — Apparatus hardening ✅ both regressions PASS

Closed the two issues Run 0-TC left open.

### New files
- `code/run0/probes.py` — ping RTT collector. `raw/probes/` had existed as an **empty directory since Run 0**: created by `mkdir`, never written to. The delay verification depended on it.
- `code/run0/host_metrics.py` — CPU/memory sampler. `raw/host_metrics/` was empty for the same reason.

### Modified
- `udp_sender.py` — added `--src-port`; binds when non-zero. Previously the socket was never bound, so the kernel assigned an ephemeral port at first send and the 5-tuple changed every run (38631, 56215, 37811 observed). Configured **5101**, deliberately below the Linux ephemeral range (32768–60999) so it cannot collide.
- `udp_sink.py` — SIGTERM/SIGINT handler plus an unconditional `finally` write. It was being terminated at teardown with no handler, so `sink_stats.json` was never written and the receive-side cross-check was silently unavailable.
- `run0.py` — **`measurement_window_open` moved to after warm-up.** Traffic genuinely runs `warmup_s + duration_s`; `duration_s` now means the *measurement* duration. Added `warm_up_start`/`warm_up_end` events and a shared `_wait_until()` supervising both phases. The probe now starts at window open so every RTT sample is in-window.
- `traffic.py` — `offered_load.csv` records warm-up intervals too, with `phase` and `in_measurement_window` columns. Omitting them would misrepresent what the network was carrying.
- `manifest.py` — `warmup_s` default 30, `traffic.source_port` default 0.
- `validate.py` — new checks: source port read from the PCAP 5-tuple, and warm-up exclusion verified from packet **timestamps** rather than inferred from config.

### Evidence
Source port 5101 observed on all four interfaces. Warm-up exclusion: Run 0 9,000 → 6,001 in-window (2,999 excluded, 3,000 expected); Run 0-TC 45,000 → 29,972 (15,028 vs 15,000). Byte-exact PCAP/counter agreement **did not regress** — 0 diff on 4/4 in both runs.

### Known characteristic
The window-open instant is resolved by a 0.5 s supervision loop, so it can land tens of milliseconds past the nominal boundary — ~28 packets (0.09%) at 500 pps. Inside the ±2% check; the loop granularity is the knob if exact alignment is ever needed.

---

## 2026-09-25 — Run 0-TC: TCLink calibration ✅ PASS 41/41

### New files
- `configs/run0_tc.yaml` — TCLink at 20 Mbps / 10 ms, 500 pps.

### Modified
- `topology.py` — `link.type: tclink` selects `TCLink` with HTB bandwidth + netem delay/loss; `max_queue_size` set explicitly because netem's default limit of 1000 silently tail-drops. Added `tc_config_snapshot()`, which reads qdisc/class state back from the kernel — running below capacity cannot demonstrate a bandwidth cap, but reading `rate 20Mbit` off the HTB class can.
- `manifest.py` — `capacity_bps` as explicit ground-truth metadata, plus derived `expected_utilization` and `expected_rtt_ms`.
- `run0.py` — quiet period and explicit measurement window; **stop order reversed** (see below).
- `validate.py` — TCLink checks, RTT check, CPU validity, window-aligned comparison.
- `pcap_reader.py` — optional time-window filter; tracks max timestamp inversion.
- `configs/run0.yaml` — `output.root` still pointed at the old `/root/ani` path.

### Prediction made before running, and confirmed
TCLink applies its parameters to **both** interfaces of a link and netem acts on **egress**, so a packet crosses two shaped egress points per direction on `h1 — s1 — h2`. **Predicted RTT = 4 × 10 = 40 ms, not 20.** Measured **40.119 ms**. Had Mininet shaped only one interface per link it would have been ≈20 ms.

### Fix: stop ordering (issue #1 — CLOSED)
Run 0 stopped the counter sampler **before** tcpdump, so tcpdump kept capturing after the final counter read — the 110-byte mismatch on `s1-eth1`. Three changes together: stop order reversed to traffic → probe → **captures** → sampler; a 1.0 s quiet period so nothing is in flight across the boundary; and an explicit measurement window with the comparison aligned to actual counter-sample instants. Result: **0-byte agreement on 4/4**, verified twice.

### Diagnosed rather than tolerated
- **196-byte offset, identical on all four interfaces.** The first in-window counter sample landed 99.6 ms after `window_open` — just under one sampling interval — while the pcap window began at `window_open`. That sliver held exactly 2 × 98-byte ICMP packets. Fixed by aligning the pcap window to *actual counter sample timestamps*; verified against the recorded artifact before implementing: 196 → 0.
- **2 non-monotonic pcap timestamps**, both 1.0–1.2 µs, both on ICMP. Request and reply traverse different CPUs and are timestamped within the same microsecond, so ring-write order can invert. The check was binary when its real purpose is catching **clock steps**, which show as milliseconds; it now tests inversion *magnitude* against 1 ms.
- **Utilization 0.1988 vs 0.2084 theoretical** — fully explained: the window spans 62.900 s containing 60 s of traffic. `0.2084 × 60/62.900 = 0.1988`, matching to four decimals. The validator now compares against the duty-cycle-scaled expectation at ±3% instead of the raw figure at ±10%.

---

## 2026-09-25 — Run 0: plumbing validation ✅ PASS 30/30

First implementation. `h1 — s1 — h2` (LinuxBridge, no controller), one CBR UDP flow, 1000 B × 100 pps × 60 s.

### New files (13 modules)
`run0.py`, `manifest.py`, `env_record.py`, `topology.py`, `traffic.py`, `udp_sender.py`, `udp_sink.py`, `capture.py`, `counters.py`, `events.py`, `tabular.py`, `pcap_reader.py`, `validate.py`; `configs/run0.yaml`, `configs/run0_shakeout.yaml`.

### Design decisions
- **Counters via `/proc/<pid>/net/dev`**, not `/sys/class/net/` — namespace interfaces are invisible to root's sysfs, and this is a plain file read with no shell round-trip per sample. Matters far beyond Run 0: in Diamond-plus *every* monitored interface is in a namespace.
- **Never trust exit codes** — parse tcpdump stderr for capture/drop statistics, and validate from artifacts.
- **`tabular.write_table()` isolates the output format**, so the eventual Parquet swap is one function.
- **Output on WSL-native disk** — `/mnt/c` measured at 33 MB/s vs 1.2 GB/s, and slow writes cause tcpdump drops.

### Headline result
Predicted 1042 wire bytes/packet on paper; PCAP reported exactly **6,252,000 bytes** on all four interfaces, with kernel counters matching to **0 bytes** on three of four. Zero capture drops.

### Bugs found by the 10-second shakeout
1. **Sink never wrote its stats** — SIGTERM'd at teardown with no handler.
2. **Phantom residual process** — `pgrep -c -f 'mininet:'` reported 1 after a clean teardown; it was matching the `sh -c` wrapper running the check itself. Fixed with the bracket trick `[m]ininet:`.

---

## 2026-09-25 — Environment: offline package installation

WSL2 has **no outbound TCP** on this machine. Diagnosed systematically:

- ICMP works (ping 8.8.8.8, 0% loss); DNS resolves; loopback TCP works; **every** outbound TCP times out, including to a listener on the Windows host one hop away.
- No `iptables`/`nftables` inside WSL; no proxy env vars; no apt proxy config; Windows Defender and the Hyper-V firewall both default-Allow outbound.
- The same destination succeeds from Windows and fails from WSL simultaneously.
- The failure survived a full `mirrored` → `nat` networking-mode change, which replaced the entire virtual topology.
- **Trellix Endpoint Security** is the registered Windows FirewallProduct. Strong circumstantial evidence, stated as such — everything else was positively excluded, but the only way to prove it is to take it out of the path.

**Resolution:** download `.deb` files on Windows, verify SHA-256, copy to WSL-native disk, `dpkg -i`. Dependency closure resolved by parsing the real Ubuntu `Packages` indexes (74,521 binary packages) against the actual 544 installed + 193 virtual packages. **15 packages, 2.06 MB, zero unresolved.** Two transient 502s on first download, resolved on retry with hash verification proving byte-identical content.

### Corrections to earlier guidance
- **LinuxBridge is `lxbr`, not `lb`.** This build accepts only `['user','ovs','ovsbr','ovsk','ivs','lxbr','default']`.
- **`--controller none` is required** — Mininet's default controller lookup searches for a binary that ships with Open vSwitch, which was deliberately excluded.
- **`mn` returns exit code 0 even when it throws and aborts**, because its cleanup handler succeeds. Parse output for `*** Results: ... 0% dropped`; never trust `$?`.

Documented in `docs/environment/offline_packages.md`.

---

## 2026-09-25 — Stage 2 Part A: first controlled run design

`docs/stage2/A-first-controlled-run.md` — the framing that Run 0 is an **instrument-calibration run, not a data-collection run**. Its deliverable is three calibration constants (wire-overhead factor, PCAP-vs-counter offset, baseline capture-drop rate), not a dataset.

Key principle established: *you cannot debug a measurement pipeline against unknown data.* Calibration traffic is designed so different bugs fail differently — additivity (shared link), capacity normalisation (different-capacity links at equal utilization), routing (links that must read zero), direction (reverse must be small but non-zero).

---

## 2026-09-24 — Stage 1: testbed design

`STAGE1-DESIGN.md` plus five documents in `docs/stage1/`.

### Decisions
- **Mininet, chosen with its boundary stated** — not because it is realistic, but because it is the cheapest environment providing real protocol stacks, real tooling, total observability, a shared clock and scripted interventions at once. A simulator would force us to invent a model of how telemetry fails, and then findings about missingness would be findings about our invention.
- **Diamond-plus topology** designed: c4 at half capacity so a link failure congests a link that did not fail; h5 on R3 so transit and local traffic mix.
- **Core links at 20 Mbps, not 1 Gbps.** The target is *utilization*, a ratio — identical normalized dynamics at ~40× less data and far better Mininet fidelity.
- **Sample counters at 100 ms and treat Δ as a derived parameter** — cumulative counters aggregate losslessly, so one run supports Δ ∈ {1, 5, 10, 30, 60} s.
- **Inject a compressed diurnal cycle**, without which `seasonal-naive` has no period to exploit and half the baseline ladder is untestable.
- **Mininet is not bit-for-bit reproducible.** The claim is "statistically reproducible under a fixed configuration and seed", and the run-to-run noise floor must be *measured*.

---

## 2026-09-21 — Stage 0: conceptual foundation

`STAGE0-FOUNDATION.md` plus four documents in `docs/stage0/`.

### Framing corrections made to the original problem statement
- **"Future network state" was not a definition.** In the control-theory sense the true state includes every queue occupancy and congestion window — unobservable. Replaced with an *observed state* explicitly relative to a measurement configuration and time granularity.
- **Measured throughput is a closed-loop outcome, not demand.** TCP regulates its own rate; a saturated link reads ~100% whether offered load is 1.01× or 5× capacity.
- **The original research question was near-tautological.** "An adaptive model beats a static model under drift" is true by construction. Sharpened to the *masquerade* question, which can be answered no.
- **Missingness is not one thing.** MCAR / MAR / **MNAR** — the realistic case, where the collector drops polls precisely when load is highest, so the lost samples are systematically the high ones.
- **MAPE excluded.** Link utilization approaches zero at night, so percentage error degenerates. MASE and skill-vs-seasonal-naive instead.
- **Adaptation must be compared against periodic retraining at matched compute**, not against no adaptation.

### Outputs
Primary research question, 5 secondary questions, **5 falsifiable hypotheses** (H3 and H4 written so they may well come out false), definitions of state / behavior / observability / drift, candidate prediction targets with a recommendation, evaluation metrics, research landscape, scope boundaries, and a prioritised learning list.

**Explicitly flagged and still open:** the research-landscape section contains **no citations** and must be verified by a real survey.
