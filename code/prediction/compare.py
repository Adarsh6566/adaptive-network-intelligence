"""Paired comparison of two forecasts on identical timestamps.

WHY NO p-VALUE FROM A SIGN OR t TEST. Both assume the paired differences are
independent draws. These are one-step-ahead errors on a series with lag-1
autocorrelation of 0.73-0.78, so consecutive errors are visibly dependent: a nominal
p-value computed as if they were independent would overstate the evidence, and on 36
test points it would overstate it badly. Reporting one would be manufacturing
significance, which the brief explicitly forbids.

WHAT IS REPORTED INSTEAD. Effect size and consistency -- the MAE difference, the mean
and median paired difference, and how many timestamps each model wins -- plus a
MOVING-BLOCK BOOTSTRAP interval on the MAE difference. Resampling contiguous blocks
rather than individual points preserves short-range dependence inside each block, so
the interval widens to reflect the autocorrelation instead of ignoring it. It is still
an approximation on a short series and is labelled as one.

The bootstrap is the only stochastic component in the whole pipeline; its seed and
settings are recorded and the result is reproducible from them.
"""

import random
import statistics

BLOCK_LEN = 6          # 60 s. acf1 ~ 0.75 decays to ~0.4 by lag 10, so a 6-bin block
                       # holds most of the short-range dependence while still leaving
                       # 6 blocks in a 36-point window.
N_RESAMPLES = 2000
SEED = 20261003        # the workload's master seed, reused so provenance is one number


def paired(y, yhat_ref, yhat_model, block_len=BLOCK_LEN, n_resamples=N_RESAMPLES,
           seed=SEED):
    """Compare `yhat_model` against the reference `yhat_ref` on the same targets.

    Sign convention throughout: a POSITIVE improvement means the model had the
    smaller error, i.e. it beat the reference.
    """
    if not (len(y) == len(yhat_ref) == len(yhat_model)):
        raise ValueError("paired comparison needs identical timestamp counts")
    n = len(y)
    e_ref = [abs(a - p) for a, p in zip(y, yhat_ref)]
    e_mod = [abs(a - p) for a, p in zip(y, yhat_model)]
    d = [r - m for r, m in zip(e_ref, e_mod)]        # > 0 -> model is better

    mae_ref = statistics.fmean(e_ref)
    mae_mod = statistics.fmean(e_mod)
    out = {
        "n": n,
        "mae_reference": mae_ref,
        "mae_model": mae_mod,
        "mae_difference": mae_ref - mae_mod,
        "skill": (mae_ref - mae_mod) / mae_ref if mae_ref else None,
        "mean_paired_improvement": statistics.fmean(d),
        "median_paired_improvement": statistics.median(d),
        "model_wins": sum(1 for x in d if x > 0),
        "reference_wins": sum(1 for x in d if x < 0),
        "ties": sum(1 for x in d if x == 0),
        "win_fraction": sum(1 for x in d if x > 0) / n,
        "sign_convention": "positive improvement means the model beat the reference",
    }

    ci = moving_block_ci(d, block_len, n_resamples, seed)
    out["bootstrap"] = ci
    # A plain statement of what the interval implies, so the reader does not have to
    # infer it: an interval straddling zero means the sign of the difference is not
    # resolved by this amount of data.
    lo, hi = ci["ci95"]
    out["improvement_sign_resolved"] = (lo > 0.0) or (hi < 0.0)
    return out


def moving_block_ci(d, block_len=BLOCK_LEN, n_resamples=N_RESAMPLES, seed=SEED,
                    alpha=0.05):
    """Percentile bootstrap CI for the mean of `d`, resampling contiguous blocks.

    Blocks are drawn with replacement from all overlapping windows of length
    block_len (the moving-block scheme), concatenated to the original length and
    averaged. With n = 36 and block_len = 6 each resample is 6 blocks.
    """
    n = len(d)
    if n < block_len * 2:
        return {"ci95": [None, None], "note": "series too short for block bootstrap",
                "block_len": block_len, "n_resamples": 0, "seed": seed}
    rng = random.Random(seed)
    starts = range(0, n - block_len + 1)
    n_blocks = -(-n // block_len)                       # ceil
    means = []
    for _ in range(n_resamples):
        sample = []
        for _ in range(n_blocks):
            s = rng.choice(starts)
            sample.extend(d[s:s + block_len])
        means.append(statistics.fmean(sample[:n]))
    means.sort()
    lo = means[int(alpha / 2 * n_resamples)]
    hi = means[min(n_resamples - 1, int((1 - alpha / 2) * n_resamples))]
    return {
        "ci95": [lo, hi],
        "point": statistics.fmean(d),
        "block_len": block_len,
        "n_blocks_per_resample": n_blocks,
        "n_resamples": n_resamples,
        "seed": seed,
        "method": "moving-block percentile bootstrap on paired error differences",
        "caveat": ("approximate on a 36-point window; preserves short-range "
                   "dependence within blocks but not across block joins"),
    }


def summarise_beats(comparison, min_effect=0.0):
    """One-line verdict. Deliberately conservative.

    A model is only called a win when it reduces MAE AND the bootstrap interval
    excludes zero AND it wins on more than half the timestamps. Any weaker rule on
    36 autocorrelated points would promote noise.
    """
    beats_mae = comparison["mae_difference"] > min_effect
    consistent = comparison["win_fraction"] > 0.5
    resolved = comparison["improvement_sign_resolved"]
    if beats_mae and consistent and resolved:
        return "beats persistence"
    if beats_mae and consistent:
        return "lower MAE, sign unresolved"
    if beats_mae:
        return "lower MAE but inconsistent across timestamps"
    return "does not beat persistence"
