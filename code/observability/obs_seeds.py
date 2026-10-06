"""Deterministic seed derivation for observability degradation.

INDEPENDENT FROM THE WORKLOAD SEED, DELIBERATELY. The Stage 3 traffic seed is
20261003 and every traffic layer derives from it via seeds.sub_seed(). If the
degradation masks were drawn from that same tree, the mask for a link would be a
deterministic function of the very process that produced the link's values, and a
"random" missingness pattern could in principle align with the traffic it hides. The
two generators must have no shared state, so this module has its own master constant
and its own domain prefix, and reuses nothing from code/run0/seeds.py.

DERIVATION. BLAKE2b over a colon-joined descriptor, not Python's hash(): hash() is
randomised per process for str inputs, and the generator runs as a separate process
from anything that later verifies it.

    obs_sub_seed(mechanism, rate_pct, series_key, replicate)
        -> BLAKE2b("obsv1:<master>:<mechanism>:<rate>:<series>:<replicate>")

Every component is in the descriptor, so changing the rate, the link, or the
replicate index produces an unrelated stream, and no two conditions can accidentally
share a mask. Keyed by NAME rather than by position, so adding a mechanism or a rate
later cannot disturb the masks already generated.
"""

import hashlib
import random

MASK63 = (1 << 63) - 1

# The master degradation seed. Chosen to be plainly distinct from the workload's
# 20261003 so that a reader comparing two manifests cannot mistake one for the other.
# It is recorded in every artifact; changing it invalidates every mask, which is why
# it lives here as a named constant rather than a default argument.
MASTER_DEGRADATION_SEED = 48260106

DOMAIN = "obsv1"

# Mechanisms this module knows about. Declared so a typo fails at derivation time
# instead of silently producing a valid-but-unrelated seed.
MECHANISMS = ("mcar",)


def obs_sub_seed(mechanism, rate_pct, series_key, replicate,
                 master=MASTER_DEGRADATION_SEED):
    """Stable 63-bit seed for one (mechanism, rate, series, replicate) cell."""
    if mechanism not in MECHANISMS:
        raise ValueError(f"unknown mechanism {mechanism!r}; known: {MECHANISMS}")
    descriptor = (f"{DOMAIN}:{int(master)}:{mechanism}:{int(rate_pct)}:"
                  f"{series_key}:{int(replicate)}")
    digest = hashlib.blake2b(descriptor.encode("utf-8"), digest_size=8).digest()
    return int.from_bytes(digest, "big") & MASK63, descriptor


def rng_for(mechanism, rate_pct, series_key, replicate,
            master=MASTER_DEGRADATION_SEED):
    seed, descriptor = obs_sub_seed(mechanism, rate_pct, series_key, replicate, master)
    return random.Random(seed), seed, descriptor


def independence_from_workload(workload_master):
    """Record that the two seed trees share nothing.

    Returned rather than asserted: the check belongs in the manifest where a reader
    can see it, not buried in an assert that only fires if someone edits the constant.
    """
    return {
        "workload_master_seed": workload_master,
        "degradation_master_seed": MASTER_DEGRADATION_SEED,
        "distinct": workload_master != MASTER_DEGRADATION_SEED,
        "domain_prefix": DOMAIN,
        "note": ("the degradation tree is keyed by its own master and its own domain "
                 "prefix, so even an identical master integer could not produce the "
                 "same sub-seeds as code/run0/seeds.py"),
    }
