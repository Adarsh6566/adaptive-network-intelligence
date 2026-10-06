"""Is the missingness actually independent of the value it hides?

THE DIAGNOSTIC, AND WHAT IT IS NOT. Under MCAR, P(missing | utilization) must not vary
with utilization. This module measures that by splitting the canonical series into
utilization quantiles and reporting the removal rate within each. It is a DIAGNOSTIC,
not a proof: a flat profile is consistent with independence, it does not establish it.

Independence here is guaranteed by construction, not by this test -- mcar_mask() is not
given the values, so it cannot condition on them. The diagnostic exists to catch the
other failure: a bug in how masks are joined to series that silently misaligns them, or
a future mechanism that does condition on value and is mislabelled MCAR. In other words
it tests the plumbing, which is the part that can break quietly.

THE BAND. Within a quantile bin of m observations, the number removed under
independent Bernoulli(p) draws has standard deviation sqrt(m * p * (1-p)), so the rate
has sd sqrt(p(1-p)/m). With 180 bins split five ways, m = 36 and at p = 0.4 that sd is
0.082 -- eight percentage points. Quantile rates scattering by that much are expected,
and reading a 10-point spread across five bins as evidence of dependence would be
misreading sampling noise. The expected sd is therefore reported next to the spread,
and the verdict compares them rather than eyeballing the numbers.
"""

import math
import statistics


def quantile_profile(values, mask, n_quantiles=5):
    """Removal rate within each utilization quantile of one series."""
    n = len(values)
    if n != len(mask):
        raise ValueError("values and mask differ in length")
    order = sorted(range(n), key=lambda i: values[i])
    p_overall = sum(1 for m in mask if m) / n if n else 0.0

    edges = [round(i * n / n_quantiles) for i in range(n_quantiles + 1)]
    out = []
    for q in range(n_quantiles):
        idx = order[edges[q]:edges[q + 1]]
        m = len(idx)
        if m == 0:
            continue
        removed = sum(1 for i in idx if mask[i])
        rate = removed / m
        expected_sd = math.sqrt(p_overall * (1 - p_overall) / m) if m else 0.0
        out.append({
            "quantile": q + 1,
            "n": m,
            "util_min": round(min(values[i] for i in idx), 6),
            "util_max": round(max(values[i] for i in idx), 6),
            "n_missing": removed,
            "missing_rate": round(rate, 6),
            "deviation_from_overall": round(rate - p_overall, 6),
            "expected_sd_of_rate": round(expected_sd, 6),
            "z": (round((rate - p_overall) / expected_sd, 3)
                  if expected_sd > 0 else None),
        })
    return {"overall_missing_rate": round(p_overall, 6),
            "n_quantiles": n_quantiles,
            "profile": out}


def verdict(profile):
    """Compare the observed spread across quantiles with the expected sampling sd."""
    rows = profile["profile"]
    rates = [r["missing_rate"] for r in rows]
    if len(rates) < 2:
        return {"assessable": False,
                "reason": "fewer than two quantile bins with observations"}
    spread = max(rates) - min(rates)
    exp_sd = statistics.fmean([r["expected_sd_of_rate"] for r in rows])
    zs = [abs(r["z"]) for r in rows if r["z"] is not None]
    max_abs_z = max(zs) if zs else None
    # The range of k iid values is roughly 2.3 sd for k = 5, so a spread of about
    # 4 sd is unremarkable; flag only when it is clearly beyond sampling noise.
    return {
        "assessable": True,
        "observed_spread": round(spread, 6),
        "mean_expected_sd": round(exp_sd, 6),
        "spread_in_sd_units": round(spread / exp_sd, 3) if exp_sd > 0 else None,
        "max_abs_z": max_abs_z,
        "consistent_with_independence": (max_abs_z is None or max_abs_z < 3.0),
        "interpretation": (
            "a flat profile is CONSISTENT with value-independent removal; it is not a "
            "proof. Independence is guaranteed upstream because mcar_mask() never "
            "receives the values. This check would catch a misaligned join or a "
            "mechanism mislabelled as MCAR."),
    }


def pooled_profile(series_map, masks_by_series, n_quantiles=5):
    """Quantile profile pooled across series, for an overall view per condition.

    Pooling helps only because each series alone has 180 bins. Series are pooled by
    their own quantile rank, not by absolute utilization, since c4 and the reverse
    directions live two orders of magnitude apart and an absolute pooling would put
    every reverse-direction bin in the lowest quantile.
    """
    rows = []
    for key in sorted(series_map):
        mask = masks_by_series.get(key)
        if mask is None:
            continue
        vals = series_map[key].util
        if max(vals) - min(vals) <= 0:
            continue                    # a constant series has no quantiles to speak of
        prof = quantile_profile(vals, mask, n_quantiles)
        for r in prof["profile"]:
            rows.append((r["quantile"], r["n"], r["n_missing"]))
    agg = {}
    for q, n, miss in rows:
        a = agg.setdefault(q, {"n": 0, "n_missing": 0})
        a["n"] += n
        a["n_missing"] += miss
    total_n = sum(a["n"] for a in agg.values())
    total_m = sum(a["n_missing"] for a in agg.values())
    p = total_m / total_n if total_n else 0.0
    out = []
    for q in sorted(agg):
        a = agg[q]
        rate = a["n_missing"] / a["n"]
        sd = math.sqrt(p * (1 - p) / a["n"]) if a["n"] else 0.0
        out.append({"quantile": q, "n": a["n"], "n_missing": a["n_missing"],
                    "missing_rate": round(rate, 6),
                    "expected_sd_of_rate": round(sd, 6),
                    "z": round((rate - p) / sd, 3) if sd > 0 else None})
    prof = {"overall_missing_rate": round(p, 6), "n_quantiles": n_quantiles,
            "profile": out, "pooled_over_series": "non-constant series only",
            "pooling_rule": "by within-series quantile rank, not absolute utilization"}
    prof["verdict"] = verdict(prof)
    return prof
