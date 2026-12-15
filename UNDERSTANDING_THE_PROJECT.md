# Understanding the project: a guided tour for complete newcomers (Adaptive Network Intelligence)

**Who this is for:** someone who has never seen this repository and may never have worked with computer networks, packet captures or forecasting. After reading it (and doing the exercises) you should know **what the project asks, how the testbed works, what happens during one experiment run, what was found, where every file lives, how to run each stage, and what is finished versus not**.

**How it fits with the other documents.**

| File | Job | Ask it... |
|---|---|---|
| **`UNDERSTANDING_THE_PROJECT.md`** (this file) | **Understand and navigate.** Plain-language *what*, *where* and *how*. | "What is this? Where do I look? What happens in a run?" |
| **[`interview.md`](interview.md)** | **Explain and defend.** The *why*, trade-offs, numbers, war stories, hard questions. | "Why was it built this way? What did it measure? How do I answer an expert?" |
| [`README.md`](README.md) | the full technical record: topology, results, commands, known issues | "Give me the details and the exact commands" |
| [`CHANGELOG.md`](CHANGELOG.md) | every change with its evidence, wrong guesses included | "What changed, when and why?" |

Read this file first, then `interview.md`; keep the README open for exact commands. Section numbers below say which `interview.md` section goes deeper, shown as *(interview §n)*.

> **Always remember:** this is a **research project on an emulated network inside one laptop**. The traffic is *synthetic*. Nothing here describes a real network, and none of the results should be quoted as if it did.

---

## 1. The problem, in plain language

Network operators use **forecasting models** to predict how busy each link will be in the next few seconds (to spot congestion, plan capacity, reroute traffic). The models read **telemetry**: counters and measurements collected from the network devices.

Telemetry is not perfect. Collectors miss polls, devices time out, packets carry no data. When telemetry has gaps, the model's input changes **even if the network itself is calm**.

### The thermometer analogy
Imagine a room thermometer that occasionally shows a blank. A forecasting program that learns "temperature behaves like *this*" might see blanks and wonder whether the climate has changed. If the program then **retrains itself** because it thinks the climate changed, it throws away a good model and relearns from bad data, **in response to its own broken sensor**.

So the project's core worry is: **observability change masquerades as behaviour change.**

### The research question
> Can a forecasting system tell *"the network changed"* apart from *"my view of the network got worse"*, and does acting on that distinction give better short-term forecasts than adapting blindly, at equal compute?

It can be answered *no*. That is deliberate: the project wants an honest answer.

### What the project built to answer it
You cannot study this on a real network where the truth is unknown. So the project built:
1. **A controlled testbed** inside the laptop: a small emulated network where the *true* traffic on every link is recorded exactly.
2. **A workload generator** that produces realistic-looking (but synthetic) traffic.
3. **Forecasting baselines** to learn how predictable the network is.
4. **A telemetry-degradation engine** that removes measurements on purpose, so the effect of missing data can be measured.

*(interview §0, §7)*

---

## 2. The project in one picture

```
  Stage 0   research question, 5 hypotheses, definitions                        (documents)
  Stage 1   testbed design: topology, ground truth, tools                       (documents)
  Stage 2   build and CALIBRATE the testbed (Runs 0, 1, 2, derivation)          (code/run0)
  Stage 3   a realistic workload; forecasting baselines (persistence ... ridge) (code/run0 + code/prediction)
  Stage 4   remove telemetry on purpose (MCAR) and re-measure forecasts         (code/observability + code/stage4b)
  NEXT      MNAR missingness, drift detection, adaptation, uncertainty          (not built)
```

**Where the project stands:** the instrument (Stages 0 to 2) is finished, calibrated and frozen; the first two forecasting experiments (Stages 3 and 4) are done; the **central question has not yet been tested**. See section 12.

---

## 3. Words you will meet (glossary for beginners)

| Word | Meaning |
|---|---|
| **Link / interface** | a connection between two routers / the network port on a device |
| **Utilization** | share of a link's capacity in use: bits sent per second ÷ capacity |
| **Throughput, capacity** | how many bits per second actually flow / the most a link can carry |
| **Namespace** | a Linux feature giving a process its own private network stack; here each router and host is one |
| **Mininet** | the tool that builds an emulated network out of namespaces |
| **TCLink, HTB, netem** | the Linux tools that cap a link's speed (HTB) and add delay (netem) |
| **Static route** | a hand-written forwarding rule; no routing protocol runs |
| **PCAP / tcpdump** | a recording of packet headers; here it is the **ground truth** |
| **Counters** | the interface byte counters a real monitoring system (SNMP) would read |
| **Telemetry** | what a monitoring system collects; the model only ever sees this |
| **Bin, Δ** | a fixed time slice (10 s or 1 s) over which traffic is summed |
| **Persistence** | the simplest forecast: "next value = the last value" |
| **MAE, skill** | mean absolute error / improvement over persistence: 1 − MAE_model ÷ MAE_persistence |
| **ACF** | autocorrelation: how strongly a series resembles its own past |
| **Bootstrap** | resampling to see how much a result could wobble |
| **MCAR / MAR / MNAR** | missing completely at random / depending on observed values / depending on the hidden value itself |
| **Forward-fill (`lofc`)** | fill a gap with the last observed value; `strict` instead refuses to predict when an input is missing |
| **Coverage** | share of time points for which a model produced a forecast |
| **Drift** | a genuine change in behaviour that makes an old model wrong |
| **Replicate** | one random draw of a missing-data mask (20 per rate here) |
| **Provenance** | a record of exactly what produced a result (code version, config, environment) |
| **Immutable `raw/`** | recorded data that is never edited; everything else can be re-derived from it |

---

## 4. The testbed (what is being simulated)

### The topology ("diamond-plus")
```
                  R2
                /    \          c1: R1-R2  20 Mbps   primary
              /        \        c2: R2-R4  20 Mbps   primary
            R1          R4      c3: R1-R3  20 Mbps   secondary
              \        /        c4: R3-R4  10 Mbps   BOTTLENECK (half capacity)
               \      /         c5/c6: R1-R5-R4  20 Mbps, longer delay
                 R3             hosts h1,h2 on R1 · h3,h4 on R4 · h5 on R3
```
Five routers and five hosts, each a Linux namespace on one machine. Eleven links, 22 interfaces. **No switch, no routing protocol:** static routes only, in three swappable profiles, so that routing is controlled and any change is an event the experimenter caused.

### Two design choices that do the work
* **c4 is deliberately half capacity.** If c1 fails, traffic reroutes through R3 and lands on the small link: *a failure on one link congests a different link*. That non-local effect is the best test case in the testbed.
* **h5 hangs off R3**, which is also a transit router, so some links carry traffic with two different causes.

### Ground truth versus telemetry (the key idea)
```
 traffic -> network -> tcpdump on all 22 interfaces  = GROUND TRUTH   (never a model input)
                    -> byte counters every 100 ms    = TELEMETRY      (what a monitor would see)
                    -> ping probes, host CPU         = validity checks
```
Because the project records the *true* packets, it can tell exactly how wrong any later telemetry or forecast is. Using the packet capture as a model input would be cheating, because a real system would never have it.

*(interview §2, §3, §4)*

---

## 5. The life of one run (the most useful section)

A **run** is one experiment. You start it with a single command and a YAML file; it produces a folder of evidence. Here is what happens, with the real file names.

1. **Configuration.** `configs/run1_diamond.yaml` (it *extends* `diamond_plus.yaml`). `code/run0/manifest.py` resolves every default into one fully expanded **manifest**; `env_record.py` records software versions, hardware and the git commit (`env.json`).
2. **Build the network.** `code/run0/topology_diamond.py` makes the namespaces, links and routes, installs the chosen routing profile, and applies the speed/delay settings.
3. **Start measurement.** `capture.py` starts 22 `tcpdump` recorders; `counters.py` starts the 100 ms counter sampler (reading `/proc/<pid>/net/dev`); `host_metrics.py` watches CPU and memory; `probes.py` pings once a second.
4. **Start traffic, then warm up.** `traffic.py` (or, in Stage 3, `workload.py`) starts the generators. For 30 s (60 s in Stage 3) traffic flows but nothing counts: this lets queues and caches settle.
5. **Measurement window.** The window opens and the measured traffic runs (300 s in Run 1, 1,800 s in the Stage 3 workload). Events, such as "link c1 fails at 153.7 s", are fired from a schedule and **logged as labels** (`events.py`).
6. **Stop in the right order.** Traffic, then probes, then the **captures**, then counters, then host metrics. (Getting this order wrong once caused a byte-accounting mismatch.)
7. **Validate.** `validate*.py` checks dozens of conditions (for example 31/31 for Run 1): packets lost, clock sanity, per-link error against theory, capture drops.
8. **Derive (offline).** `derive_run.py` turns the raw packet records into time bins: bytes per bin → rate → **utilization** (÷ capacity), producing `derived/link_telemetry_10s.csv`, one row per directed link per bin.
9. **Keep the evidence.** Each run directory holds `manifest`, `env.json`, `validation.txt`, `raw/` (**never edited**) and `derived/` (**rebuildable**: deleting and re-deriving gives a byte-identical file; this was verified on 26 of 26 files).

### What the calibration runs proved
| Run | What it showed |
|---|---|
| Run 0, 0-TC | the plumbing works; speed and delay shaping behave |
| Run 1 | three constant flows load three links to 31.26% exactly; per-link error ≤ 0.021%; zero capture drops |
| Run 2 | link c1 fails: c4 rises from 31.26% to **93.78%** exactly as predicted; the transition bin matches arithmetic to six decimals |

An important lesson recorded in the project: in Run 2, 93.78% utilization produced almost no queueing *only because the traffic was perfectly regular*. It must not be read as "94% is harmless".

*(interview §4, §8)*

---

## 6. The workload and the forecasting experiments

### 6.1 Why Run 1 is not enough
Run 1's traffic is constant, so every complete bin reads exactly `0.3126` and "repeat the last value" is perfect. Nothing can be learned. Stage 3 therefore built a **layered synthetic workload**: a low-rate background, a daily-style cycle (600 s period), bursty on/off sources, short TCP flows, long TCP flows, controlled constant streams and probes. The demand is precomputed from a seed and replayed, so what was *intended* is a recorded fact. The canonical run is `s3pilot_workload_v1_20261005T092544Z` (1,800 s measured, three cycles).

Three loaded series result (c1, c3, c4), not twelve: c1 and c2 are identical by routing, the reverse directions are near zero, and c5/c6 are idle.

### 6.2 Stage 3: how predictable is the network with complete data?
One-step-ahead forecasts of each link's utilization 10 s ahead. Eight models, from persistence up to ridge regression, scored on a held-out final stretch after a chronological split, with five leakage controls that are each *tested*.

**Finding:** *no model beats persistence by a margin the data can resolve.* The best, `ridge_short`, is +0.96% better on average; the intervals do not separate it. A model that won a single split (`ridge_full`) won only 4 of 15 rolling-origin folds. Seasonality is real but does not help at a 10 s horizon.

### 6.3 Stage 4: remove telemetry on purpose
* **Part A, the engine:** each time bin is removed independently with probability p (0, 10, 20, 30, 40, 60, 80%), with 20 random draws per rate. A removed value is *empty*, never zero, never imputed. The mask generator is never shown the values (so it cannot depend on them).
* **Part B, the effect on forecasting:** two ways of handling a gap: `strict` (refuse to predict) and `lofc` (carry the last value forward). Findings:
  * Under `strict`, the damage is all to **coverage** (how often a forecast exists), not accuracy.
  * Under forward-fill, **fitted models are the most fragile**, window-averaging is the most robust, and carrying a stale value forward costs persistence almost nothing.
  * **Size of the fragility depends on tuning:** tuned once on complete data, the worst ridge model is 57 to 83% worse at 80% missing; re-tuned for each condition it is 14 to 25% worse, and the sign of the effect holds.
* **A correction worth remembering:** the first version of Part B accidentally trained the fitted models on labels the mask had hidden, making them look robust. The headline was **withdrawn**, results regenerated, and the old outputs kept as evidence (`experiments/prediction_degraded_v1_label_leak/`).

*(interview §5, §6, §8)*

---

## 7. Map of the repository (what to open first)

```
ani/
├── README.md                    full technical record and exact commands
├── UNDERSTANDING_THE_PROJECT.md this file
├── interview.md                 how to explain and defend it
├── CHANGELOG.md                 every change, with evidence and wrong guesses
├── STAGE0-FOUNDATION.md         the research question and hypotheses
├── STAGE1-DESIGN.md             testbed design
│
├── code/
│   ├── run0/        THE APPARATUS (30 modules): runner, topology, captures, counters, derivation, validators, workload
│   ├── prediction/  Stage 3B: dataset, splits, features, models, metrics, bootstrap, rolling origin, tests
│   ├── observability/  Stage 4A: the MCAR missing-data engine and its tests
│   └── stage4b/     Stage 4B: prediction under missingness + the re-tuning follow-up
│
├── configs/         every experimental constant (topology, runs, workload)
├── docs/            stage0..stage4 notes, the Stage 2 closure, the 2026-10-27 audit, environment notes
└── experiments/
    ├── runs/        about 44 run directories (raw evidence; each run's record is tracked, captures are not)
    ├── prediction/, observability/, prediction_degraded/, prediction_degraded_retuned/
    └── prediction_degraded_v1_label_leak/   the superseded first Part B result, kept on purpose
```

**Rule of thumb:** *if it creates or measures the network, it is in `code/run0`; if it forecasts, it is in `code/prediction` or `code/stage4b`; if it removes data, it is in `code/observability`; if it is a number somebody quotes, find its folder in `experiments/` and its explanation in `docs/`.*

There is **no test framework by convention**: each stage has standalone scripts that print `[PASS] name  detail` and a final `TESTS: PASS (n/n)`.

---

## 8. Running it: three levels

### Level A: read only
Read this file, then `README.md` sections 1 to 4, then `docs/stage3/prediction-baselines.md` and `docs/stage4/prediction-under-missingness.md`.

### Level B: run the offline analysis and its tests (Linux or WSL, no root)
These read the committed canonical run and need only Python 3. **One caveat you must know:** seven scripts have the repository location hard-coded as `/home/bits/ani`. Either keep the project there, or create it with a link:

```bash
sudo mkdir -p /home/bits && sudo ln -s /path/to/your/clone /home/bits/ani
cd /home/bits/ani
python3 code/prediction/test_prediction.py        # Stage 3B data and guard tests   (35/35 verified)
python3 code/prediction/test_checkpoint_b.py      # baseline ladder tests           (40/40 verified)
python3 code/observability/test_observability.py  # MCAR engine tests               (36/36 verified)
python3 code/stage4b/test_stage4b.py              # prediction under missingness    (45/45 verified)
python3 code/stage4b/test_retune.py               # re-tuning follow-up             (8/8 verified)
```
(The counts above were re-run on the author's WSL copy on 2026-12-15.) On plain Windows these fail with a path error for the same reason.

To regenerate results rather than test them: `python3 code/prediction/checkpoint_b.py`, `python3 code/stage4b/pb_run.py` and `python3 code/stage4b/pb_retune.py` (the last one refuses to overwrite its evidence). Exact commands and run times: README §5.

### Level C: run the testbed itself (needs root, Mininet, Linux or WSL2)
This creates network namespaces. It changes the machine's network state during a run and cleans up afterwards.

```bash
python3 code/run0/topo_check.py --config configs/diamond_plus.yaml     # build, validate, tear down (seconds)
python3 code/run0/run0.py --config configs/run1_shakeout.yaml          # ~25 s shakeout: always before a long run
python3 code/run0/run0.py --config configs/run1_diamond.yaml           # full Run 1 (~6 min)
python3 code/run0/run0.py --config configs/workload_v1.yaml            # Stage 3 workload (~31 min)
```
Run these as root (`wsl -u root` on the author's machine) and never over a `\\wsl.localhost` share. Mininet is installed system-wide with apt, not in a virtual environment.

---

## 9. Ten exercises (each teaches one idea)

| # | Do this | You learn |
|---|---|---|
| 1 | Read `configs/diamond_plus.yaml` and draw the topology yourself | what is configured vs coded |
| 2 | In `code/run0/run0.py` find the phase order and the stop order | why order matters |
| 3 | Open a run's `validation.txt` | what "PASS 31/31" actually checks |
| 4 | Open `experiments/runs/<run>/derived/link_telemetry_10s.csv`; find bin 15 of the Run 2 record | the transition bin arithmetic |
| 5 | Compute 0.37 × 0.3126 by hand and compare with the README | how events are verified |
| 6 | Read `code/observability/degrade.py` `mcar_mask`; note it never receives values | "value-blind by signature" |
| 7 | Run `test_observability.py`; read the check names | what a good independence check is |
| 8 | Read `docs/stage4/part-b-design-decisions.md` | decisions made before code |
| 9 | Compare `experiments/prediction_degraded/` and `prediction_degraded_v1_label_leak/` | what a withdrawn result looks like |
| 10 | Read README §7 (known issues) aloud, marking OPEN ones | the honest limits |

---

## 10. Common confusions (FAQ)

**Is this a real network?** No. It is an emulated network of Linux namespaces on one laptop, with synthetic traffic.

**Why is packet capture "ground truth" and counters "telemetry"?** The capture sees every packet exactly; the counters are what a real monitoring system would read. Comparing them shows how close telemetry is to truth, and a model must only use the telemetry.

**Why does persistence win?** At a 10 s horizon, utilization changes slowly (lag-1 correlation about 0.75), so the last value is already a very good forecast. Beating it needs more data or longer horizons.

**Why is a "withdrawn" result kept in the repository?** So anyone can see what was wrong and that the correction was real. Superseded outputs are preserved, not deleted.

**What does "MCAR" leave out?** Real collectors tend to lose data when load is highest (that is **MNAR**). MCAR is the clean reference case only.

**Where are the packet captures?** Not tracked in git (they are huge); each run's *record* is. Raw captures on the author's machine total about 15 GB.

**Why does Run 1 look "too perfect"?** On purpose: it is a unit test of the pipeline, not a forecasting dataset.

---

## 11. Safety rules baked into the project

* **`raw/` is immutable.** Everything derived is rebuildable and tested to rebuild byte-identically.
* **Capacity is metadata, never inferred from traffic**, otherwise utilization is circular.
* **Cumulative counters are stored raw**; differencing happens offline, so a missed poll corrupts exactly what it would in real SNMP.
* **Actual timestamps, never nominal ones.**
* **Hypotheses and decision rules are written before running**; the test window is never read during selection.
* **Missing means empty**, never zero and never silently imputed.
* **Claims are scoped**: one workload, linear models, MCAR only, three distinct series.

---

## 12. How much is actually done?

(My judgement from the Stage 0 checklist, not a measured quantity; the per-hypothesis table is in `interview.md` §16.)

| Part | Done |
|---|---|
| Measurement apparatus, calibration and derivation (Stages 0 to 2) | **about 100%**, frozen |
| Workload and forecasting baselines (Stage 3) | **done** |
| MCAR degradation and its effect on forecasting (Stage 4), including corrections and the re-tuning follow-up | **done** |
| The research programme as a whole (five hypotheses H1 to H5, literature survey) | **roughly 35%** |
| Central question (can a system tell network change from observability change?) | **not yet tested**: needs MNAR masks and a drift detector, neither exists |

**Not built:** MAR/MNAR missingness, drift detection, adaptation, uncertainty estimation, neural or graph models, literature survey.

---

## 13. A seven-day plan to know it inside out

| Day | Do | Then check yourself with |
|---|---|---|
| 1 | Sections 1 to 4 of this file; `STAGE0-FOUNDATION.md` §1 to §6 | explain the thermometer analogy and H1 to H5 |
| 2 | Section 5; open each module named; README §3 | retell the life of a run in nine steps |
| 3 | README §4 (Runs 1 and 2, derivation) | `interview.md` §4 |
| 4 | Section 6.1 to 6.2; `docs/stage3/*` | `interview.md` §5 |
| 5 | Section 6.3; `docs/stage4/*` | `interview.md` §6 |
| 6 | `CHANGELOG.md` war stories; README §7 | `interview.md` §8 |
| 7 | `interview.md` §9 to §13; answer the self-test aloud | you can teach it to someone else |

---

## 14. Where each topic goes deeper

| Topic | This file | `interview.md` | Source documents |
|---|---|---|---|
| The research problem | §1 | §0, §7 | `STAGE0-FOUNDATION.md` |
| Networking basics | §3, §4 | §3 | `docs/stage0/`, `docs/stage1/` |
| Testbed and ground truth | §4, §5 | §2, §4 | `README.md` §3, `docs/STAGE_2_CLOSURE.md` |
| Workload and baselines | §6.1 to §6.2 | §5 | `docs/stage3/` |
| Missing telemetry | §6.3 | §6 | `docs/stage4/` |
| Bugs and corrections | §5, §6.3, §11 | §8 | `CHANGELOG.md`, `docs/audit/` |
| Running things | §8 | — (see §12 for what is next) | `README.md` §5 |
| What is done and next | §12 | §12, §16 | `README.md` §8 |
