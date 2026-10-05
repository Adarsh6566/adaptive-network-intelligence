# INVALID RUN -- host realtime clock stepped mid-run

**Do not use this artifact as a dataset.** It is preserved as evidence, not as data.

`validation.txt`: **28 PASS / 2 FAIL**

```
[FAIL] realtime and monotonic clocks agree   clock_skew_s=7412.80703
                                             (realtime 9216.810149s vs monotonic 1804.003119s)
[FAIL] every bin has a counter measurement   8880 bins without one
```

## What happened

The Windows host suspended **twice** during the run. `CLOCK_MONOTONIC` froze with it;
`CLOCK_REALTIME` jumped forward on resume. Since pcap packet timestamps and counter
wall-times are realtime, the recorded measurement window spans 9,216.8 s of realtime
while containing only 1,804.0 s of actual running time.

Located three independent ways, all agreeing:

| evidence | finding |
|---|---|
| `events.jsonl` (`t_wall_utc` - `t_run_s`) | constant through `probe_start`, then **+7412.807 s** |
| counter series on R1-c1 | largest realtime gap **7174.9 s** at `t_run` 466.8 s; **2** gaps > 1 s |
| `raw/pcap/R1-c1.pcap` | largest inter-packet gap **7174.7 s**, 405.9 s into the window |

So the first step landed **405.9 s into the measurement window**, leaving 405.9 s of
contiguous capture before it and 1,636.2 s after, split again by a second ~238 s step.

Monotonic gaps > 1 s: **0**. The experiment itself never stalled; only the clock moved.

## Why it is not repairable

libpcap timestamps cannot be un-stepped. The packets carry realtime values from both
sides of the discontinuity with no record of per-packet offset, so there is no way to
reconstruct a single consistent time base. Derivation over the recorded window produces
922 bins per direction instead of 181, **740 of them (80.3%) phantom empties**, which
would dilute every average computed from them.

This is the documented pathology of README issue #15 -- the same failure that produced a
10,016 s window holding 303 s of traffic on 2026-09-30, and the reason `clock_skew_s` is
recorded and checked. It is not a new defect.

## What this run DOES establish

In monotonic time, which is intact, the corrected Stage 3 implementation behaved
exactly as intended over a full 31-minute run:

- window 1804.003 s monotonic (1800 + 2 wait + 2 quiet, exact)
- UDP fidelity **1.000000 on all 12 streams**; 12/12 ran their whole schedule
- short TCP **4,735 / 4,735** transfers completed
- long TCP slept its configured offsets -- 12.689 / 16.994 / 14.489 / 19.925 s -- and
  each `sleep + elapsed` sums to 1860 s, i.e. staggered start and common end
- capture drops **0** across 22 interfaces; host CPU max 29.2%; teardown clean

Note which check did NOT fail: PCAP-vs-counter byte agreement still passed. Every byte
is present; only its timestamp is wrong. Byte totals survive a clock step, time
alignment does not -- which is why the clock check has to be separate from the
reconciliation check.

## Superseded by

The canonical run relaunched after this one, with host keep-awake held for the session.
See `docs/stage3/workload-design.md`.
