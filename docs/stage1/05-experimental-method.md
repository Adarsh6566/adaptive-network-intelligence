# Stage 1 — Part E: Experimental Control and Reproducibility

Covers Parts 9–10.

---

## 9. Experimental control

### The vocabulary, grounded in this project

- **Independent variable** — what you deliberately change. *Examples here:* missingness rate, missingness mechanism, traffic intensity, event type, Δ, topology.
- **Dependent variable** — what you measure. *Examples here:* forecast MAE and skill, detection delay, false alarms per stationary hour, recovery time, interval coverage.
- **Control variable** — what you hold fixed so it cannot explain the result. *Examples here:* topology, seeds, run duration, capacities, software versions, host machine.
- **Intervention** — a scripted event at a known time with a recorded label.
- **Ground-truth label** — the record of what you actually did, written by the thing that did it, at the moment it did it.
- **Confound** — anything that varies with your independent variable but is not it. The whole design exists to eliminate these.

### The structural fact that shapes everything

**Observability degradation is applied offline, to a fixed capture. Behavioural change requires a new emulator run.**

This asymmetry is not a minor implementation detail — it determines your entire cost model:

```
emulator runs   = (traffic configs) × (event configs) × (topology configs) × (seeds)
dataset variants = emulator runs × (observability regimes)      ← the second factor is nearly free
```

A single 8-hour run costs 8 hours and ~9 GB. A single observability regime derived from it costs seconds and megabytes. So:

- **Sweeping missingness is cheap.** Forty regimes from one run is an afternoon of CPU.
- **Sweeping traffic or topology is expensive.** Each cell is a fresh run, and each needs multiple seeds.

Design accordingly: be generous with observability regimes, parsimonious with run configurations, and **never** re-run the emulator to change a masking parameter. If you find yourself doing that, the offline/online boundary has leaked and the whole reproducibility argument collapses.

### Your three example experiments, made concrete

**Experiment A — same network, different observability**

| | |
|---|---|
| **Independent** | missingness rate ∈ {0, 10, 20, 30, 40, 60, 80}%; mechanism ∈ {MCAR, MAR, MNAR}; type ∈ {missing, sampled, delayed, noisy, corrupted} |
| **Dependent** | forecast skill vs seasonal-naive; breakdown point; detector false-alarm rate |
| **Control** | topology, routing, traffic realization (**identical bytes — literally the same PCAP**), Δ, model family, tuning budget |
| **Intervention** | none in the network; masks applied offline |
| **Label** | `mask_config` + `mask_seed` per regime |

**Cost: one emulator run.** Every regime shares byte-identical underlying traffic, so *any* difference in results is attributable to observability and nothing else. This is the cleanest experiment in the project and it is the one that tests Stage 0's H1 and H2.

Run it on the **null run** (no events) first. That configuration — stationary network, varying observability — isolates the masquerade effect with nothing else moving. Any drift alarm raised there is, by construction, a false alarm caused by observability.

**Experiment B — same observability, different behaviour**

| | |
|---|---|
| **Independent** | event type ∈ {none, traffic change, workload mix, capacity change, link failure, routing change, recurring} |
| **Dependent** | detection delay; recovery time; cumulative excess error |
| **Control** | topology, capacities, Δ, missingness regime **held at one fixed setting**, traffic seed, model, tuning budget |
| **Intervention** | one scripted event per run, at a fixed offset |
| **Label** | the event log line |

**Cost: one run per event type per seed.** Seven event types × 3 seeds = 21 runs ≈ one week of wall clock at 8 h each, which is why events should be tested in short pilot runs (30 min) before committing to full-length ones.

**Experiment C — same traffic, different topology**

| | |
|---|---|
| **Independent** | topology / routing configuration |
| **Dependent** | whether a model trained on topology 1 transfers to topology 2; graph vs flat model degradation |
| **Control** | traffic generator config and seed, Δ, observability regime, model |
| **Intervention** | topology defined at startup, or changed mid-run |
| **Label** | `topology_version` |

*Caveat you must state:* "same traffic" across topologies means **the same generator configuration and seed**, not the same packets. Different paths mean different congestion means different TCP behaviour means different bytes. The demand process is controlled; the realization is not. Do not claim more than that.

### Additional controls specific to this testbed

- **Host machine.** Run everything on one machine, or record which. CPU count and speed change Mininet's fidelity envelope.
- **Background load.** Nothing else should run during a capture. Log system load; discard runs where it was anomalous.
- **Warm-up.** Discard the first N minutes of every run. TCP needs time to reach steady state, caches fill, and the first bins are not representative. Fix N in advance (5 minutes is reasonable) and apply it uniformly.
- **Event placement.** Put events far enough apart that the effect of one has decayed before the next starts, and far enough from the run boundaries that you have clean pre- and post-windows. Recovery-time measurement needs both.
- **CPU validity flag.** From `01-testbed-concepts.md` §2: record host CPU per bin and flag bins above threshold as `ground_truth_suspect`. Report how many bins were flagged. A run with many is not a valid run.

### The confounds to actively watch for

1. **Drift and missingness applied together without the single-factor cells.** Then you cannot attribute anything. The design must include drift-with-no-missingness and missingness-with-no-drift.
2. **CPU contention.** Produces artifacts that look like both congestion and telemetry loss.
3. **Warm-up leakage** into training or test windows.
4. **Event timing correlated with something else** — e.g. always placing the failure at the peak of the diurnal cycle means you cannot separate "failure" from "high load."
5. **Capacity changes not reflected in the capacity column** (see `04-traffic-and-events.md` Event C). This is a confound you can *choose* to introduce as a treatment, but never by accident.

---

## 10. Reproducibility

### The honest claim

**Mininet experiments are not bit-for-bit reproducible, and you should stop hoping they will be.** Kernel scheduling, interrupt timing, TCP's interaction with real clocks, and ephemeral port allocation all vary between runs. Two runs of the same script with the same seed will produce different packet traces.

What *is* reproducible:
- the topology, capacities, and delays — exactly;
- the schedule of interventions — exactly;
- the *intended* traffic process (rates, distributions, flow arrival times) — exactly, if seeded;
- the statistical character of the result — approximately.

So the claim to make in writing is **"statistically reproducible under a fixed configuration and seed"**, and — this is the part people skip — **you must measure how reproducible.**

> **Run the identical configuration 5 times and report the run-to-run spread in your key metrics.** That spread is your noise floor. Any effect smaller than it is not an effect. Without this number you cannot honestly claim that a 3% MAE difference between two models means anything.
>
> This is a Stage 1 deliverable, not a Stage 4 afterthought. Measure it before you have any results you are emotionally attached to.

### Seed architecture

One master seed per run, deterministically deriving independent sub-seeds:

```
master_seed
├── traffic_seed        → flow arrival times, sizes, ON/OFF durations, host pair selection
├── event_jitter_seed   → any deliberate randomness in event timing (usually none in V1)
└── (separate namespace, NOT derived from master_seed)
    mask_seed           → observability degradation masks
```

**The mask seed must live outside the run's seed tree.** You need to pair one traffic realization with many masks, and one mask pattern with many traffic realizations. If masks are derived from the run seed, those two sweeps become entangled and you cannot tell whether a difference came from the traffic or the mask.

Derive sub-seeds deterministically (e.g. `sub = hash(master_seed, name)`), never by consuming from a shared global RNG — consuming order makes results depend on code execution order, which changes when you refactor.

### What must be pinned and recorded

Written into `env.json` at run start, automatically, never by hand:

- Kernel version (`uname -a`), distro
- Mininet version, Open vSwitch version, `iproute2` version, `tcpdump`/`libpcap` version, `iperf3` version
- Python version and a full dependency freeze
- CPU model, core count, total RAM
- Hostname, whether running in a VM/container, virtualization flags
- Git commit of the experiment code, and whether the working tree was dirty
- Absolute UTC start time, timezone, NTP sync state

**Strongly recommended:** run inside a container or a VM image whose digest you record. Kernel and OVS version changes alter queueing behaviour in ways that will silently shift your results months later, and "it used to work" is not a debuggable state.

### Configuration as data

Every parameter of a run lives in version-controlled YAML. No magic numbers in code, no command-line overrides that are not persisted. Hash the resolved configuration and record the hash — that hash, plus the seed, plus `env.json`, is what "the same experiment" means.

Prefer **one resolved manifest** over several separate config files. Splitting into `topology.yaml`, `traffic.yaml`, `events.yaml` is fine for authoring, but the run should write out the single fully-resolved `manifest.yaml` it actually used, with all defaults expanded. That resolved file is the reproducibility artifact; the authoring files are convenience.

### Directory structure

An improved version of your proposal. Two changes matter: **`raw/` is immutable and everything else is a pure function of it**, and **observability regimes are a separate tier** because they multiply.

```
experiments/
  runs/
    run_0007_diamondplus_linkfail_seed3/
      manifest.yaml            resolved config, all defaults expanded
      manifest.sha256
      env.json                 versions, hardware, git commit, UTC start
      README.md                one paragraph: what this run is for

      raw/                     ── IMMUTABLE. Written once during the run. Never edited. ──
        pcap/
          c1.pcap  c2.pcap  ...      header-only, one per monitored link
        counters/
          iface_counters_100ms.parquet
        probes/
          ping_rtt.parquet
        events.jsonl           ground-truth intervention log
        offered_load.parquet   generator's INTENDED demand per interval
        capture_stats.json     tcpdump kernel-drop counts per interface
        host_metrics.parquet   CPU/mem at 100 ms — the validity flag source
        logs/                  stdout/stderr of every process

      derived/                 ── regenerable from raw/. Safe to delete. ──
        links_100ms.parquet
        links_dt10s.parquet          ← the analysis dataset
        links_dt1s.parquet  links_dt60s.parquet   ← re-binned, same source
        flows_ipfix.parquet
        counters_snmp_model.parquet  ← cumulative SNMP-style model, pre-degradation
        validation.json              ← pcap-vs-counter agreement, drop rates, flagged bins

      observability/           ── regenerable from derived/ + mask_seed ──
        clean/
        mcar_p10_s1/  mcar_p30_s1/  mcar_p60_s1/
        mnar_p10_s1/  mnar_p30_s1/  mnar_p60_s1/
        delayed_5s_s1/  sampled_n100_s1/  corrupted_wrap_s1/
          └── each contains links_dt10s_masked.parquet + mask.parquet + mask_config.yaml

  configs/                     authoring templates
    topologies/  traffic/  events/  masks/
  code/
  analysis/
```

**The test that proves the structure is sound:** delete `derived/` and `observability/` entirely, re-run the derivation pipeline, and confirm you get byte-identical files. If you do not, there is hidden state somewhere — an unseeded RNG, a timestamp, a dict iteration order, a file-system ordering dependency. Find it. **Make this an automated check**, not a thing you do once.

### Naming and metadata

- Run IDs: `run_NNNN_<topology>_<scenario>_seed<N>`. Sequential, descriptive, and sortable.
- Never encode meaning only in the directory name — `manifest.yaml` is the truth, the name is a convenience.
- Keep a top-level `runs/index.parquet` listing every run with its key parameters, so "find all runs with a link failure on the diamond topology" is a query, not a `find` command.

### What to do when a run fails validation

Runs *will* fail — `tcpdump` drops, CPU spikes, a generator crashes. Decide the policy **in advance** and write it in the manifest schema:

- `capture_drop_rate > 0.1%` on any monitored interface → **run invalid**, quarantine, do not analyse.
- `pcap_vs_counter_disagreement > 0.5%` → **run invalid**.
- `ground_truth_suspect` bins > 1% of the run → **run invalid**.
- Anything else → valid, but record all three numbers in `validation.json` for every run, including passing ones.

Move failed runs to `experiments/quarantine/` rather than deleting them. Knowing *how often* runs fail and why is information about your testbed that you will want later, and silently re-running until one passes is a selection effect on your own data.
