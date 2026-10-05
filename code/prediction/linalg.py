"""Small dense linear algebra, standard library only.

Scope is deliberately narrow: solve a symmetric normal-equation system of order <= 20.
This is not a numpy substitute and nothing here should grow into one.

NUMERICAL CHOICES, AND WHY.

Ridge with lambda > 0 makes X'X + lambda*I strictly positive definite, so Cholesky is
both the fastest and the most stable option and its failure is itself diagnostic -- a
non-positive pivot means the matrix is not PD, which with a positive lambda means
something upstream is wrong rather than merely ill-conditioned.

Plain OLS (the AR model) has no such guarantee: lagged utilization columns are strongly
collinear by construction, and X'X can be near-singular. That path therefore uses
Gaussian elimination with partial pivoting, which does not assume definiteness, and
reports a reciprocal-condition estimate so a degenerate fit is visible in the manifest
instead of emerging as absurd coefficients.

Nothing here silently regularises an OLS problem. If a solve is rank-deficient the
caller is told.
"""

import math


class LinAlgError(RuntimeError):
    pass


def gram(X):
    """X'X for X given as a list of rows."""
    n, k = len(X), len(X[0])
    A = [[0.0] * k for _ in range(k)]
    for r in X:
        for i in range(k):
            ri = r[i]
            if ri == 0.0:
                continue
            Ai = A[i]
            for j in range(i, k):
                Ai[j] += ri * r[j]
    for i in range(k):                       # mirror the upper triangle
        for j in range(i):
            A[i][j] = A[j][i]
    return A


def matvec_t(X, y):
    """X'y."""
    k = len(X[0])
    out = [0.0] * k
    for r, yi in zip(X, y):
        if yi == 0.0:
            continue
        for i in range(k):
            out[i] += r[i] * yi
    return out


def cholesky(A):
    """Lower-triangular L with L L' = A. Raises if A is not positive definite."""
    n = len(A)
    L = [[0.0] * n for _ in range(n)]
    min_pivot = float("inf")
    for i in range(n):
        for j in range(i + 1):
            s = A[i][j] - sum(L[i][k] * L[j][k] for k in range(j))
            if i == j:
                if s <= 0.0:
                    raise LinAlgError(
                        f"matrix is not positive definite: pivot {i} = {s:.6g}")
                min_pivot = min(min_pivot, s)
                L[i][j] = math.sqrt(s)
            else:
                L[i][j] = s / L[j][j]
    return L, min_pivot


def solve_spd(A, b):
    """Solve A x = b for symmetric positive definite A, via Cholesky."""
    L, min_pivot = cholesky(A)
    n = len(b)
    y = [0.0] * n
    for i in range(n):                       # forward substitution
        y[i] = (b[i] - sum(L[i][k] * y[k] for k in range(i))) / L[i][i]
    x = [0.0] * n
    for i in reversed(range(n)):             # back substitution
        x[i] = (y[i] - sum(L[k][i] * x[k] for k in range(i + 1, n))) / L[i][i]
    return x, {"method": "cholesky", "min_pivot": min_pivot}


def solve_general(A, b):
    """Solve A x = b by Gaussian elimination with partial pivoting.

    Returns (x, info) where info carries a reciprocal-condition ESTIMATE: the ratio
    of the smallest to the largest absolute pivot encountered. It is a cheap proxy,
    not a true condition number, and is labelled as such wherever it is reported.
    """
    n = len(b)
    M = [list(A[i]) + [b[i]] for i in range(n)]
    pivots = []
    for c in range(n):
        p = max(range(c, n), key=lambda r: abs(M[r][c]))
        if abs(M[p][c]) < 1e-300:
            raise LinAlgError(f"singular matrix at column {c}")
        if p != c:
            M[c], M[p] = M[p], M[c]
        pivots.append(abs(M[c][c]))
        inv = 1.0 / M[c][c]
        for r in range(c + 1, n):
            f = M[r][c] * inv
            if f == 0.0:
                continue
            for j in range(c, n + 1):
                M[r][j] -= f * M[c][j]
    x = [0.0] * n
    for i in reversed(range(n)):
        x[i] = (M[i][n] - sum(M[i][j] * x[j] for j in range(i + 1, n))) / M[i][i]
    return x, {"method": "gauss_partial_pivot",
               "min_pivot": min(pivots), "max_pivot": max(pivots),
               "rcond_estimate": min(pivots) / max(pivots)}


def ridge_solve(X, y, lam):
    """Closed-form ridge coefficients for centred y and standardised X.

    Solves (X'X + lam*I) beta = X'y. No intercept column: the caller centres y on
    the TRAINING mean and adds it back at prediction time, so the intercept is never
    penalised -- penalising it would shrink the forecast toward zero rather than
    toward the training level, which on a series with mean 0.47 would be a large and
    entirely artificial bias.
    """
    if lam < 0:
        raise ValueError("lambda must be >= 0")
    A = gram(X)
    k = len(A)
    for i in range(k):
        A[i][i] += lam
    b = matvec_t(X, y)
    if lam > 0:
        return solve_spd(A, b)
    return solve_general(A, b)
