# Re-validation of historical runs (Milestone 2, 2026-10-27)

Every run under `experiments/runs/` re-validated without modifying any run directory. The
per-run files and `summary.json` come from the validators after the review fix that follows
`1c5f15a` (time-based sustained CPU, capped pcap reads). They first ran at `b4f2919`, and no
check changed status between the two. `comparison_vs_7e2a972.txt` is from the `b4f2919` run;
statuses are unchanged since, and only the CPU gate's detail wording differs. Procedure and interpretation:
[`../milestone2-provenance-and-validation.md`](../milestone2-provenance-and-validation.md) §4.

| File | Contents |
|---|---|
| `<run_id>.json` | One per run, including `run0_smoke_20261027T071842Z`, which was added after the comparison was made. Each holds the stored verdict (the run's own `validation.json`), new result with every check's status and detail, and the checks that are not ok split into `regressed` (passed when first validated) and `not_ok_new_check` (did not exist then) |
| `summary.json` | One row per run |
| `comparison_vs_7e2a972.txt` | The same runs validated **today** by the pre-Milestone-2 validators (`7e2a972`) and by the new ones, check by check. This isolates the effect of this milestone's changes from the validator changes made between each run's date and 2026-10-06 |

Notes for reading them:

- `no residual Mininet state after cleanup` inspects the live host, so in a re-validation it
  describes the host on 2026-10-27, not the host after that run. It is excluded from
  `verdict_excluding_live_residue` and from the comparison (whose totals are therefore one
  lower than the per-run files').
- `diamondplus_topo_*` are topology-check records validated by `topo_check.py`, not by a runner
  validator, and are skipped. Three directories have no `manifest.yaml` and are skipped.
- Absolute paths in details read `/root/ani/experiments/runs/...`: the runs were recorded at that
  path and re-validated through a read-only overlay mounted there.
