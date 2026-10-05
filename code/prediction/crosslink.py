"""One pre-declared cross-link feature variant.

THE QUESTION THIS ANSWERS, AND NOTHING MORE. Does adding a neighbouring link's
PAST utilization improve a purely local temporal forecast? That is the cheapest
honest probe of whether network-wide information carries signal the local history
does not already contain, and it is a prerequisite for ever justifying a spatial
model. It is not a graph model and it does not become one by adding more links.

WHAT IS INCLUDED. For each of the three headline loaded links, the other two
loaded links at lags 1 and 2 relative to the target bin:

    predicting c1  ->  c3(b-1), c3(b-2), c4(b-1), c4(b-2)
    predicting c3  ->  c1(b-1), c1(b-2), c4(b-1), c4(b-2)
    predicting c4  ->  c1(b-1), c1(b-2), c3(b-1), c3(b-2)

Four added columns on top of the 8-feature `short` base, so 12 features against 95
training rows. The base is `short` and not `full` on purpose: the comparison has to
isolate the effect of neighbour history, which means holding the row count and the
local features fixed. Comparing cross-link-on-full against local-on-short would
confound the neighbour contribution with a 47-row change in sample size.

WHY c2 IS NOT A NEIGHBOUR OF c1. c1 (R1->R2) and c2 (R2->R4) are consecutive hops of
one path under primary_r2: every packet counted on c1 is counted again on c2, and
their measured correlation is 1.0000. c2(b-1) is therefore not information from
another part of the network, it is c1(b-1) measured one hop later -- which the local
model already has as lag1. Including it would manufacture an apparent cross-link gain
out of a duplicate column. The same reasoning excludes the reverse directions, whose
utilization is three orders of magnitude smaller and consists of acknowledgements to
the forward traffic already in the feature set, and c5/c6, which are idle.

CAUSALITY. Only lags >= horizon are read, exactly as in features.build(), and
build_cross() returns the largest index touched across the target AND every
neighbour series so the caller can assert it rather than trust this note. Using a
neighbour's value at bin b -- the same instant as the target -- would be the
classic spatial leak, and is impossible here by construction.
"""

import features as ft

# Pre-declared, not searched. Lags 1 and 2 only: the question is whether a
# neighbour's recent state adds anything, and deeper neighbour history would both
# multiply columns and make a null result ambiguous between "no signal" and "too
# many parameters".
NEIGHBOUR_LAGS = (1, 2)

NEIGHBOURS = {
    "c1 R1->R2": ["c3 R1->R3", "c4 R3->R4"],
    "c3 R1->R3": ["c1 R1->R2", "c4 R3->R4"],
    "c4 R3->R4": ["c1 R1->R2", "c3 R1->R3"],
}


class CrossSpec:
    """A local FeatureSpec plus named neighbour lags."""

    def __init__(self, base_spec, target_key, neighbour_keys,
                 neighbour_lags=NEIGHBOUR_LAGS):
        self.base = base_spec
        self.target_key = target_key
        self.neighbour_keys = list(neighbour_keys)
        self.neighbour_lags = tuple(neighbour_lags)
        self.horizon = base_spec.horizon

    @property
    def name(self):
        return f"cross_{self.base.name}"

    @property
    def columns(self):
        cols = list(self.base.columns)
        for nk in self.neighbour_keys:
            tag = nk.split()[0]
            for lag in self.neighbour_lags:
                cols.append(f"nbr_{tag}_lag{lag}")
        return cols

    @property
    def max_lag(self):
        return max(self.base.max_lag, max(self.neighbour_lags))

    @property
    def first_valid_target(self):
        return max(self.base.first_valid_target, self.max_lag)

    def as_dict(self):
        d = dict(self.base.as_dict())
        d.update({
            "name": self.name,
            "base_spec": self.base.name,
            "target_series": self.target_key,
            "neighbour_series": self.neighbour_keys,
            "neighbour_lags_relative_to_target": list(self.neighbour_lags),
            "neighbour_columns": [c for c in self.columns if c.startswith("nbr_")],
            "columns": self.columns,
            "max_lag_bins": self.max_lag,
            "first_valid_target_bin": self.first_valid_target,
            "excluded_neighbours": {
                "c2 R2->R4": ("second hop of the same primary path as c1; r = 1.0000, "
                              "so it duplicates the target's own lag1 rather than "
                              "adding network information"),
                "reverse directions": ("acknowledgement traffic to the forward flows "
                                       "already present; utilization ~0.005"),
                "c5 / c6": "idle under primary_r2 (zero in 177 of 180 bins)",
            },
        })
        return d


def spec_for(target_key, base_spec, neighbours=None):
    nb = (neighbours if neighbours is not None
          else NEIGHBOURS.get(target_key))
    if not nb:
        raise KeyError(f"no pre-declared neighbours for {target_key}")
    return CrossSpec(base_spec, target_key, nb)


def build_cross(series, spec, bins=None):
    """Return (rows, targets, target_bins, max_index_used).

    `series` is the full {key: Series} mapping. max_index_used is the maximum over
    the target series AND every neighbour series, so a spatial leak would show up in
    exactly the same assertion that catches a temporal one.
    """
    target_util = series[spec.target_key].util
    n = len(target_util)
    H = spec.horizon
    lo = max(spec.first_valid_target, H)
    candidate = range(lo, n) if bins is None else [b for b in bins if lo <= b < n]

    base_rows, base_tgts, base_tb, base_max = ft.build(
        target_util, spec.base, bins=list(candidate))
    index_of = {b: i for i, b in enumerate(base_tb)}

    rows, targets, tbins, maxidx = [], [], [], []
    for b in base_tb:
        feats = list(base_rows[index_of[b]])
        used = base_max[index_of[b]]
        for nk in spec.neighbour_keys:
            nu = series[nk].util
            if len(nu) != n:
                raise ValueError(f"{nk} has {len(nu)} bins, target has {n}")
            for lag in spec.neighbour_lags:
                i = b - lag
                feats.append(nu[i])
                used = max(used, i)
        if used > b - H:
            raise AssertionError(
                f"causality violation: target {b} read index {used} > {b - H}")
        rows.append(feats)
        targets.append(target_util[b])
        tbins.append(b)
        maxidx.append(used)
    return rows, targets, tbins, maxidx
