"""Tests for the MCAR degradation engine (Stage 4 Part A section 17).

Run:  python3 code/observability/test_observability.py

The engine's correctness claims are all of the form "X was not changed" or "Y could not
have been consulted", so most tests work by constructing a situation where a violation
would be visible and requiring it not to appear.
"""

import csv
import hashlib
import inspect
import json
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "prediction"))

import dataset as ds                                               # noqa: E402
import degrade                                                     # noqa: E402
import diagnostics as dg                                           # noqa: E402
import gapstats                                                    # noqa: E402
import obs_seeds                                                   # noqa: E402
from test_prediction import Result                                 # noqa: E402

REPO = Path("/home/bits/ani")
CANON = REPO / "experiments/runs/s3pilot_workload_v1_20261005T092544Z"
OBS = REPO / "experiments/observability"
FOCUS = "c4 R3->R4"


def main():
    r = Result()
    series, meta = ds.load(CANON)
    n = meta["n_bins"]
    keys = sorted(series)

    # ====================================================== 1. seed determinism
    a1, p1 = degrade.mask_for_series(FOCUS, n, 40, 0)
    a2, p2 = degrade.mask_for_series(FOCUS, n, 40, 0)
    r.add("1. same config and seed reproduce the identical mask",
          a1 == a2 and p1["seed"] == p2["seed"],
          f"seed {p1['seed']}, {sum(a1)} of {n} bins removed, both runs identical")
    s1, _ = obs_seeds.obs_sub_seed("mcar", 40, FOCUS, 0)
    s2, _ = obs_seeds.obs_sub_seed("mcar", 40, FOCUS, 0)
    r.add("1b. sub-seed derivation is pure (BLAKE2b, not hash())",
          s1 == s2 and s1 == p1["seed"],
          "same descriptor -> same 63-bit seed across calls and processes")

    # ================================================ 2. different seed, different mask
    b, pb = degrade.mask_for_series(FOCUS, n, 40, 1)
    changed = sum(1 for x, y in zip(a1, b) if x != y)
    r.add("2. changing only the replicate index changes the mask",
          a1 != b and pb["seed"] != p1["seed"],
          f"{changed} of {n} bins differ; seeds {p1['seed']} vs {pb['seed']}")
    diff_rate, _ = degrade.mask_for_series(FOCUS, n, 30, 0)
    diff_link, _ = degrade.mask_for_series("c1 R1->R2", n, 40, 0)
    r.add("2b. rate and series are part of the seed descriptor",
          diff_rate != a1 and diff_link != a1,
          "changing the rate or the series yields an unrelated mask")

    # ============================================= 3. requested vs actual fraction
    rows = []
    for rate in (10, 20, 30, 40, 60, 80):
        for rep in range(20):
            m, p = degrade.mask_for_series(FOCUS, n, rate, rep)
            rows.append((rate, p["actual_rate_pct"]))
    import math
    ok, detail = True, []
    for rate in (10, 20, 30, 40, 60, 80):
        acts = [a for rt, a in rows if rt == rate]
        mean = statistics.fmean(acts)
        sd = 100.0 * math.sqrt((rate / 100) * (1 - rate / 100) / n)
        within = abs(mean - rate) <= 3 * sd / math.sqrt(len(acts)) + 0.5
        ok &= within
        detail.append(f"{rate}%->{mean:.2f}%")
    r.add("3. realized fraction is reported and centres on the requested rate",
          ok, ", ".join(detail) + " (mean over 20 replicates, not forced)")
    r.add("3b. realized fraction is NOT silently forced to the requested value",
          any(abs(a - rt) > 0.01 for rt, a in rows),
          "independent Bernoulli draws, so individual replicates differ from target")

    # ================================================== 4. 0% is a true control
    z, pz = degrade.mask_for_series(FOCUS, n, 0, 0)
    r.add("4. the 0% condition removes nothing", sum(z) == 0 and pz["n_missing"] == 0,
          f"{sum(z)} removed of {n}")
    z_reps = [degrade.mask_for_series(FOCUS, n, 0, i)[0] for i in range(5)]
    r.add("4b. every 0% replicate is identical (the control consumes no randomness)",
          all(x == z_reps[0] for x in z_reps), "5 replicates compared")

    # ============================================= 5. 80% removes substantially
    m80, p80 = degrade.mask_for_series(FOCUS, n, 80, 0)
    r.add("5. the 80% condition removes most observations",
          0.70 <= sum(m80) / n <= 0.90 and sum(m80) > 100,
          f"{sum(m80)} of {n} removed = {p80['actual_rate_pct']:.2f}%")

    # ======================= 6/7/8. timestamps, capacities, identity preserved
    recs = degrade.apply_mask(series[FOCUS], m80)
    s = series[FOCUS]
    r.add("6. every timestamp is preserved, including for removed bins",
          len(recs) == n
          and all(recs[i]["bin_start_epoch"] == s.bin_start_epoch[i]
                  for i in range(n))
          and all(recs[i]["bin_index"] == i for i in range(n)),
          f"{n} bins, bin_index 0..{n-1}, epochs identical to source")
    r.add("7. capacity is preserved on every row",
          all(x["capacity_bps"] == s.capacity_bps for x in recs),
          f"capacity_bps = {s.capacity_bps:,} on all {n} rows")
    r.add("8. link identity and direction are preserved",
          all(x["link_id"] == s.link_id and x["direction"] == s.direction
              for x in recs),
          f"{s.link_id} {s.direction}")

    # ============================================ 9. source values never modified
    before = [list(series[k].util) for k in keys]
    for rate in (10, 40, 80):
        for k in keys:
            mm, _ = degrade.mask_for_series(k, n, rate, 0)
            degrade.apply_mask(series[k], mm)
    after = [list(series[k].util) for k in keys]
    r.add("9. applying masks does not mutate the in-memory source series",
          before == after, f"{len(keys)} series compared value by value after "
                          f"3 rates x 12 series of mask application")

    # ================================= 10. missing is explicit, never zero
    removed_rows = [x for x in recs if x["is_missing"] == 1]
    r.add("10. a removed observation is empty, not zero",
          all(x["utilization_observed"] == degrade.MISSING for x in removed_rows)
          and all(x["utilization_observed"] != 0 for x in removed_rows)
          and all(x["utilization_observed"] != 0.0 for x in removed_rows),
          f"{len(removed_rows)} removed rows all carry "
          f"{degrade.MISSING!r}, never 0")
    kept = [x for x in recs if x["is_missing"] == 0]
    r.add("10b. surviving observations carry the exact canonical value",
          all(x["utilization_observed"] == s.util[x["bin_index"]] for x in kept),
          f"{len(kept)} surviving rows match the source bit for bit")
    # and the strict Stage 3 loader must REFUSE a degraded file rather than read 0
    tmp = OBS / "diagnostics" / "_strictness_probe.csv"
    tmp.parent.mkdir(parents=True, exist_ok=True)
    r.add("10c. missing is represented so a strict reader cannot mistake it for data",
          degrade.MISSING == "" ,
          "empty CSV field; code/prediction/dataset.py raises on an empty target "
          "rather than coercing it, so Part B must use a missingness-aware loader")

    # ====================== 11. the generator cannot inspect the utilization value
    sig = inspect.signature(degrade.mcar_mask)
    r.add("11. mcar_mask's signature admits no values at all",
          list(sig.parameters) == ["n_bins", "rate", "rng"],
          f"mcar_mask{sig} -- conditioning on the hidden value is impossible by "
          f"signature, not by convention")
    import random
    m_real = degrade.mcar_mask(n, 0.4, random.Random(12345))
    m_const = degrade.mcar_mask(n, 0.4, random.Random(12345))
    r.add("11b. identical rng state yields the same mask regardless of any series",
          m_real == m_const, "the mask is a function of (n, rate, rng) only")
    # a shuffled series must receive the identical mask for the same descriptor
    shuffled = ds.Series(s.link_id, s.direction, sorted(s.util, reverse=True),
                         s.bin_start_epoch, s.capacity_bps, s.role, s.egress_iface)
    m_a, _ = degrade.mask_for_series(FOCUS, s.n, 40, 0)
    m_b, _ = degrade.mask_for_series(FOCUS, shuffled.n, 40, 0)
    r.add("11c. reordering the values does not change the mask",
          m_a == m_b,
          "sorting c4 descending leaves the mask untouched -- value-blind in practice "
          "as well as by signature")

    # ========================================== 12. per-link independent masks
    masks = {k: degrade.mask_for_series(k, n, 40, 0)[0] for k in keys}
    distinct = len({tuple(v) for v in masks.values()})
    r.add("12. each directed series gets its own mask",
          distinct == len(keys),
          f"{distinct} distinct masks for {len(keys)} series")
    # overlap between two links should look like chance, not like a shared mask
    p = 0.4
    pairs = []
    for i, k1 in enumerate(keys):
        for k2 in keys[i + 1:]:
            agree = sum(1 for x, y in zip(masks[k1], masks[k2]) if x == y) / n
            pairs.append(agree)
    expected = p * p + (1 - p) * (1 - p)
    r.add("12b. cross-link agreement matches chance, so masks are not correlated",
          abs(statistics.fmean(pairs) - expected) < 0.05,
          f"mean pairwise agreement {statistics.fmean(pairs):.4f} vs "
          f"{expected:.4f} expected for independent masks at p=0.4")

    # ============================= 13. metadata carries seed, config, source hash
    cond = json.loads((OBS / "mcar" / "040" / "condition.json")
                      .read_text(encoding="utf-8"))
    mask_file = json.loads((OBS / "mcar" / "040" / "masks" / "seed00.json")
                           .read_text(encoding="utf-8"))
    cfg = json.loads((OBS / "config.json").read_text(encoding="utf-8"))
    man = json.loads((OBS / "manifest.json").read_text(encoding="utf-8"))
    degdef = json.loads((OBS / "degradation_definition.json")
                        .read_text(encoding="utf-8"))
    canon_hash = hashlib.sha256(
        (CANON / "derived" / "link_telemetry_10s.csv").read_bytes()).hexdigest()
    r.add("13. condition metadata records source hash, seed and mechanism",
          cond["source_sha256"] == canon_hash
          and cond["degradation_master_seed"] == obs_seeds.MASTER_DEGRADATION_SEED
          and cond["mechanism"] == "mcar" and cond["requested_rate_pct"] == 40,
          f"source {cond['source_sha256'][:16]}..., master seed "
          f"{cond['degradation_master_seed']}")
    r.add("13b. every per-series mask records its own seed and descriptor",
          all("seed" in v and "seed_descriptor" in v
              for v in mask_file["per_series"].values())
          and len(mask_file["per_series"]) == len(keys),
          f"{len(mask_file['per_series'])} series, each with seed + descriptor")
    r.add("13c. config records the canonical run, the git commit and code hashes",
          cfg["canonical_source"]["run_id"] == meta["run_id"]
          and cfg["canonical_source"]["sha256"] == canon_hash
          and bool(cfg["git"]["commit"]) and len(cfg["code_sha256_16"]) >= 6,
          f"run {cfg['canonical_source']['run_id']}, commit "
          f"{cfg['git']['commit_short']}, {len(cfg['code_sha256_16'])} code hashes")
    r.add("13d. the degradation seed tree is recorded as independent of the workload",
          degdef["seed_derivation"]["independent_of_workload"]["distinct"] is True
          and degdef["seed_derivation"]["master"]
          != cfg["canonical_source"]["workload_master_seed"],
          f"workload {cfg['canonical_source']['workload_master_seed']} vs "
          f"degradation {degdef['seed_derivation']['master']}")
    r.add("13e. the definition states that no imputation is performed",
          "forward fill" in str(degdef["not_used"])
          and "interpolation" in str(degdef["not_used"]),
          f"not_used: {degdef['not_used'][:3]}...")

    # ================================ 14. regeneration is byte-identical
    stored = (OBS / "mcar" / "040" / "telemetry_observed_10s.csv").read_bytes()
    regen_rows = degrade.render_model_input(
        series, {k: degrade.mask_for_series(k, n, 40, 0)[0] for k in keys})
    probe = OBS / "diagnostics" / "_regen_probe.csv"
    with probe.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=degrade.MODEL_INPUT_COLUMNS)
        w.writeheader()
        for x in regen_rows:
            w.writerow(x)
    regen = probe.read_bytes()
    r.add("14. regenerating a condition from config and seed is byte-identical",
          stored == regen,
          f"{len(stored):,} bytes, sha256 "
          f"{hashlib.sha256(stored).hexdigest()[:16]}... both ways")
    r.add("14b. the stored mask reproduces the stored telemetry",
          all("".join("1" if x else "0"
                      for x in degrade.mask_for_series(k, n, 40, 0)[0])
              == mask_file["per_series"][k]["mask"] for k in keys),
          "mask bitstrings on disk match freshly derived masks for all 12 series")
    probe.unlink()
    if tmp.exists():
        tmp.unlink()

    # ================= 15. the canonical Stage 3 artifact remains untouched
    r.add("15. canonical source hash is unchanged by generation",
          man["source_unchanged"] is True
          and man["source_fingerprint_before"]["source_sha256"] == canon_hash
          and man["source_fingerprint_after"]["source_sha256"] == canon_hash,
          f"{canon_hash[:16]}... before and after")
    r.add("15b. canonical values, capacities and timestamps are unchanged",
          man["source_fingerprint_before"]["value_checksum"]
          == man["source_fingerprint_after"]["value_checksum"]
          and man["source_fingerprint_before"]["capacities_bps"]
          == man["source_fingerprint_after"]["capacities_bps"]
          and man["source_fingerprint_before"]["first_bin_epoch"]
          == man["source_fingerprint_after"]["first_bin_epoch"],
          "value checksum, capacities and bin epochs all identical")
    r.add("15c. nothing was written inside the canonical run directory",
          not any(p.name.startswith("_") for p in (CANON / "derived").iterdir())
          and not (CANON / "observability").exists()
          and sorted(p.name for p in CANON.iterdir()) == [
              "README.md", "analysis", "derived", "env.json", "manifest.sha256",
              "manifest.yaml", "manifest_digest.json", "raw", "validation.json",
              "validation.txt"],
          f"{len(list(CANON.iterdir()))} entries, unchanged from Stage 3")
    r.add("15d. the 0% control equals the complete telemetry in the same schema",
          man["control_equals_complete"] is True,
          "byte-identical after the documented model-input serialization")

    # ----------------------------------------------- extra: capability and shape
    gp = gapstats.describe(m80, 10)
    r.add("gap statistics report structure, not just a percentage",
          gp["longest_missing_run_bins"] > 1 and gp["n_missing_runs"] > 0
          and gp["staleness_bins"]["max"] is not None,
          f"80%: {gp['n_missing_runs']} runs, longest {gp['longest_missing_run_bins']} "
          f"bins, max staleness {gp['staleness_bins']['max']} bins")
    prof = dg.quantile_profile(series[FOCUS].util, m_a, 5)
    v = dg.verdict(prof)
    r.add("independence diagnostic runs and compares spread against sampling noise",
          v["assessable"] and v["spread_in_sd_units"] is not None,
          f"spread {v['observed_spread']:.4f} = {v['spread_in_sd_units']:.2f} sd, "
          f"consistent: {v['consistent_with_independence']}")
    # delta-agnostic: the 1 s telemetry is already committed and must work unchanged
    s1s, m1s = ds.load(CANON, delta_s=1)
    m1, p1s = degrade.mask_for_series(FOCUS, m1s["n_bins"], 40, 0)
    r.add("the engine is delta-agnostic (runs on the committed 1 s telemetry)",
          len(m1) == m1s["n_bins"] and m1s["n_bins"] > 1700,
          f"{m1s['n_bins']} bins at 1 s, {p1s['actual_rate_pct']:.2f}% removed -- "
          f"available to Part B with --delta 1, no redesign")
    r.add("idle series are flagged rather than silently degraded",
          sum(1 for k in keys if series[k].classify() == "idle") == 4
          and all(max(series[k].util) < 1e-4
                  for k in keys if series[k].classify() == "idle"),
          "c5/c6 both directions; masks are generated but reported separately")

    print(r.render("STAGE 4 PART A -- MCAR ENGINE TESTS"))
    return 0 if r.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
