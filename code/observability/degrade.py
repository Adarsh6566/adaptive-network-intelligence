"""The observability degradation engine. MCAR first.

WHAT THIS DOES AND DOES NOT DO. It marks telemetry observations unavailable. It does
not repair, fill, interpolate, smooth or estimate anything, and it never writes to the
canonical run directory. A missing observation leaves the timestamp known and the
value absent; it is not zero, and the interval is not "no traffic".

THE CENTRAL GUARANTEE, ENFORCED BY SIGNATURE. mcar_mask() receives the NUMBER of bins
and the rate. It is not given the utilization values, so it cannot condition on them
even by accident:

    mcar_mask(n_bins, rate, rng)  ->  [bool] * n_bins

That is a stronger statement than a docstring promising not to look. The test suite
re-checks it by generating masks for the real series and for a constant series and
requiring the masks to be identical.

BERNOULLI PER BIN, NOT A FIXED-SIZE SAMPLE. Each bin is drawn independently, so the
realized rate differs from the requested rate and both are reported. The alternative --
removing exactly round(rate * n) bins chosen without replacement -- would be tidier to
report and WRONG: a fixed count induces negative dependence between bins, because
learning that one bin survived raises the chance another was taken. Under true MCAR the
draws are independent, and on 180 bins that independence costs a realized rate that
wanders by a couple of percentage points. The brief asks for both numbers; this is why
they differ.
"""

import hashlib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "prediction"))

import dataset as ds                                               # noqa: E402
import obs_seeds                                                   # noqa: E402

MISSING = ""          # how absence is rendered in CSV: an empty field, never 0


# --------------------------------------------------------------------- mask generation

def mcar_mask(n_bins, rate, rng):
    """Return a list of booleans, True where the observation is REMOVED.

    Deliberately value-blind: the only inputs are a count, a probability and a
    random stream. rate is a fraction in [0, 1].
    """
    if not (0.0 <= rate <= 1.0):
        raise ValueError(f"rate must be in [0, 1]; got {rate}")
    if rate == 0.0:
        # Short-circuit so the control condition consumes no randomness at all and
        # is therefore identical for every replicate, which is what a control means.
        return [False] * n_bins
    return [rng.random() < rate for _ in range(n_bins)]


def mask_for_series(series_key, n_bins, rate_pct, replicate, mechanism="mcar",
                    master=obs_seeds.MASTER_DEGRADATION_SEED):
    """Mask plus the provenance needed to regenerate exactly this mask."""
    rng, seed, descriptor = obs_seeds.rng_for(mechanism, rate_pct, series_key,
                                             replicate, master)
    mask = mcar_mask(n_bins, rate_pct / 100.0, rng)
    return mask, {"series": series_key, "mechanism": mechanism,
                  "requested_rate_pct": rate_pct, "replicate": replicate,
                  "seed": seed, "seed_descriptor": descriptor,
                  "n_bins": n_bins,
                  "n_missing": sum(mask),
                  "actual_rate_pct": round(100.0 * sum(mask) / n_bins, 6)}


# ------------------------------------------------------------------ mask application

def bins_since_last_observed(mask):
    """For each bin, how many bins back the most recent OBSERVED value is.

    0 when the bin itself is observed. k when the last observation was k bins ago.
    None when nothing has been observed yet.

    This is a function of the mask alone and contains no information about the hidden
    values, so exposing it to a model is not leakage. It exists because Part B has to
    confront something the brief's two rules collide over: "use persistence as the
    baseline" and "do not forward-fill". A persistence forecast under missingness IS
    the last available observation, i.e. forward-fill, and the only honest way to
    report it is to state how stale that observation was. This column is that
    staleness, computed causally.
    """
    out, age = [], None
    for removed in mask:
        if not removed:
            age = 0
        elif age is not None:
            age += 1
        out.append(age)
    return out


def apply_mask(series, mask):
    """Return per-bin records for one series. The engine's model-facing output.

    `utilization_observed` is the canonical value where observed and MISSING where
    not. The canonical value of a removed bin appears nowhere in the returned record:
    ground truth stays in the canonical artifact, referenced by hash.
    """
    if len(mask) != series.n:
        raise ValueError(f"mask length {len(mask)} != series length {series.n}")
    ages = bins_since_last_observed(mask)
    rows = []
    for b in range(series.n):
        removed = mask[b]
        rows.append({
            "link_id": series.link_id,
            "direction": series.direction,
            "bin_index": b,
            "bin_start_epoch": series.bin_start_epoch[b],
            "capacity_bps": series.capacity_bps,
            "utilization_observed": MISSING if removed else series.util[b],
            "is_missing": int(removed),
            "bins_since_last_observed": (MISSING if ages[b] is None else ages[b]),
        })
    return rows


MODEL_INPUT_COLUMNS = ["link_id", "direction", "bin_index", "bin_start_epoch",
                       "capacity_bps", "utilization_observed", "is_missing",
                       "bins_since_last_observed"]


# ------------------------------------------------------------------ source integrity

def source_fingerprint(run_dir, delta_s=10):
    """Hash and shape of the canonical telemetry, taken before and after generation.

    The engine opens this file read-only. Comparing the fingerprint across the whole
    run is how that is demonstrated rather than asserted.
    """
    run_dir = Path(run_dir)
    p = run_dir / "derived" / f"link_telemetry_{delta_s}s.csv"
    raw = p.read_bytes()
    series, meta = ds.load(run_dir, delta_s=delta_s)
    return {
        "source_file": str(p.relative_to(run_dir.parents[2]))
        if len(run_dir.parents) >= 3 else str(p),
        "source_sha256": hashlib.sha256(raw).hexdigest(),
        "source_bytes": len(raw),
        "n_series": len(series),
        "n_bins_per_series": meta["n_bins"],
        "series_keys": sorted(series),
        "capacities_bps": {k: series[k].capacity_bps for k in sorted(series)},
        "first_bin_epoch": {k: series[k].bin_start_epoch[0] for k in sorted(series)},
        "last_bin_epoch": {k: series[k].bin_start_epoch[-1] for k in sorted(series)},
        "value_checksum": hashlib.sha256(
            "|".join(f"{k}:" + ",".join(repr(v) for v in series[k].util)
                     for k in sorted(series)).encode("utf-8")).hexdigest(),
    }


def render_model_input(series_map, masks=None):
    """Rows for every series, in a fixed order, for one condition.

    With masks=None this renders the COMPLETE telemetry in the model-input schema,
    which is what the 0 % control must equal byte-for-byte. The brief asks for that
    equality explicitly, so the control is produced by this same function with an
    all-False mask rather than by a separate code path that could drift from it.
    """
    rows = []
    for key in sorted(series_map):
        s = series_map[key]
        m = (masks or {}).get(key) or [False] * s.n
        rows.extend(apply_mask(s, m))
    return rows
