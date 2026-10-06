"""Temporal structure of a missingness mask.

WHY THE PERCENTAGE IS NOT ENOUGH. 40 % missing as isolated single bins and 40 % missing
as two long outages are the same number and completely different problems: the first
leaves every gap bracketed by neighbours, the second destroys whole stretches of
history. Any later claim about how prediction degrades has to be qualified by which of
those it was, so the shape of the mask is measured here and recorded per condition.

For MCAR, clustering arises only by chance, and the expected run-length distribution is
known: gap lengths are geometric with parameter (1 - p), so E[run] = 1 / (1 - p). That
expectation is reported alongside the measurement, because the point of the diagnostic
is to show the realised clustering is consistent with chance rather than to discover
clustering that was never put there.
"""

import statistics


def runs_of(mask, value=True):
    """Lengths of maximal consecutive stretches equal to `value`."""
    out, cur = [], 0
    for m in mask:
        if bool(m) == value:
            cur += 1
        elif cur:
            out.append(cur)
            cur = 0
    if cur:
        out.append(cur)
    return out


def describe(mask, delta_s=10):
    """Full temporal description of one mask."""
    n = len(mask)
    n_missing = sum(1 for m in mask if m)
    gaps = runs_of(mask, True)
    observed_runs = runs_of(mask, False)
    p = n_missing / n if n else 0.0

    hist = {}
    for g in gaps:
        hist[g] = hist.get(g, 0) + 1

    out = {
        "n_bins": n,
        "n_missing": n_missing,
        "missing_fraction": round(p, 6),
        "n_missing_runs": len(gaps),
        "longest_missing_run_bins": max(gaps) if gaps else 0,
        "longest_missing_run_s": (max(gaps) * delta_s) if gaps else 0,
        "mean_missing_run_bins": round(statistics.fmean(gaps), 4) if gaps else 0.0,
        "median_missing_run_bins": statistics.median(gaps) if gaps else 0,
        "max_gap_duration_s": (max(gaps) * delta_s) if gaps else 0,
        "gap_length_histogram_bins": {str(k): hist[k] for k in sorted(hist)},
        "longest_observed_run_bins": max(observed_runs) if observed_runs else 0,
        "n_observed_runs": len(observed_runs),
    }

    # Expected shape under independent Bernoulli removal, for comparison only.
    if 0.0 < p < 1.0:
        out["expected_mean_missing_run_bins_mcar"] = round(1.0 / (1.0 - p), 4)
        out["expected_n_missing_runs_mcar"] = round(n * p * (1.0 - p), 2)
        out["note"] = ("under MCAR gap lengths are geometric with mean 1/(1-p); "
                       "measured values near the expectation indicate the clustering "
                       "is chance, which is the intended behaviour at this stage")
    else:
        out["expected_mean_missing_run_bins_mcar"] = None
        out["expected_n_missing_runs_mcar"] = None

    # The quantity Part B will actually feel: how stale the most recent observation is
    # at each bin. Reported as a distribution because a mean hides the tail.
    ages = []
    age = None
    for m in mask:
        if not m:
            age = 0
        elif age is not None:
            age += 1
        if age is not None:
            ages.append(age)
    out["staleness_bins"] = {
        "n": len(ages),
        "mean": round(statistics.fmean(ages), 4) if ages else None,
        "max": max(ages) if ages else None,
        "p95": (sorted(ages)[min(len(ages) - 1, int(round(0.95 * (len(ages) - 1))))]
                if ages else None),
        "definition": "bins since the most recent observed value; 0 when observed",
    }
    return out


def aggregate(descriptions):
    """Summarise the same statistic across replicates of one condition."""
    if not descriptions:
        return {}

    def col(name):
        return [d[name] for d in descriptions if d.get(name) is not None]

    out = {"n_replicates": len(descriptions)}
    for name in ("missing_fraction", "longest_missing_run_bins",
                 "mean_missing_run_bins", "n_missing_runs"):
        vals = col(name)
        if not vals:
            continue
        out[name] = {
            "mean": round(statistics.fmean(vals), 6),
            "min": min(vals), "max": max(vals),
            "sd": round(statistics.pstdev(vals), 6) if len(vals) > 1 else 0.0,
        }
    return out
