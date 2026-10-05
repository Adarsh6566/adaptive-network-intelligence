"""The six required Checkpoint B plots, as hand-written SVG.

Each one answers a stated methodological question, named in its subtitle so the
figure cannot drift away from its purpose. No decorative output.
"""

import statistics

import metrics as mt
import svgplot as sg


def _best_non_persistence(by, key, models):
    cands = [(by[(key, "test", m)]["mae"], m) for m in models
             if m != "persistence"]
    return min(cands)[1] if cands else None


def plot_actual_vs_pred(series, ladders, by, key, models, delta, out):
    """Q: does the best model track the series, or only its level?"""
    sg.Axes.reset_legend()
    u = series[key].util
    L = ladders[key]
    bins = L["persistence"]["test"]["bins"]
    y = [u[b] for b in bins]
    best = _best_non_persistence(by, key, models)
    xs = [b * delta for b in bins]
    allv = y + L["persistence"]["test"]["yhat"] + L[best]["test"]["yhat"]
    c = sg.Canvas(title=f"{key}: actual vs predicted, test window",
                  subtitle="Q: does any model track the series, or only its level? "
                           f"H = 1 bin ({delta} s). Test bins "
                           f"{bins[0]}-{bins[-1]}, never used for selection.")
    ax = sg.Axes(c, (xs[0], xs[-1]), (min(allv) * 0.92, max(allv) * 1.06),
                 "time since window open (s)", "utilization").frame(yfmt="{:.2f}")
    ax.line(xs, y, "#1b2733", "actual", 2.4)
    ax.line(xs, L["persistence"]["test"]["yhat"], sg.PALETTE[0], "persistence", 1.6)
    ax.line(xs, L[best]["test"]["yhat"], sg.PALETTE[1], best, 1.6, dash="5,3")
    p = out / "plot1_c4_actual_vs_predicted.svg"
    c.write(p)
    return (p.name, "actual vs predicted on the untouched test window")


def plot_error_distribution(series, ladders, by, key, models, out):
    """Q: are errors symmetric, or is a model biased?"""
    sg.Axes.reset_legend()
    u = series[key].util
    L = ladders[key]
    bins = L["persistence"]["test"]["bins"]
    y = [u[b] for b in bins]
    best = _best_non_persistence(by, key, models)
    e_p = [p - a for a, p in zip(y, L["persistence"]["test"]["yhat"])]
    e_b = [p - a for a, p in zip(y, L[best]["test"]["yhat"])]
    lo = min(min(e_p), min(e_b))
    hi = max(max(e_p), max(e_b))
    edges, cp = sg.histogram(e_p, 16)
    _, cb = sg.histogram(e_b, 16)
    c = sg.Canvas(title=f"{key}: signed prediction error on test",
                  subtitle="Q: are the errors centred, or does a model lean one way? "
                           "Negative = under-prediction.")
    ax = sg.Axes(c, (lo, hi), (0, max(max(cp), max(cb)) * 1.15),
                 "signed error (predicted - actual)", "count").frame(
                     xfmt="{:+.2f}", yfmt="{:.0f}")
    mids = [(edges[i] + edges[i + 1]) / 2 for i in range(len(cp))]
    ax.line(mids, cp, sg.PALETTE[0],
            f"persistence (bias {statistics.fmean(e_p):+.4f})", 2.0)
    ax.line(mids, cb, sg.PALETTE[1],
            f"{best} (bias {statistics.fmean(e_b):+.4f})", 2.0, dash="5,3")
    ax.vline(0.0, "#444", "2,2", "zero error")
    p = out / "plot2_c4_error_distribution.svg"
    c.write(p)
    return (p.name, "signed error distribution; checks for bias, not just magnitude")


def plot_link_mae(by, headline, extra, models, out):
    """Q: is any improvement consistent across links, or one link's luck?"""
    sg.Axes.reset_legend()
    keys = headline + extra
    vals, labels = [], []
    for m in models:
        # c2 has no cross-link variant: it is excluded from the neighbour map because
        # it is c1 second hop. A missing bar is correct here, not an error.
        vals.append([(by[(k, "test", m)]["mae"] if (k, "test", m) in by else None)
                     for k in keys])
        labels.append(m)
    top = max(v for row in vals for v in row if v is not None) * 1.18
    c = sg.Canvas(width=980, title="Test MAE by link and model",
                  subtitle="Q: is an improvement consistent across links or "
                           "concentrated in one? c2 shown apart -- it is c1's "
                           "second hop, not independent evidence.")
    ax = sg.Axes(c, (0, 1), (0, top), "", "test MAE").frame(xticks=[])
    ax.grouped_bars([k.split()[0] + "\n" + k.split()[1] for k in keys],
                    vals, labels)
    p = out / "plot3_loaded_link_mae.svg"
    c.write(p)
    return (p.name, "per-link test MAE for every model in the ladder")


def plot_over_time(series, ladders, by, key, models, delta, out):
    """Q: does the best model beat persistence everywhere, or only in places?"""
    sg.Axes.reset_legend()
    u = series[key].util
    L = ladders[key]
    bins = L["persistence"]["test"]["bins"]
    y = [u[b] for b in bins]
    best = _best_non_persistence(by, key, models)
    e_p = [abs(a - p) for a, p in zip(y, L["persistence"]["test"]["yhat"])]
    e_b = [abs(a - p) for a, p in zip(y, L[best]["test"]["yhat"])]
    xs = [b * delta for b in bins]
    c = sg.Canvas(title=f"{key}: absolute error over the test window",
                  subtitle=f"Q: is {best}'s advantage spread across time or driven "
                           f"by a few bins? Shaded = bins where it beats "
                           f"persistence.")
    ax = sg.Axes(c, (xs[0], xs[-1]), (0, max(max(e_p), max(e_b)) * 1.12),
                 "time since window open (s)", "absolute error").frame(yfmt="{:.3f}")
    for x, a, b in zip(xs, e_p, e_b):
        if b < a:
            ax.vspan(x - delta * 0.45, x + delta * 0.45, "#1e8449", 0.10)
    ax.line(xs, e_p, sg.PALETTE[0], f"persistence (MAE {statistics.fmean(e_p):.4f})",
            1.9)
    ax.line(xs, e_b, sg.PALETTE[1], f"{best} (MAE {statistics.fmean(e_b):.4f})",
            1.9, dash="5,3")
    p = out / "plot4_persistence_vs_best_over_time.svg"
    c.write(p)
    return (p.name, "paired absolute error over time, with per-bin winner shaded")


def plot_event(series, build_ladder, split_ev, headline, models_for, period, delta,
               out, ev_bin):
    """Q: does error rise when the workload regime changes?"""
    sg.Axes.reset_legend()
    c = sg.Canvas(title="Absolute error across the x1.6 intensity event "
                        "(out-of-sample fold)",
                  subtitle=f"Q: does prediction error rise at a regime change? "
                           f"Fold: train [0,84), evaluate [84,96). Event in bin "
                           f"{ev_bin}; guard band shaded.")
    allv, lines = [], []
    for i, key in enumerate(headline):
        L2, _, _ = build_ladder(series, key, split_ev, period, delta, [])
        u = series[key].util
        bins = L2["persistence"]["val"]["bins"]
        e = [abs(u[b] - p) for b, p in zip(bins, L2["persistence"]["val"]["yhat"])]
        lines.append(([b * delta for b in bins], e, key))
        allv += e
    ax = sg.Axes(c, (84 * delta, 95 * delta), (0, max(allv) * 1.15),
                 "time since window open (s)", "absolute error, persistence").frame(
                     yfmt="{:.3f}")
    ax.vspan(87 * delta, 93 * delta, "#e67e22", 0.16, "event guard 87-93")
    ax.vline(ev_bin * delta, "#c0392b", "3,3", f"event (bin {ev_bin})")
    for i, (xs, e, key) in enumerate(lines):
        ax.line(xs, e, sg.PALETTE[i % len(sg.PALETTE)], key, 2.0)
    p = out / "plot5_event_boundary_error.svg"
    c.write(p)
    return (p.name, "persistence error through the event, from a fold where those "
                    "bins are out-of-sample")


def plot_cross(by, headline, out):
    """Q: does neighbouring-link history add anything over local history?"""
    sg.Axes.reset_legend()
    pairs = [("ridge_short", "local 8 features"),
             ("ridge_cross_short", "local + 4 neighbour lags")]
    vals, labels = [], []
    for m, lab in pairs:
        row = []
        for k in headline:
            r = by.get((k, "test", m))
            row.append(r["mae"] if r else None)
        vals.append(row)
        labels.append(lab)
    pv = [v for row in vals for v in row if v is not None]
    c = sg.Canvas(title="Local versus cross-link features, test MAE",
                  subtitle="Q: does another link's PAST utilization improve a purely "
                           "local forecast? Same base features and same training "
                           "rows; only 4 neighbour lags differ.")
    ax = sg.Axes(c, (0, 1), (0, max(pv) * 1.20), "", "test MAE").frame(xticks=[])
    ax.grouped_bars([k.split()[0] for k in headline], vals, labels,
                    [sg.PALETTE[0], sg.PALETTE[2]])
    p = out / "plot6_local_vs_crosslink.svg"
    c.write(p)
    return (p.name, "isolates the cross-link contribution at fixed base features")


def make_all(series, ladders, by, split, masks, meta, headline, focus, sl,
             models_for, macro, ev_split, out, build_ladder, period, delta):
    models = models_for(focus)
    made = [
        plot_actual_vs_pred(series, ladders, by, focus, models, delta, out),
        plot_error_distribution(series, ladders, by, focus, models, out),
        plot_link_mae(by, headline, ["c2 R2->R4"], models, out),
        plot_over_time(series, ladders, by, focus, models, delta, out),
        plot_event(series, build_ladder, ev_split, headline, models_for, period,
                   delta, out, meta["event"]["bin_index"]),
        plot_cross(by, headline, out),
    ]
    return made
