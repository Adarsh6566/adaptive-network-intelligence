"""Feature standardisation, fitted on the training rows only.

Ridge penalises coefficients, so the penalty's effect depends on each column's units.
Utilization lags are all on the same 0-1 scale, but the rolling standard deviations
and the sin/cos cycle terms are not, and leaving them unscaled would make the
regularisation arbitrary across columns.

The constraint that matters: mean and standard deviation come from TRAINING rows
alone. Fitting them on the whole matrix is a textbook leak -- the scaler would carry
the validation and test periods' level and spread into every training row, and on a
180-point series that is not a rounding error. test_prediction.py checks this by
fitting on a prefix and confirming the parameters are unchanged when later rows are
replaced with nonsense.
"""

import statistics


class Standardiser:
    def __init__(self):
        self.mean = None
        self.sd = None
        self.n_fit = 0
        self.fitted_on = None

    def fit(self, rows, label=None):
        if not rows:
            raise ValueError("cannot fit a scaler on zero rows")
        k = len(rows[0])
        self.mean = [statistics.fmean(r[j] for r in rows) for j in range(k)]
        # A constant column (sd 0) is divided by 1.0 rather than 0: it carries no
        # information, and scaling it to NaN would poison the whole solve.
        self.sd = []
        for j in range(k):
            s = statistics.pstdev([r[j] for r in rows]) if len(rows) > 1 else 0.0
            self.sd.append(s if s > 1e-12 else 1.0)
        self.n_fit = len(rows)
        self.fitted_on = label
        return self

    def transform(self, rows):
        if self.mean is None:
            raise RuntimeError("transform() before fit()")
        return [[(v - m) / s for v, m, s in zip(r, self.mean, self.sd)] for r in rows]

    def as_dict(self):
        return {"n_fit_rows": self.n_fit, "fitted_on": self.fitted_on,
                "mean": self.mean, "sd": self.sd,
                "note": "fitted on training rows only; constant columns use sd=1.0"}
