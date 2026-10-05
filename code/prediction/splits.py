"""Chronological splits, expressed in bin indices and recorded verbatim.

NO SHUFFLING. Rows are time-ordered observations of one physical process; a random
split would put a bin's own neighbours on both sides of the boundary and let a model
interpolate rather than forecast. Every split here is a contiguous index range.

THE REGIME PROBLEM, STATED IN NUMBERS. The canonical artifact holds 180 complete
10 s bins and a x1.6 workload-intensity event inside bin 90 -- the exact midpoint.
The configured diurnal period is 600 s = 60 bins, so any seasonal feature costs a
full 60-bin warm-in before the first usable row.

That combination makes "stable-regime forecasting with seasonal features" arithmetically
impossible on the pre-event half:

    pre-event bins            0 .. 89     ->  90 bins
    60% of them for training  0 .. 53     ->  54 bins
    usable after a 60-bin lag              ->   0 rows

and the post-event half is barely better (89 bins, 29 usable rows, not enough to
split three ways). So the primary experiment is FULL-WORKLOAD forecasting over all
180 bins, declared rather than drifted into, with the event's position recorded and
masks that keep the two regimes separable in every report.

What makes that defensible rather than merely necessary: with a 60/20/20 split the
event lands in TRAINING (bin 90) and the test range (144..179) lies wholly after it,
so the headline test metrics are measured inside a single regime -- the post-event
steady state. The event is studied separately by rolling-origin folds whose evaluation
window brackets it (see rolling_origin()).
"""


class Split:
    """Half-open bin ranges. train = [train_start, train_end), and so on."""

    def __init__(self, n_bins, train_end, val_end, train_start=0, label="primary"):
        if not (train_start < train_end < val_end <= n_bins):
            raise ValueError(
                f"boundaries must satisfy train_start < train_end < val_end <= n_bins; "
                f"got {train_start} < {train_end} < {val_end} <= {n_bins}")
        self.n_bins = n_bins
        self.train_start = train_start
        self.train_end = train_end
        self.val_end = val_end
        self.label = label

    # Half-open ranges, so the end of one is the start of the next and no bin is
    # shared. The asserts in test_prediction.py check exactly this.
    @property
    def train(self):
        return range(self.train_start, self.train_end)

    @property
    def val(self):
        return range(self.train_end, self.val_end)

    @property
    def test(self):
        return range(self.val_end, self.n_bins)

    def part_of(self, b):
        if b < self.train_start:
            return "warm_in"
        if b < self.train_end:
            return "train"
        if b < self.val_end:
            return "val"
        return "test"

    def as_dict(self):
        return {
            "label": self.label,
            "n_bins": self.n_bins,
            "train": [self.train_start, self.train_end],
            "val": [self.train_end, self.val_end],
            "test": [self.val_end, self.n_bins],
            "train_bins": len(self.train),
            "val_bins": len(self.val),
            "test_bins": len(self.test),
            "fractions": [round(len(self.train) / self.n_bins, 4),
                          round(len(self.val) / self.n_bins, 4),
                          round(len(self.test) / self.n_bins, 4)],
            "convention": "half-open [start, end) on bin_index; no bin is shared",
        }


def chronological(n_bins, train_frac=0.6, val_frac=0.2, label="primary"):
    train_end = int(round(train_frac * n_bins))
    val_end = int(round((train_frac + val_frac) * n_bins))
    return Split(n_bins, train_end, val_end, label=label)


def regime_masks(n_bins, event_bin, guard_bins=3):
    """Classify every bin as 'stable' or 'event_affected'.

    The event instant sits inside one bin, which is therefore part pre-event and part
    post-event and belongs to neither regime. `guard_bins` either side are also marked
    affected: the open-loop layers step instantly but TCP and the queues take some bins
    to settle, and a guard that is too tight would quietly label a transient as stable.
    The guard width is recorded so a later reader can widen it and recompute.

    Both regimes are STEADY STATES of the same configuration -- pre-event and
    post-event -- not a stable period followed by a disturbed one. Calling the second
    one "stable" too is deliberate; what the mask isolates is the transition.
    """
    if event_bin is None:
        return {"stable": list(range(n_bins)), "event_affected": [],
                "event_bin": None, "guard_bins": guard_bins}
    lo, hi = event_bin - guard_bins, event_bin + guard_bins
    affected = [b for b in range(n_bins) if lo <= b <= hi]
    stable = [b for b in range(n_bins) if b not in set(affected)]
    return {
        "stable": stable,
        "event_affected": affected,
        "event_bin": event_bin,
        "guard_bins": guard_bins,
        "pre_event": list(range(0, lo)),
        "post_event": list(range(hi + 1, n_bins)),
        "note": ("the bin containing the event instant is itself part pre- and part "
                 "post-event, so it is excluded from both regimes"),
    }


def rolling_origin(n_bins, first_train_end, eval_bins, step, min_eval=None):
    """Expanding-window folds: train [0, k), evaluate [k, k + eval_bins).

    Section 17 asks for more than a single split before calling one model better than
    another. Expanding rather than sliding, because the question is "forecast the next
    few minutes given everything so far", which is how such a model would be used.

    Returns a list of Split objects whose `val` range is the evaluation window; `test`
    is left empty-by-construction for folds and must not be read.
    """
    out = []
    k = first_train_end
    while k + (min_eval or eval_bins) <= n_bins:
        end = min(k + eval_bins, n_bins)
        out.append(Split(n_bins, k, end, label=f"fold_train0_{k}_eval{k}_{end}"))
        k += step
    return out


def describe_split_against_event(split, masks):
    """Where the event sits relative to the boundaries -- reported, never inferred.

    Section 5 warns against letting post-event information into training when the
    purpose is stable-regime study. This function exists so that warning is answered
    with a number in the manifest instead of a claim in prose.
    """
    eb = masks.get("event_bin")
    if eb is None:
        return {"event_bin": None}
    affected = set(masks["event_affected"])
    out = {
        "event_bin": eb,
        "event_falls_in": split.part_of(eb),
        "train_contains_post_event_bins": sum(1 for b in split.train if b > eb),
        "val_contains_post_event_bins": sum(1 for b in split.val if b > eb),
        "test_contains_post_event_bins": sum(1 for b in split.test if b > eb),
        "train_contains_pre_event_bins": sum(1 for b in split.train if b < eb),
        "val_contains_pre_event_bins": sum(1 for b in split.val if b < eb),
        "test_contains_pre_event_bins": sum(1 for b in split.test if b < eb),
        "event_affected_in_train": sorted(b for b in split.train if b in affected),
        "event_affected_in_val": sorted(b for b in split.val if b in affected),
        "event_affected_in_test": sorted(b for b in split.test if b in affected),
    }
    out["test_is_single_regime"] = (out["test_contains_pre_event_bins"] == 0
                                   and not out["event_affected_in_test"])
    return out
