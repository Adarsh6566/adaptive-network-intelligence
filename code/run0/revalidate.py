"""Re-validate historical runs with the current validators, without touching them.

    python3 code/run0/revalidate.py <runs_dir> <out_dir>

Writes one <run_id>.json per run plus summary.json into out_dir. Nothing is written
under runs_dir: validators are called with write_artifacts=False where they support
it. Two validators can still derive telemetry into a run's derived/ directory when it
is absent (validate_run2, validate_workload), so the procedure in
docs/stage2/milestone2-provenance-and-validation.md runs this over a read-only overlay
and reports whatever the overlay captured.

The stored validation.json of each run is compared check-by-check with the new
result, so every verdict change is attributable to a named check.

The residue check reads the LIVE host, so in a re-validation it describes the host
today, not the host after that run. It is reported but excluded from verdict changes.
"""

import json
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))

LIVE = "no residual Mininet state after cleanup"


def pick(run_dir: Path):
    """Same dispatch as run0.main(), read from the run's recorded manifest."""
    if run_dir.name.startswith("diamondplus_topo_"):
        return None, "topology-check record; validated by topo_check.py, not a runner validator"
    m = run_dir / "manifest.yaml"
    if not m.is_file():
        return None, "no manifest.yaml -- the run did not reach artifact writing"
    cfg = yaml.safe_load(m.read_text(encoding="utf-8")) or {}
    if cfg.get("workload"):
        import validate_workload
        return (lambda d: validate_workload.validate(d)), "validate_workload"
    if (cfg.get("events") or {}).get("enabled"):
        import validate_run2
        return (lambda d: validate_run2.validate(d, write_artifacts=False)), "validate_run2"
    if (cfg.get("topology") or {}).get("kind") == "routed_static":
        import validate_run1
        return (lambda d: validate_run1.validate(d, write_artifacts=False)), "validate_run1"
    import validate
    return (lambda d: validate.validate(d)), "validate"


def _stored(run_dir: Path):
    p = run_dir / "validation.json"
    if not p.is_file():
        return None
    v = json.loads(p.read_text(encoding="utf-8"))
    return v if isinstance(v, list) else v.get("checks", [])


def revalidate(run_dir: Path) -> dict:
    fn, which = pick(run_dir)
    stored = _stored(run_dir)
    out = {"run_id": run_dir.name, "validator": which,
           "stored": None if stored is None else {
               "checks": len(stored), "passed": sum(1 for c in stored if c.get("ok")),
               "verdict": "PASS" if stored and all(c.get("ok") for c in stored) else "FAIL"}}
    if fn is None:
        out["new"] = {"verdict": "SKIPPED", "reason": which}
        return out
    res = fn(run_dir)
    n = res.counts()
    artifact_checks = [c for c in res.checks if c["name"] != LIVE]
    out["new"] = {
        "checks": len(res.checks), **n,
        "verdict": "PASS" if res.passed else "FAIL",
        "verdict_excluding_live_residue":
            "PASS" if artifact_checks and all(c["ok"] for c in artifact_checks) else "FAIL",
        "not_ok": [c for c in res.checks if not c["ok"]],
        "checks_detail": res.checks,
    }
    # A check can be not-ok now for two different reasons: it passed when the run was
    # first validated (a regression), or it did not exist then (a new or renamed check).
    old = {c["name"]: c.get("ok") for c in (stored or [])}
    out["regressed"] = [c["name"] for c in artifact_checks
                        if not c["ok"] and old.get(c["name"]) is True]
    out["not_ok_new_check"] = [c["name"] for c in artifact_checks
                               if not c["ok"] and c["name"] not in old]
    out["newly_ok"] = [c["name"] for c in artifact_checks
                       if c["ok"] and old.get(c["name"]) is False]
    return out


def main():
    runs, dst = Path(sys.argv[1]), Path(sys.argv[2])
    dst.mkdir(parents=True, exist_ok=True)
    summary = []
    for d in sorted(p for p in runs.iterdir() if p.is_dir()):
        rec = revalidate(d)
        (dst / f"{d.name}.json").write_text(json.dumps(rec, indent=2), encoding="utf-8")
        new = rec["new"]
        row = {"run_id": d.name, "validator": rec["validator"],
               "stored": rec["stored"] and f"{rec['stored']['passed']}/{rec['stored']['checks']} "
                                           f"{rec['stored']['verdict']}",
               "new": new["verdict"] if new["verdict"] == "SKIPPED" else
                      f"{new['pass']}/{new['checks']} {new['verdict_excluding_live_residue']}"
                      f" (fail {new['fail']}, unavailable {new['unavailable']})",
               "regressed": rec.get("regressed", []),
               "not_ok_new_check": rec.get("not_ok_new_check", [])}
        summary.append(row)
        print(f"{row['run_id']:<46} {str(row['stored']):<12} -> {row['new']}"
              + (f"  REGRESSED: {row['regressed']}" if row["regressed"] else "")
              + (f"  NEW-CHECK: {row['not_ok_new_check']}" if row["not_ok_new_check"] else ""),
              flush=True)
    (dst / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
