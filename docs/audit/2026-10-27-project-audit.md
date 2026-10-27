> **Provenance note (added on import):** this audit was written against a stale Windows-side copy of the project (`C:\Users\DELL\Projects\AdaptiveNetworkIntelligence`), forked from this repository's 2026-09-25 initial commit. Its file and line references are to that copy, and several findings were already resolved here. The verification against this repository, and the resulting Milestone 2 work, is recorded in `docs/stage2/milestone2-provenance-and-validation.md`.

# Project audit — Adaptive Network Intelligence

**Date:** 2026-10-27 · **Scope:** everything in this folder: 13 Python modules (`code/run0/`), 2 configs, 15 docs.
**Method:** read all code and the stage documents, then checked code ↔ design ↔ reported results against each
other. **Not done:** executing the harness. It needs root plus Mininet inside WSL, and the Run 0 artifacts live
in WSL (`/root/ani/experiments/runs/…`), not in this folder.

---

## 1. Verdict

**The research design is strong.** Treating observability and behaviour as independent factors over one immutable
capture is a clean, defensible idea. The hypotheses are falsifiable, the baselines come first, and the
"don't build yet" lists are disciplined. The Run 0 harness is careful work: interface names are discovered rather
than assumed, events are always written, every value in `env.json` is either collected or marked unavailable, and
tcpdump is stopped with SIGTERM so its stats survive.

**The main risks are in provenance and verification, not in the science:**
- The "30/30 PASS" can't be tied to this code.
- The validator doesn't check the numbers the results document reports.
- The docs have drifted from what was built.

None of this is expensive to fix, but all of it should be fixed **before Run 1**. Run 1 is the first run whose
numbers you carry forward as calibration constants.

| # | Severity | Finding |
|---|---|---|
| 1 | **High** | No version control, and the code that ran is not provably this code. The validator here has 29 checks, but the results report "30/30". |
| 2 | **High** | The validator doesn't check the headline results. A run with kernel drops, missing packets or a counter mismatch would still PASS. |
| 3 | **High** | `manifest.sha256` cannot be verified with `sha256sum -c`: it hashes canonical JSON, not the file's bytes. |
| 4 | Medium | Offered load is recorded on a nominal 0…N s grid that isn't aligned to the run clock, so it can't be binned against counters or PCAP. |
| 5 | Medium | Clock claims are inaccurate. PCAP uses wall-clock time, events and counters use monotonic time; "same clock" isn't true. |
| 6 | Medium | Stop ordering contradicts the docstring, and is the cause of the known 1-packet discrepancy. |
| 7 | Medium | Several validator checks can pass vacuously (residual-state check, packet-size check, early-exit check). |
| 8 | Medium | Design docs contradict each other and the build: h5 placement, the counter namespace, "100 Hz", OVS vs LinuxBridge, file paths. The README says nothing has been implemented. |
| 9 | Low/Med | Sender scalability for Run 1: catch-up bursts, a misleading `late_ticks`, and no SIGTERM handler. The PCAP reader loads whole files into memory. |
| 10 | Low | Environment record gaps relative to the spec: no NTP state, no host metrics, no probes, no Python deps, no git. |

---

## 2. Project state

| Stage | Status |
|---|---|
| Stage 0 — foundation | Complete (docs) |
| Stage 1 — testbed design | Complete (docs). The implementation plan (dumbbell fixture → Diamond-plus) was replaced by the Stage 2 "run ladder". |
| Stage 2 Part A — Run 0 | Implemented and reported PASS (`run0_smoke_20260925T054452Z`, 2026-09-25) |
| Stage 2 Part A — Run 1 (Diamond-plus calibration) | **Not started.** There is no routing, no `tc` shaping, no multi-flow, no probes, no host metrics and no rejection-criteria validator. |
| Literature survey (Stage 0 §17.8) | Not started. Stage 0 §14 says plainly that it has no citations. |

Environment: WSL2 on Ubuntu 26.04 with Python 3.14.4 and Mininet 2.3.0 (Ubuntu rebuild), with LinuxBridge
instead of OVS. Outbound TCP from WSL is blocked by Trellix, so packages are installed offline. That is
well documented in `docs/environment/offline_packages.md`.

---

## 3. Findings

### F1 — Provenance: this folder is not provably the code that produced the results (High)
- **No git.** The folder isn't a git repository, so `env_record._git_state` records `"not a git repository"` and
  the run carries no commit hash or dirty flag. Stage 1 §F requires both.
- **Different location.** The run executed inside WSL (`/root/ani/...`) while this copy lives on the Windows
  side. Nothing ties the two together.
- **Concrete mismatch.** `validate.py` here registers **29** checks: 4 artifact, 4 event, 3 capture-stats,
  2 pcap-file, 2 parse/traffic, 2 flow-visibility, 1 timestamp, 1 size, 4 counter, 2 offered-load, 3 generator,
  1 residual. `run0-results.md` reports **"30/30"**. Either the code changed after the run, or a different copy
  ran.
- **Fix:**
  - `git init`, commit, and run only from a committed tree. The env recorder already captures commit and dirty
    state once git exists.
  - Copy each run's `validation.json`, `manifest.yaml` and `env.json` (small files) into the repo, under
    `docs/stage2/runs/<run_id>/`, so the results document has evidence next to it.

### F2 — The validator doesn't assert what the results document claims (High)
`run0-results.md` §2–3 reports: exactly 6000 packets and 6,252,000 bytes on every interface, a PCAP-vs-counter
diff of 0 bytes, 0 kernel drops, and sender = sink = 6000. **None of these is checked in code**:

| Claim in results | What `validate.py` actually checks |
|---|---|
| 0 kernel drops | only that drop stats are *available* (`validate.py:94-97`). 500 drops would still pass. |
| 6000 packets / 6,252,000 B per interface | only that the flow is *visible* (`>0` packets) |
| sender == sink | only that each reported `> 0` |
| PCAP vs counter diff = 0 | not computed anywhere in the code; must have been ad-hoc analysis |
| wire size 1042 | `any(...)`: one interface having max orig_len == 1042 is enough |

`validate.py`'s docstring says this is deliberate for Run 0. Fine for a plumbing test. But it means the
*calibration observations* in §7 of the results are unscripted, and Run 1's whole purpose is to produce exactly
those numbers.

**Fix:** before Run 1, write the A.5 rejection criteria as code. Per interface and per flow: expected
packets and bytes within tolerance, drop rate ≤ 0.1%, sender = sink = PCAP, and the PCAP-vs-counter offset over a
common window. Emit the three calibration constants as machine-readable output. Part A §A.5 already says to write
these *before* the run; this is the place.

### F3 — `manifest.sha256` doesn't verify the manifest file (High, cheap fix)
`manifest.py:67-73` writes `manifest.yaml` with `yaml.safe_dump`, then hashes `json.dumps(manifest, sort_keys=True)`.
That JSON string is a different byte stream from the YAML file. The `.sha256` file then uses `sha256sum` format
(`<digest>  manifest.yaml`), so `sha256sum -c manifest.sha256` **will report FAILED** on every run.

**Fix:** hash the bytes actually written to `manifest.yaml`. If you also want a content hash, store it as a
separate field.

### F4 — Offered load isn't on the run clock (Medium)
`traffic.build_offered_load_rows` (`traffic.py:36-60`) emits rows `t_start_s = 0, 1, …, duration-1`. These are
nominal seconds, not run time (`t_run_s`). The sender actually starts later than that:
1. tcpdump readiness wait,
2. sampler start,
3. a 0.5 s sink-bind sleep,
4. Python start-up.

The sender records only its own wall-clock start (`udp_sender.py:46`), not a time in the run frame. So offered
load can't be binned against counters or PCAP. Part A calls it *"what every measured artifact gets compared
against"*, and at Δ = 1 s or with a 30 s warm-up discard, the offset matters.

**Fix:** emit a `traffic_start` event at the sender's actual first send, or pass `t0` to the sender and record
its start in run time. Then build offered-load rows on that origin.

### F5 — The clock story is inaccurate (Medium)
- `events.py:5` and Stage 1 §F say event markers are *"on the SAME clock as packet timestamps"*. They aren't:
  - PCAP timestamps are wall-clock time (CLOCK_REALTIME);
  - `t_run_s` in events and counters is `time.monotonic()` minus the run start.
- The only bridge between them is the separately sampled `t_wall_utc` strings.
- WSL2 is known for wall-clock jumps after host sleep or resume. That is exactly the "non-monotonic timestamps"
  hard-reject condition (A.5 #6), and it would desynchronise the two frames.
- In counters, `t_run_s` and `t_wall_utc` are taken once per tick, *before* reading every namespace's
  `/proc/<pid>/net/dev` (`counters.py:72-77`). The docstring's "ACTUAL read time" is therefore approximate. With
  4 interfaces this is negligible; on Diamond-plus (10 namespaces) it isn't.
- **Fix:**
  - Record a (monotonic, realtime) pair at run start and end, and check how far they drift apart.
  - Timestamp each namespace read individually.
  - Fix the "same clock" wording in docs and code.

### F6 — Stop ordering (Medium)
- `run0.py:8-9` says shutdown runs *traffic → captures → sampler*.
- `collect_artifacts` actually stops *traffic → sampler → captures* (`run0.py:170-205`).
- That ordering is exactly why `s1-eth1` shows +110 bytes: tcpdump outlived the last counter sample. The results
  document diagnoses this correctly (§6 item 1), but the code and its docstring still disagree.
- For Run 1 the PCAP-vs-counter agreement is a rejection criterion, so fix both:
  - stop captures first, then take one final counter sample;
  - truncate PCAP to `[first_sample_t, last_sample_t]` during validation.

### F7 — Checks that can pass vacuously (Medium)
- **Residual-state check** (`validate.py:177-184`):
  - `ip netns list` is always 0, because Mininet doesn't use *named* namespaces.
  - If `brctl` is absent, its count is empty, which is treated as clean.
  - So two of the four probes can't fail. Use `ip -o link show type bridge`, and look for leftover veths by the
    run's actual interface names.
- **Early tcpdump exit** (`validate.py:90-91`): only flagged when the exit code is non-zero *and* the process had
  already exited. A tcpdump that exits 0 early, e.g. when its interface vanishes, slips through post-hoc. The
  live loop checks liveness, so this is a second line of defence, but it should be exact.
- **Wire size**: replace `any(...)` with an exact check on the flow's packets on every interface.
- Part A's own warning applies here: *"Any validation whose expected answer is 'nothing' will be passed by a
  component that does nothing."*

### F8 — Documentation contradictions (Medium)
| Topic | Contradiction | Source of truth |
|---|---|---|
| h5 placement | The `STAGE1-DESIGN.md` diagram draws h5 under **R5** and a vertical R3–R5 line that isn't in the link table. `02-topology-design.md:126` and the rationale say **h5 → R3**, and Part A's Flow C (h5→h3 via c4) assumes R3. | Fix the diagram. |
| Counter namespace | `STAGE1-DESIGN.md` §C and `03-…telemetry-time.md:125` say router interfaces live in the **root** namespace and should be read from `/sys/class/net`. In Mininet, LinuxRouter nodes are hosts **in their own namespaces**; `run0-results.md` §4 found this and uses `/proc/<pid>/net/dev`. | Update Stage 1 docs. This affects the Diamond-plus sampler. |
| Sampling rate | Stage 1 and Part A's backlog say counters are read "at **100 Hz**". The config and every other mention say 100 ms, which is **10 Hz**. | Fix the "100 Hz" mentions. |
| Switch | Stage 1 recommends **Open vSwitch** (standalone). The build deliberately excluded OVS and uses **LinuxBridge**. | Record the decision in Stage 1, and note which backend Diamond-plus will use. |
| Artifact paths | Part A: `raw/counters/iface_counters_100ms.parquet`, `host_metrics.parquet`, `probes/ping_rtt.parquet`. Code: `raw/counters_100ms/*.csv`, with empty `probes/` and `host_metrics/` dirs. | Align before Run 1. CSV vs Parquet is documented; the paths aren't. |
| Status | `README.md:5` says *"Stage 1 … no implementation exists yet"*. `STAGE0-FOUNDATION.md` says "No implementation". Stage 2 code exists and has run. | Update the README status, and add Stage 2 to the README index. |
| Implementation plan | Stage 1 §E step 1 is a *dumbbell fixture with `iperf3`*. What was built is Part A's single-switch Run 0 with a custom generator. | Note the plan change. |

### F9 — Will the harness hold at Run 1 rates? (Low/Medium)
- **Sender catch-up bursts.** `udp_sender.py` never skips ticks when late: `next_at += interval` sends back-to-back
  until it catches up. That keeps the total exact but makes the traffic bursty after any stall, so "CBR" holds
  only on average. At Run 1's 500 pps per flow, record per-second achieved counts so the offered-load comparison
  can be per-interval.
- **`late_ticks` is misleading.** It counts every tick while behind, not "fell behind at least once" as the
  comment says.
- **No SIGTERM handler in the sender**, unlike the sink. On an interrupted run, `sender_stats.json` is lost — the
  same class of bug the shakeout found in the sink.
- **Fixed source port** (results §6 #3) isn't implemented yet.
- **PCAP reader loads whole files into memory** (`pcap_reader.py:26`). Fine for Run 1. At the planned
  8 h × 12 interfaces (~9–18 GB), it needs streaming. It also ignores pcapng, VLAN and IPv6, which is acceptable
  but should be asserted rather than silently skipped.
- **Signal handling during cleanup.** The handler raises `KeyboardInterrupt` from inside the handler
  (`run0.py:60-63`). A second Ctrl-C during `collect_artifacts`/`teardown` therefore aborts cleanup and skips
  `mn -c`. Ignore further signals once shutdown has begun.
- **Hard-coded interface list.** `EXPECTED_INTERFACES` in `run0.py:39` breaks the config's own rule (*"Nothing
  experimental should be hard-coded in Python"*). For Diamond-plus, derive it from the manifest.

### F10 — Environment record vs spec (Low)
Part A requires `env.json` to include NTP/clock state, Python dependencies, CPU model and an OVS version. The code
records none of these; it has only a boolean `ovs_present`. Host CPU metrics are absent too. That's fine for
Run 0, but Run 1's hard-reject criterion #4 (CPU > 70%) can't be evaluated without them.

Add:
- `timedatectl` / `chronyc tracking`, or "unavailable" with a reason;
- `/proc/cpuinfo` model name;
- `pip list` / `dpkg -l` for the relevant packages;
- a 100 ms host-CPU sampler using `/proc/stat` (no psutil needed).

---

## 4. Research-design notes (not defects)
- **Calibration arithmetic checks out:**
  - 1042 B per packet; c1/c2 at 6.252 Mbps and c4 at 3.126 Mbps both give 31.26%;
  - 98 B per ping gives 784 bps;
  - the 8 h × Δ10 s window gives 2,880 bins;
  - a 20 min "day" gives 24 periods.
- **Closed-loop target, stated openly (Stage 0 §12).** Good. Make sure the layered generator keeps enough
  open-loop demand that `offered_load_bps` stays meaningful.
- **Single PCAP and stochastic noise.** Behaviour and observability are factorised over one capture, so all
  observability regimes share one realisation of network noise. Stage 1 step 8 (5 repeat runs) is what keeps the
  conclusions from resting on n = 1. Don't cut it.
- **Static routing with convergence as a parameter** is a good choice and is well argued.
- **The survey is still owed** (Stage 0 §14 says so explicitly). Learning-based telemetry budgeting and
  missing-data-aware forecasting are the areas most likely to change the novelty framing.

---

## 5. Recommended order before Run 1
1. `git init` and commit. From then on, run only from a committed tree (F1).
2. Fix the manifest hash (F3) and stop ordering (F6). Both are small.
3. Write the Run 1 validator *first*, with every A.5 criterion and the calibration constants as numbers (F2, F7).
4. Put offered load on the run clock; add per-namespace read timestamps and a clock-pair record (F4, F5).
5. Add host-CPU and ping-probe samplers, a fixed source port, and a sender SIGTERM handler (F9, F10).
6. Reconcile the docs (F8). The namespace and h5 corrections directly affect the Diamond-plus build.
7. Then build Diamond-plus (routes + `tc` with explicit `burst`/`limit`), following Part A.
