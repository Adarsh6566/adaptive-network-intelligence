# Milestone 2 — Provenance and Enforced Validation

**Date:** 2026-10-27 · **Scope:** re-scoped from an audit of a stale Windows-side copy
([`../audit/2026-10-27-project-audit.md`](../audit/2026-10-27-project-audit.md)) to this
repository. Nothing in the frozen apparatus (Stage 2 closure §11) changed behaviour: no topology,
traffic, capture, counter or threshold change. Every change is to provenance recording,
validation, or the capture *reader*.

| Commit | Change |
|---|---|
| `24526bc` | `env.json` records the real git commit; CPU model and clock-sync state |
| `d9d4355` | Shared acceptance gates (`code/run0/gates.py`) enforced by all validators; 34 tests |
| `b4f2919` | Streamed pcap reader; partial captures detected and failed; 43 tests |
| `5a0c043` | Read-only re-validation of every historical run ([`revalidation/`](revalidation/)) |
| `1c5f15a` | New Run 0 on committed code, and this record |
| follow-up | Review fixes: sustained CPU measured as time; non-increasing timestamps reported, not raised; pcap reads capped at the bytes left in the file; this document's §2–§4 corrected; 50 tests |

## 1. The provenance defect

The harness runs as root; the checkout is owned by the working user. git refuses that
("dubious ownership"), and `env_record._git_state` read any non-zero exit as *not a git
repository*, recorded with status `ok`. **Every run before 2026-10-27 — including the frozen
Run 1, Run 2 and the Stage 3 pilots — records `"not a git repository"` instead of a commit.**
Derived datasets were not affected: `derive_run.py` and the Stage 3/4 scripts already passed
`-c safe.directory`.

This cannot be repaired retroactively. The historical runs can be associated with code only by
date against `git log`. From `run0_smoke_20261027T071842Z` on, `env.json` carries `commit`,
`dirty` (tracked modifications only) and `untracked_count`.

## 2. Acceptance gates

"Unavailable" means the gate could not be evaluated; it is never counted as a pass.

| Gate | Measurement source | Formula | Denominator | Threshold | Threshold origin |
|---|---|---|---|---|---|
| Manifest checksum | `manifest.yaml` bytes; `manifest.sha256` | sha256(file) = recorded; legacy runs: sha256(canonical JSON of the loaded YAML) = recorded | — | exact | `manifest.write` docstring (existing design); now enforced |
| Capture drop rate | tcpdump exit statistics, `raw/capture_stats.json` | max over interfaces of dropped ÷ (captured + dropped) | captured + dropped, per interface | ≤ 0.1 % | A.5 / config `max_capture_drop_pct` (existing). Missing drop count is now unavailable, not 0 |
| Capture completeness | pcap record headers (`pcap_reader.scan`) | trailing bytes after the last whole record | — | 0 | New. A partial record means the writer was cut off |
| tcpdump early exit | `stop_method` in capture stats | count of captures already exited at teardown | — | 0 | Existing; Run 0 no longer requires a non-zero exit code |
| Sender = sink (Run 0) | `raw/generator_stats.json` | sent − received | — | 0 | Run 0 single unshaped link; matches `validate_run1`'s existing equality |
| Flow wire size (Run 0) | pcap `orig_len` of every packet to the flow's port | set of sizes per interface | — | exactly {payload + 42} | Part A arithmetic (1000 + 8 + 20 + 14 = 1042) |
| PCAP vs counters | pcap `orig_len` sum vs Δ(rx_bytes + tx_bytes) between the first and last counter samples in the window | \|pcap − counter\| ÷ counter | counter bytes | ≤ 0.5 %; Run 1 also ≤ 3 packets skew | Stage 1 rule (existing, unchanged) |
| Host CPU peak | `raw/host_metrics/host_metrics.csv` (`/proc/stat` jiffy deltas, 1 s) | max sample over the whole run | busy ÷ total jiffies per sample | < 90 % | A.5 #4 (existing); config `max_cpu_percent` |
| Host CPU sustained | same | longest unbroken stretch of samples > 70 %, measured as **elapsed time**: each sample covers (t[i−1], t[i]], since it is a jiffy delta since the previous read, clipped to the measurement window | — | < 10 s (a stretch of exactly 10 s fails) | A.5 #4 says "sustained > 70 %" without defining *sustained*. **10 s = one derivation bin: Milestone 2 decision D1.** Non-increasing timestamps → unavailable |
| Required inputs | file presence | missing list | — | none | New; a missing file used to crash the validator |
| Validator completion | exception guard | exception type and message | — | none | New |
| Residual state | live host: Mininet links, `s<N>` bridges, Mininet processes, tcpdump | counts | — | 0 | Existing; `ip netns list` removed (always 0 under Mininet) |

*Review correction.* The sustained gate as first committed (`d9d4355`) counted consecutive
samples against a limit derived from the median spacing. That let through exactly the case it
exists for. Under load the sampler is delayed, so a 15 s stall at 80 % arrives as one sample. A
1 s-sampled stretch inside a 0.1 s-sampled run needed 101 samples. Float noise also let exactly
10.0 s pass. A median gap of 0 raised `ZeroDivisionError` and skipped every later check.
Tests for each case fail against `d9d4355`–`1c5f15a` and pass now. Re-validated with the
corrected gate, no historical run changed the status of any check.

Unchanged and still enforced where they were: link rates ≤ 2 %, probe loss 0 % (Run 1) and RTT
band (Run 0-TC), clock-step detection, warm-up exclusion, counter cadence and resets.

**Latency.** Ping probes already exist (`probes.py`) and are gated in `validate_run1` (0 % loss)
and in the Run 0-TC validator (RTT within −5 %/+20 % of the configured delay). Nothing new was
needed for calibration runs.

## 3. Streamed pcap reader

`read()` and `iter_packets()` loaded each capture whole. They now share one chunked record
parser (8 MB chunks). On the largest capture (312 MB, 2.91 M records): peak RSS 406 MB → 53 MB,
4.0 s → 3.9 s.

**Equivalence.** The previous implementation (from `7e2a972`) and the new one were compared on
all 477 captures of Runs 0–2 and the canonical Stage 3 pilot (6.23 GB, 57.4 M records), on three
outputs: whole-file `read()`, `read()` over the middle half of the capture, and a sha256 over
every `(ts, orig_len, frame)` from `iter_packets()`. All three were identical on every file;
6 empty captures have no window to compare. Re-deriving `s3pilot_workload_v1_20261005T092544Z`
with the new reader reproduces the committed `link_telemetry_10s.csv` (sha256 `d8238ac9…`)
and `flow_attribution.csv` byte for byte. None of the 477 captures is partial. After the
review fix below, the comparison was repeated on 481 captures (the same 477 plus the new run's
4), with the same result.

**What the real captures do not exercise.** They are all little-endian, microsecond-resolution
files that end cleanly. During the review, synthetic files were compared old against new with
identical results:
- big-endian and nanosecond formats;
- empty, header-only and bad-magic files;
- zero-length records, and records larger than the chunk;
- partial headers and bodies at end of file;
- non-monotonic timestamps;
- chunk sizes of 1–4096 bytes.

The committed tests cover chunk-boundary independence, truncation, partial headers and the
corrupt-length case below. They do not cover the other formats.

*Review correction.* A corrupt record header claiming ~4 GB made the first streamed version
request that much in one `read()`: a 4.3 GB allocation on a 500-byte file, where the whole-file
reader simply stopped. Reads are now capped at the bytes left in the file. The case reports
`complete: false` with the same packets as before, at 8 MiB peak.

## 4. Re-validation of history

`code/run0/revalidate.py` ran over all 43 run directories through a read-only overlay of
`experiments/runs`, mounted at `/root/ani/experiments/runs` (the path the artifacts recorded).
Two validators derive telemetry when `derived/` is missing; those 32 files landed in the scratch
layer. The sha256 of all 2,711 historical files was identical before the work, after
re-validation, and after the new run.

The pre-Milestone-2 validators (`7e2a972`) were run on the same data in the same way, and the
two compared check by check ([`revalidation/comparison_vs_7e2a972.txt`](revalidation/comparison_vs_7e2a972.txt)):

- **Among checks with the same name in both versions, none changed status.** No check that
  passed now fails, and none that failed now passes.
- **The other differences are added or replaced checks**, and every replacement is stricter. In
  the Run 0 validator:
  - `tcpdump: drop stats available` became `capture drop rate <= 0.1%`;
  - `packet sizes match expected wire size` (any interface's largest frame) became
    `flow packets are exactly the expected wire size on every interface`;
  - `host_metrics summary exists` and `host CPU within validity threshold (<90% peak)` became
    the two CPU gates.

  The comparison file matches checks by name and lists a removed check only when it had
  failed. So removed checks that passed do not appear there; they are the replacements just
  listed.
- **Frozen reference runs still pass:** `run1_diamond_20260929T062930Z` 38/38,
  `run2_c1_failure_20260930T095742Z` 54/54, `s3pilot_workload_v1_20261005T092544Z` 33/33
  (artifact checks).
- `run0_smoke_20260925T054452Z` (the original Run 0) and two shakeouts predate host-metrics
  recording, so the two CPU gates are unavailable. The pre-Milestone-2 validator already failed
  them, on "host_metrics summary exists".
- Two incomplete runs that crashed the old validators now report their missing inputs.
- `run0tc_calib_20260925T062351Z` was stored as FAIL and passes today under **both** old and new
  validators: its stored failures were the strict zero-inversion timestamp check and the
  pre-alignment byte-exact check, both replaced before Stage 2 closed.

**Found by re-validation: `capture.py` parses only the plural.** Its regexes match
`N packets captured`. tcpdump prints `1 packet captured`, so on a near-idle interface the count
is `None` (`run1_shakeout_20260925T085355Z`, four interfaces). The drop gate was refined so that
a recorded 0 drops is 0 %. A capture that dropped exactly one packet still reads `None`, which
is now unavailable rather than zero. Fixing the parser is an apparatus change and was **not**
made.

## 5. Run 0 on committed code

`run0_smoke_20261027T071842Z`, `configs/run0.yaml` unchanged, commit `5a0c043`, `dirty: false`.

| | `…20260925T054452Z` (original) | `…20260925T063830Z` | `…20261027T071842Z` (new) |
|---|---|---|---|
| Recorded commit | none ("not a git repository") | none | `5a0c043`, clean |
| Warm-up / measured | 0 / 60 s | 30 / 60 s | 30 / 60 s |
| Sender / sink | 6000 / 6000 | 9000 / 9000 | 9000 / 9000 |
| Flow packets per interface (whole capture) | 6000 | 9000 | 9000 (also by `tcpdump -r` itself) |
| Flow packets in window (intended 6000) | — | 6001 | 6003 |
| Flow wire size | 1042 | 1042 | 1042 on all 36,000 flow records |
| Kernel drops | 0 | 0 | 0 |
| PCAP vs counters | 0, 0, 0, +110 B | byte-exact 4/4 | byte-exact 4/4 |
| Final counter sample after last tcpdump stop | no (the +110 B) | — | yes, by 0.269 s |
| Host CPU max / mean | not recorded | — | 1.124 % / 0.091 % |
| Validation at the time | 29/29 | 37/37 | **41/41** |
| Re-validated 2026-10-27 | 32/34 (CPU unavailable) | 40/40 | — |

The in-window flow count exceeds the intended 6000 by 1 (September) and 3 (new run). The
warm-up boundary falls a few packets early relative to the traffic phase: 2997 packets were
excluded rather than 3000. Both runs are within the existing ±2 % tolerance. Not investigated
further here.

## 6. Open

| Item | Next action |
|---|---|
| `capture.py` singular-count parse | Change the three regexes to `packets?` with a test, as a reviewed apparatus fix |
| Historical runs carry no commit | None possible; cite this document when quoting their provenance |
| Offered load has no recorded time origin (rows are seconds from `traffic_start`) | Add an origin field; not a model input, so low priority |
| `run0-results.md` says 30/30; the stored result is 29/29 | Correct the document |
| `validate_run2` / `validate_workload` derive into the run directory when `derived/` is absent | Give derivation a `write_artifacts` switch like `validate_run1` |
| `env_record._run` ignores return codes (pre-existing) | Record non-zero exits as unavailable. `chronyc` reports "Not synchronised" while `timedatectl` reports NTP synchronised, which means chronyd is not the active time daemon; both are recorded verbatim |
| `late_ticks` counts every late tick, not "fell behind at least once" | Rename or fix the comment |
| `code/run0/__pycache__` is root-owned | Run the harness with `PYTHONDONTWRITEBYTECODE=1`, or `chown` once |
