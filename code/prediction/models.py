"""Trained models: OLS autoregression and ridge regression.

Both are deterministic. There is no RNG anywhere in fitting or prediction, so
repeated runs are bit-identical and multiple seeds would be a waste of compute
rather than a measure of variance (Part B section on statistical discipline).

THE TRAINING CONTRACT. fit() receives only rows whose target bin lies in the training
range. It never sees validation or test rows, and it never sees the series directly --
only the feature matrix built by features.build(), which has already been proved
causal by test_prediction.py. Hyperparameters (p for AR, lambda for ridge) are chosen
by scoring on the VALIDATION range and are then frozen before test is touched once.
"""

import statistics

import linalg
import scaling


class ARModel:
    """u(b) = c + sum_{i=1..p} phi_i * u(b-i), fitted by ordinary least squares.

    Chosen as the classical model over ARIMA/SARIMA for two reasons, one principled
    and one practical. Principled: the series is already stationary in level over the
    measurement window (no trend; the diurnal component is a bounded oscillation, not
    a unit root), so differencing has nothing to remove and an integrated model would
    add a parameter that the data does not ask for. Practical: ARIMA's moving-average
    terms need iterative maximum likelihood, and with no scipy there is no optimiser
    worth trusting here -- whereas AR by OLS is a closed-form solve whose every step
    is inspectable.

    The intercept is fitted by centring, not by a column of ones, so it is exact and
    unpenalised.
    """

    def __init__(self, p):
        self.p = int(p)
        self.phi = None
        self.intercept = None
        self.solve_info = None
        self.n_train = 0
        self.dropped_train_bins = 0

    def lag_matrix(self, util, target_bins):
        """Rows of [u(b-1), ..., u(b-p)] for each target bin b.

        Order matters and is asserted in the tests: phi[0] multiplies u(b-1).
        """
        X = []
        for b in target_bins:
            if b - self.p < 0:
                raise ValueError(f"target {b} has fewer than p={self.p} prior bins")
            X.append([util[b - i] for i in range(1, self.p + 1)])
        return X

    def fit(self, util, train_bins):
        # The first p targets of the record have no p-step history, so they are not
        # usable rows. Dropping them is not optional and it is not free: a larger p
        # trains on fewer rows, which is part of what the validation selection is
        # trading off and is therefore recorded rather than hidden.
        usable = [b for b in train_bins if b - self.p >= 0]
        self.dropped_train_bins = len(train_bins) - len(usable)
        if len(usable) <= self.p:
            raise ValueError(
                f"AR({self.p}) needs more than {self.p} usable training rows; "
                f"got {len(usable)} from {len(train_bins)} training bins")
        train_bins = usable
        X = self.lag_matrix(util, train_bins)
        y = [util[b] for b in train_bins]
        ybar = statistics.fmean(y)
        xbar = [statistics.fmean(r[j] for r in X) for j in range(self.p)]
        Xc = [[v - m for v, m in zip(r, xbar)] for r in X]
        yc = [v - ybar for v in y]
        self.phi, self.solve_info = linalg.ridge_solve(Xc, yc, 0.0)
        self.intercept = ybar - sum(p * m for p, m in zip(self.phi, xbar))
        self.n_train = len(train_bins)
        return self

    def predict(self, util, target_bins):
        X = self.lag_matrix(util, target_bins)
        return [self.intercept + sum(p * v for p, v in zip(self.phi, r)) for r in X]

    def as_dict(self):
        return {"model": "AR_OLS", "p": self.p, "intercept": self.intercept,
                "phi": self.phi, "phi_order": "phi[i] multiplies u(b-1-i)",
                "n_train_rows": self.n_train,
                "train_rows_dropped_for_warm_in": self.dropped_train_bins,
                "solver": self.solve_info,
                "deterministic": True}


class RidgeModel:
    """Ridge regression on a named feature specification.

    Features are standardised with parameters fitted on the training rows only, and
    y is centred on the training mean. Both are necessary for the penalty to mean the
    same thing across columns whose units differ (utilization lags are 0-1, rolling
    standard deviations are an order of magnitude smaller, sin/cos are -1..1).
    """

    def __init__(self, lam, spec_name=None, columns=None):
        self.lam = float(lam)
        self.spec_name = spec_name
        self.columns = list(columns) if columns else None
        self.beta = None
        self.y_mean = None
        self.scaler = None
        self.solve_info = None
        self.n_train = 0

    def fit(self, rows, targets, label="train"):
        if not rows:
            raise ValueError("no training rows")
        self.scaler = scaling.Standardiser().fit(rows, label=label)
        Xs = self.scaler.transform(rows)
        self.y_mean = statistics.fmean(targets)
        yc = [t - self.y_mean for t in targets]
        self.beta, self.solve_info = linalg.ridge_solve(Xs, yc, self.lam)
        self.n_train = len(rows)
        return self

    def predict(self, rows):
        Xs = self.scaler.transform(rows)
        return [self.y_mean + sum(b * v for b, v in zip(self.beta, r)) for r in Xs]

    def coefficients(self):
        """Standardised coefficients, largest magnitude first.

        Reported for interpretation only. They are coefficients on STANDARDISED
        columns, so they compare each feature's contribution per standard deviation
        of that feature -- they are not elasticities and must not be read as causal.
        """
        if self.beta is None:
            return []
        names = self.columns or [f"x{i}" for i in range(len(self.beta))]
        return sorted(zip(names, self.beta), key=lambda t: -abs(t[1]))

    def as_dict(self):
        return {"model": "Ridge", "lambda": self.lam, "spec": self.spec_name,
                "n_train_rows": self.n_train, "n_features": len(self.beta or []),
                "sample_to_feature_ratio": (round(self.n_train / len(self.beta), 2)
                                            if self.beta else None),
                "y_mean_train": self.y_mean,
                "coefficients_standardised": dict(self.coefficients()),
                "scaler": self.scaler.as_dict() if self.scaler else None,
                "solver": self.solve_info,
                "deterministic": True}


# ------------------------------------------------------------------ selection
#
# Both selectors score candidates on the VALIDATION range only and return the choice
# plus the full score table, so the manifest records what was rejected as well as
# what was kept. Neither function is given access to the test range.

AR_ORDERS = (3, 6, 12)
RIDGE_LAMBDAS = (0.001, 0.01, 0.1, 1.0, 10.0)


def select_ar_order(util, train_bins, val_bins, orders=AR_ORDERS):
    from metrics import mae
    table = []
    for p in orders:
        m = ARModel(p).fit(util, train_bins)
        yhat = m.predict(util, val_bins)
        y = [util[b] for b in val_bins]
        table.append({"p": p, "val_mae": mae(y, yhat),
                      "n_train_rows": m.n_train,
                      "train_rows_dropped_for_warm_in": m.dropped_train_bins,
                      "rcond_estimate": m.solve_info.get("rcond_estimate")})
    best = min(table, key=lambda r: r["val_mae"])
    return best["p"], table


def select_ridge_lambda(tr_rows, tr_y, va_rows, va_y, spec_name, columns,
                        lambdas=RIDGE_LAMBDAS):
    from metrics import mae
    table = []
    for lam in lambdas:
        m = RidgeModel(lam, spec_name, columns).fit(tr_rows, tr_y)
        table.append({"lambda": lam, "val_mae": mae(va_y, m.predict(va_rows))})
    best = min(table, key=lambda r: r["val_mae"])
    return best["lambda"], table
