"""Five diagnostics for the MCAR engine, as SVG (stdlib only).

Each answers one question about whether the engine behaves as specified. None of them
says anything about prediction: that is Part B.
"""

import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "prediction"))

import svgplot as sg                                               # noqa: E402

FOCUS = "c4 R3->R4"


def plot_requested_vs_actual(all_rows, rates, n_rep, n_bins, primary, out):
    """Q: is the realized rate consistent with independent Bernoulli draws?"""
    sg.Axes.reset_legend()
    import math
    c = sg.Canvas(title="Requested versus realized missing fraction",
                  subtitle=f"Q: does the realized rate scatter as independent "
                           f"Bernoulli draws predict? {n_rep} replicates x "
                           f"{len(primary)} primary links, {n_bins} bins. "
                           f"Band = +/-2 sd of one draw.")
    ax = sg.Axes(c, (-3, 83), (-3, 90), "requested missing rate (%)",
                 "realized missing rate (%)").frame(yfmt="{:.0f}", xfmt="{:.0f}")
    ax.line([0, 80], [0, 80], "#9aa5b1", "requested = realized", 1.4, dash="4,3")
    for rate in rates:
        p = rate / 100.0
        sd = 100.0 * math.sqrt(p * (1 - p) / n_bins) if 0 < p < 1 else 0.0
        if sd:
            lo, hi = rate - 2 * sd, rate + 2 * sd
            a, b = ax.X(rate) - 4, ax.X(rate) + 4
            c.add(f'<rect x="{a:.2f}" y="{ax.Y(hi):.2f}" width="{b-a:.2f}" '
                  f'height="{abs(ax.Y(lo)-ax.Y(hi)):.2f}" fill="#1f4e79" '
                  f'fill-opacity="0.12"/>')
    xs = [r["requested_rate_pct"] for r in all_rows if r["series"] in primary]
    ys = [r["actual_rate_pct"] for r in all_rows if r["series"] in primary]
    ax.dots(xs, ys, sg.PALETTE[1], "one replicate x link", r=2.0)
    p = out / "plot1_requested_vs_actual.svg"
    c.write(p)
    return (p.name, "realized rate against requested, with the +/-2 sd Bernoulli band")


def plot_run_lengths(gap_rows, rates, out):
    """Q: is gap clustering chance, or has something structured crept in?"""
    sg.Axes.reset_legend()
    meas, expt, labels = [], [], []
    for rate in rates:
        if rate == 0:
            continue
        r = next((x for x in gap_rows if x["requested_rate_pct"] == rate
                  and x["series"] == FOCUS), None)
        if not r:
            continue
        labels.append(f"{rate}%")
        meas.append(r["mean_missing_run_bins"])
        expt.append(r["expected_mean_missing_run_bins_mcar"] or 0.0)
    c = sg.Canvas(title=f"Mean missing-run length against the MCAR expectation "
                        f"({FOCUS})",
                  subtitle="Q: is the clustering of gaps chance? Under MCAR gap "
                           "lengths are geometric with mean 1/(1-p); measured near "
                           "expected is the intended behaviour.")
    ax = sg.Axes(c, (0, 1), (0, max(meas + expt) * 1.25), "", "mean run length (bins)"
                 ).frame(xticks=[], yfmt="{:.1f}")
    ax.grouped_bars(labels, [meas, expt], ["measured", "expected 1/(1-p)"],
                    [sg.PALETTE[1], sg.PALETTE[0]])
    p = out / "plot2_run_length_vs_expected.svg"
    c.write(p)
    return (p.name, "measured gap clustering against the geometric MCAR expectation")


def plot_missingness_over_time(series, degrade, rates, n_bins, delta, out):
    """Q: is removal spread over the record, or concentrated in one stretch?"""
    sg.Axes.reset_legend()
    show = [r for r in rates if r in (10, 40, 80)]
    c = sg.Canvas(height=320,
                  title=f"Where the removals fall over time ({FOCUS}, replicate 0)",
                  subtitle="Q: is removal spread across the record? Each tick is one "
                           "removed 10 s bin. Rows are missingness rates.")
    ax = sg.Axes(c, (0, n_bins * delta), (0, len(show) + 0.6),
                 "time since window open (s)", "").frame(yticks=[], xfmt="{:.0f}")
    for i, rate in enumerate(show):
        m, _ = degrade.mask_for_series(FOCUS, n_bins, rate, 0)
        y = len(show) - i - 0.2
        col = sg.PALETTE[i % len(sg.PALETTE)]
        for b, removed in enumerate(m):
            if removed:
                x = ax.X(b * delta)
                c.add(f'<line x1="{x:.2f}" y1="{ax.Y(y + 0.34):.2f}" '
                      f'x2="{x:.2f}" y2="{ax.Y(y - 0.34):.2f}" stroke="{col}" '
                      f'stroke-width="1.5" stroke-opacity="0.85"/>')
        c.add(f'<text x="{ax.left - 8:.2f}" y="{ax.Y(y) + 4:.2f}" font-size="10" '
              f'text-anchor="end" fill="{sg.TEXT}">{rate}%</text>')
    p = out / "plot3_missingness_over_time.svg"
    c.write(p)
    return (p.name, "temporal placement of removed bins at three rates")


def plot_independence(indep, out):
    """Q: does the chance of removal depend on the value being removed?"""
    sg.Axes.reset_legend()
    rates = sorted(indep)
    vals, labels = [], []
    for rate in rates:
        prof = indep[rate]
        vals.append([r["missing_rate"] * 100 for r in prof["profile"]])
        labels.append(f"{rate}%")
    qs = [f"Q{r['quantile']}" for r in indep[rates[0]]["profile"]]
    flat = [v for row in vals for v in row]
    c = sg.Canvas(width=980,
                  title="P(missing | utilization quantile) -- the MCAR diagnostic",
                  subtitle="Q: does removal depend on the value it hides? Flat across "
                           "quantiles is consistent with independence. Dashed lines "
                           "are the requested rates.")
    ax = sg.Axes(c, (0, 1), (0, max(flat) * 1.18), "utilization quantile (low to high)",
                 "removal rate (%)").frame(xticks=[], yfmt="{:.0f}")
    ax.grouped_bars(qs, vals, labels)
    for rate in rates:
        ax.hline(rate, "#7b8794", "3,3", None)
    p = out / "plot4_independence_diagnostic.svg"
    c.write(p)
    return (p.name, "removal rate by utilization quantile, pooled over non-constant "
                    "series")


def plot_complete_vs_degraded(series, degrade, n_bins, delta, out, rate=40):
    """Q: what does a degraded series actually look like to a model?"""
    sg.Axes.reset_legend()
    u = series[FOCUS].util
    m, _ = degrade.mask_for_series(FOCUS, n_bins, rate, 0)
    xs = [b * delta for b in range(n_bins)]
    c = sg.Canvas(title=f"Complete versus degraded telemetry ({FOCUS}, {rate}% MCAR)",
                  subtitle="Q: what reaches a model? Grey = canonical complete series "
                           "(reference only). Dots = observations that survive. "
                           "Shading = removed bins, value absent, not zero.")
    ax = sg.Axes(c, (0, n_bins * delta), (0, max(u) * 1.12),
                 "time since window open (s)", "utilization").frame(yfmt="{:.2f}")
    for b, removed in enumerate(m):
        if removed:
            ax.vspan(b * delta - delta * 0.45, b * delta + delta * 0.45,
                     "#c0392b", 0.10)
    ax.line(xs, u, "#9aa5b1", "complete (ground truth, not an input)", 1.4)
    kept_x = [b * delta for b in range(n_bins) if not m[b]]
    kept_y = [u[b] for b in range(n_bins) if not m[b]]
    ax.dots(kept_x, kept_y, sg.PALETTE[0], f"observed ({len(kept_x)} of {n_bins})",
            r=2.3)
    p = out / "plot5_complete_vs_degraded.svg"
    c.write(p)
    return (p.name, "a degraded series as a model would see it, against ground truth")


def make_all(series, all_rows, gap_rows, indep, rates, n_rep, n_bins, delta, out,
             degrade, primary):
    return [
        plot_requested_vs_actual(all_rows, rates, n_rep, n_bins, primary, out),
        plot_run_lengths(gap_rows, rates, out),
        plot_missingness_over_time(series, degrade, rates, n_bins, delta, out),
        plot_independence(indep, out),
        plot_complete_vs_degraded(series, degrade, n_bins, delta, out),
    ]
