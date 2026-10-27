# Stage 4 Part B — recorded design decisions

Recorded **2026-10-06**, before any Part B code was written, so that the choice of
telemetry surface is auditable as a deliberate experimental-design decision rather than
discoverable only by noticing that the dataset changed.

---

## Decision 1 — Git state of the four Stage 3 commits

**Required action: none. They were already on the remote.**

Verified rather than assumed, because the previous session ended with the push blocked and
it was reasonable to expect four unpushed commits:

```
git ls-remote origin refs/heads/main
0542fbe71cdeefed8470ccfa0e290cd4396bb766   refs/heads/main
```

Local `HEAD` was the same object, and `git rev-list --left-right --count origin/main...HEAD`
returned `0  0`. So `a04ab07`, `eace019`, `3830b6b` and `0542fbe` are all present on
`github.com/Adarsh6566/adaptive-network-intelligence`. No push was required and no commit
was created to force one.

### A measurement artifact that looked like 17 modified files

Windows `git`, run over `\\wsl.localhost`, reported 17 tracked files as modified:
`STAGE0-FOUNDATION.md`, `STAGE1-DESIGN.md`, five modules in `code/run0/`, and ten
documents under `docs/`. They were **not** modified. `git diff --numstat` returned
`0  0` for every one and `git diff --summary` gave the real story:

```
mode change 100755 => 100644 STAGE0-FOUNDATION.md
...
```

Windows git cannot read Linux permission bits across the UNC path — `ls -l` there reports
every file as `-rw-r--r--` owned by `DELL` — and with `core.fileMode=true` it reads that
as 17 real mode changes. Linux git inside WSL, which can see the actual bits, reports a
clean tree. Committing from Windows would therefore have recorded 17 spurious mode flips
across frozen Stage 0–2 files.

This is the concrete reason behind this repository's rule that **commits are made by Linux
git inside WSL and only pushes are made from Windows** — the rule already stated at the
top of `.gitattributes`, now with a measured failure mode attached to it.

## Decision 2 — Stage 4 Part A committed

```
f704cf6  stage4a: deterministic MCAR observability degradation engine
```

176 files: `code/observability/` (7 modules), `docs/stage4/observability-engine.md`,
`experiments/observability/` (166 files), plus `.gitattributes` and `CHANGELOG.md`.
Committed by Linux git as `bits`; working tree clean afterwards
(`git status --porcelain` empty). No Part B work is included.

### An integrity gap found while staging it

`.gitattributes` carried `-text` for `experiments/runs/**` and `experiments/prediction/**`
but **not** for `experiments/observability/**`, so the catch-all `* text=auto eol=lf`
still governed the new tree. Nine of the staged files are CRLF, because Python's `csv`
module writes RFC-4180 line endings. Committing under the catch-all would have normalized
all nine, and the determinism result Part A reports —

```
40% MCAR regenerated twice -> sha256 d168c042...d2d7, 110,068 bytes
```

— would not have reproduced from a clone, making the engine's central claim uncheckable
from the repository that asserts it. `experiments/observability/** -text` was added before
the commit, and all 176 staged blobs were then verified byte-identical to disk. The same
defect cost `experiments/prediction/` a 56,913-byte file becoming a 56,738-byte blob on
2026-10-05; this time it was caught before the first commit rather than after.

## Decision 3 — telemetry surface: Δ = 1 s, horizon unchanged at H = 10 s

```
input telemetry resolution   Δ = 1 second
prediction horizon           H = 10 seconds   (= 10 bins ahead at Δ = 1 s)
```

**The forecasting problem is unchanged.** The conceptual target remains *predict network
utilization 10 seconds ahead*. Stage 4 is not a new forecasting task; it is the Stage 3
task observed through a degraded telemetry channel. Exactly two things change from
Stage 3:

1. telemetry resolution becomes 1 second;
2. telemetry is progressively degraded by the validated MCAR engine.

The underlying network workload is the same canonical Stage 3 run,
`s3pilot_workload_v1_20261005T092544Z`. No new network experiment is performed and no
Stage 2 or Stage 3 artifact is modified.

### Why the surface changes, stated as a design decision

The Δ = 10 s series holds 180 bins, of which the Stage 3 test window is 36. Under MCAR
with no imputation that window cannot support the high-missingness conditions: at 40 % it
yields on the order of 13 usable points and at 80 % on the order of 1–2. Stage 3 could
not resolve a 1–12 % MAE difference with all 36 points available, so a degradation curve
estimated from 1–13 points would be uninterpretable. The Δ = 1 s series holds 1,804
complete bins over the same wall-clock window, which is what makes the same 10-second
horizon evaluable across all seven rates and all 20 mask replicates.

This is a change of *measurement resolution*, not of dataset or of question. Both series
are derived from the same packet captures of the same run: Stage 1 chose 100 ms counter
sampling precisely so that Δ would be a derived parameter, and
`derived/link_telemetry_1s.csv` was produced by the same `derive.py` as the 10 s table.

### What this costs, recorded now rather than discovered later

1. **The 1 s series is not the 10 s series with more points.** Averaging over 10 s
   suppresses short-timescale variance, so the 1 s surface is noisier per bin and its
   autocorrelation structure is not the one Stage 3 characterised. Stage 3's measured
   lag-1 ACF of 0.73–0.78 is a property of 10 s bins and must not be carried over as if
   it described this surface; it is re-measured in Part B.
2. **Lags are re-expressed in seconds, not copied as indices.** Stage 3's `SHORT_LAGS`
   of 1, 2, 3, 4, 7, 13 bins meant 10–130 s of reach. Preserving the *index* at Δ = 1 s
   would shrink that reach to 1–13 s and quietly change every model. Temporal reach is
   preserved instead, so the comparable quantity is seconds.
3. **The bootstrap block length is re-expressed in seconds too.** `compare.BLOCK_LEN = 6`
   was 60 s at Δ = 10 s; 60 s at Δ = 1 s is 60 bins.
4. **The seasonal period is unchanged in seconds.** The injected cycle is 600 s, which is
   60 bins at Δ = 10 s and 600 bins at Δ = 1 s.
5. **Splits preserve wall-clock periods, not bin indices.** Stage 3 used TRAIN [0, 108),
   VAL [108, 144), TEST [144, 180) in 10 s bins, i.e. seconds [0, 1080), [1080, 1440),
   [1440, 1800). At Δ = 1 s the same periods are bins [0, 1080), [1080, 1440),
   [1440, 1800), so train/validation/test cover the identical stretches of the run and the
   held-out event sits in the same place. The 4 complete bins after 1800 s are dropped.
6. **The ±3-bin event guard becomes ±30 bins**, preserving ±30 s.

### One design question Part A left open, and how Part B answers it

Part A recorded that *persistence under missingness is forward-fill*, and left the
resolution to Part B. Part B does not hide it: **the missingness-handling strategy is
promoted to an explicit experimental factor**, evaluated as a declared variable rather
than chosen silently.

- `strict` — a prediction is produced only when every input the model requires is
  actually observed. No value is ever invented. Coverage falls as the rate rises, and
  that fall is itself a reported result.
- `lofc` — last observation carried forward, with `bins_since_last_observed` recorded for
  every prediction. This *is* forward-fill, named as such, so a reader can see exactly
  which rows depended on stale inputs and how stale they were.

Reporting both is the only honest way to keep the Stage 3 baseline comparable while
obeying the rule that missing values are not silently imputed.

### Scoring: a fixed test set, degraded inputs

**Assumption stated explicitly, because it is consequential and was not specified.**
Predictions are scored against the canonical complete telemetry on the **full 360-bin
test window at every rate**. Missingness degrades what the predictor may *see*; it does
not change what actually happened, and ground truth is known offline.

The alternative — scoring only on bins whose target was itself observed — was rejected
because it shrinks the test set as the rate rises (360 bins at 0 % down to ~72 at 80 %)
and so confounds *worse predictions* with *fewer and differently-selected points*. Under
a fixed test set, a change in MAE across rates is attributable to input degradation
alone. Ground truth is used only to score, never as a model input; the leakage tests
enforce that.

Part A's report framed the power problem as needing "input and target present". That
conservative framing is superseded here: requiring the target to be observed is the wrong
choice for this question, and only inputs are degraded.

> **Clarification, 2026-10-27.** The decision above is about **scoring** the test window.
> It was implemented as if it also covered **training**, which it does not: the fitted
> models were trained on complete-series labels, including bins the mask had removed. A
> model can only learn from labels that were collected, so training rows now require an
> observed target (`pb_ladder.training_rows`), while test scoring keeps the full 360-bin
> window exactly as decided here. See `prediction-under-missingness.md` §8.

---

## Scope boundaries for Part B

Not implemented, deliberately: MAR, MNAR, drift detection, adaptation, neural models,
GNNs, new network experiments. Part B stops at Checkpoint B.
