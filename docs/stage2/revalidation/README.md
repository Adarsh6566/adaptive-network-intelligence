# Re-validation of historical runs (Milestone 2, 2026-10-27)

Every run under `experiments/runs/` re-validated with the validators at commit
`b4f2919`, without modifying any run directory. Procedure and interpretation:
[`../milestone2-provenance-and-validation.md`](../milestone2-provenance-and-validation.md) §4.

| File | Contents |
|---|---|
| `<run_id>.json` | Stored verdict (the run's own `validation.json`), new result with every check's status and detail, and the checks that are not ok split into `regressed` (passed when first validated) and `not_ok_new_check` (did not exist then) |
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
