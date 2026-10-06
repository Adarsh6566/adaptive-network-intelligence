"""Stage 4 Part B diagnostics, as SVG (stdlib only).

Each plot answers one question. The pair that carries the stage's finding is plot 1 and
plot 2: under `strict` the models lose the ABILITY to predict while their accuracy on
surviving bins is unchanged, and under `lofc` they keep full coverage and pay in accuracy
instead. Showing only one of those would misrepresent the result.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "prediction"))

import svgplot as sg                                                # noqa: E402

FOCUS = "c4 R3->R4"
SHOW = ["persistence", "seasonal_naive", "ewma", "window_mean", "ar_ols", "ridge_short",
        "ridge_full"]


def _pick(agg, series, strategy, model):
    rows = [a for a in agg if a["series"] == series and a["strategy"] == strategy
            and a["model"] == model]
    rows.sort(key=lambda a: a["requested_rate_pct"])
    return rows


def _band(c, ax, xs, los, his, colour):
    pts = ([(ax.X(x), ax.Y(v)) for x, v in zip(xs, los) if v is not None]
           + [(ax.X(x), ax.Y(v)) for x, v in reversed(list(zip(xs, his)))
              if v is not None])
    if len(pts) < 3:
        return
    path = " ".join(f"{x:.2f},{y:.2f}" for x, y in pts)
    c.add(f'<polygon points="{path}" fill="{colour}" fill-opacity="0.13" '
          f'stroke="none"/>')


def plot_coverage(agg, out, strategy="strict"):
    """Q: at what rate does each model stop being able to predict at all?"""
    sg.Axes.reset_legend()
    c = sg.Canvas(width=980,
                  title=f"Coverage under {strategy}: can a prediction be made at all? "
                        f"({FOCUS})",
                  subtitle="Q: of the 360 test bins, how many does each model still "
                           "cover? Under strict nothing is invented, so a model with a "
                           "missing input simply abstains. Band = 95% bootstrap CI over "
                           "20 mask replicates.")
    ax = sg.Axes(c, (-2, 82), (-0.04, 1.08), "requested missing rate (%)",
                 "fraction of test bins predicted").frame(yfmt="{:.2f}", xfmt="{:.0f}")
    for i, m in enumerate(SHOW):
        rows = _pick(agg, FOCUS, strategy, m)
        if not rows:
            continue
        xs = [r["requested_rate_pct"] for r in rows]
        mu = [r["coverage"]["mean"] for r in rows]
        lo = [r["coverage"]["lo"] if r["coverage"]["lo"] is not None
              else r["coverage"]["mean"] for r in rows]
        hi = [r["coverage"]["hi"] if r["coverage"]["hi"] is not None
              else r["coverage"]["mean"] for r in rows]
        col = sg.PALETTE[i % len(sg.PALETTE)]
        _band(c, ax, xs, lo, hi, col)
        ax.line(xs, mu, col, m, 1.8)
        ax.dots(xs, mu, col, None, r=2.2)
    p = out / f"plot1_coverage_{strategy}.svg"
    c.write(p)
    return (p.name, f"fraction of test bins a prediction could be made for, under "
                    f"{strategy}")


def plot_delta_mae(agg, out, strategy="lofc"):
    """Q: when a prediction IS made, how much worse is it?"""
    sg.Axes.reset_legend()
    rows_all = [r for m in SHOW for r in _pick(agg, FOCUS, strategy, m)]
    vals = [r["delta_mae"]["mean"] for r in rows_all
            if r["delta_mae"]["mean"] is not None]
    his = [r["delta_mae"]["hi"] for r in rows_all if r["delta_mae"]["hi"] is not None]
    los = [r["delta_mae"]["lo"] for r in rows_all if r["delta_mae"]["lo"] is not None]
    top = max(vals + his + [0.0]) * 1.2 or 0.01
    bot = min(vals + los + [0.0]) * 1.2
    c = sg.Canvas(width=980,
                  title=f"Accuracy cost of missing telemetry under {strategy} ({FOCUS})",
                  subtitle="Q: holding the evaluated bins fixed, how much does MAE rise? "
                           "Each point is MAE(condition) - MAE(complete inputs) over the "
                           "SAME bins and the same model, so coverage differences cannot "
                           "leak into it. Band = 95% CI over 20 replicates.")
    ax = sg.Axes(c, (-2, 82), (bot, top), "requested missing rate (%)",
                 "MAE increase vs complete inputs").frame(yfmt="{:.4f}", xfmt="{:.0f}")
    ax.hline(0.0, "#9aa5b1", "4,3", "no change")
    for i, m in enumerate(SHOW):
        rows = _pick(agg, FOCUS, strategy, m)
        if not rows:
            continue
        xs = [r["requested_rate_pct"] for r in rows]
        mu = [r["delta_mae"]["mean"] for r in rows]
        lo = [r["delta_mae"]["lo"] if r["delta_mae"]["lo"] is not None else v
              for r, v in zip(rows, mu)]
        hi = [r["delta_mae"]["hi"] if r["delta_mae"]["hi"] is not None else v
              for r, v in zip(rows, mu)]
        col = sg.PALETTE[i % len(sg.PALETTE)]
        _band(c, ax, xs, lo, hi, col)
        ax.line(xs, mu, col, m, 1.8)
        ax.dots(xs, mu, col, None, r=2.2)
    p = out / f"plot2_delta_mae_{strategy}.svg"
    c.write(p)
    return (p.name, f"paired MAE increase against complete inputs, under {strategy}")


def plot_strategy_contrast(agg, out, model="persistence"):
    """Q: what does declaring forward-fill actually buy, and cost?"""
    sg.Axes.reset_legend()
    c = sg.Canvas(width=980, height=360,
                  title=f"strict versus lofc for {model} ({FOCUS})",
                  subtitle="Q: abstain, or carry the last observation forward? strict "
                           "keeps every prediction exact and loses coverage; lofc keeps "
                           "coverage at 1.0 and pays in error. This is the trade Part A "
                           "flagged, measured.")
    ax = sg.Axes(c, (-2, 82), (-0.04, 1.12), "requested missing rate (%)",
                 "coverage (lines) / scaled MAE rise (dashed)"
                 ).frame(yfmt="{:.2f}", xfmt="{:.0f}")
    for i, strat in enumerate(("strict", "lofc")):
        rows = _pick(agg, FOCUS, strat, model)
        if not rows:
            continue
        xs = [r["requested_rate_pct"] for r in rows]
        ax.line(xs, [r["coverage"]["mean"] for r in rows], sg.PALETTE[i],
                f"{strat}: coverage", 2.0)
    dm = _pick(agg, FOCUS, "lofc", model)
    if dm:
        peak = max([abs(r["delta_mae"]["mean"] or 0.0) for r in dm]) or 1.0
        ax.line([r["requested_rate_pct"] for r in dm],
                [abs(r["delta_mae"]["mean"] or 0.0) / peak for r in dm],
                sg.PALETTE[3], f"lofc: MAE rise (peak {peak:.4f})", 1.6, dash="4,3")
    p = out / f"plot3_strategy_contrast_{model}.svg"
    c.write(p)
    return (p.name, "the abstain-versus-forward-fill trade, measured on one model")


def plot_mae_levels(agg, out, strategy="lofc"):
    """Q: does the ranking of models survive degradation?"""
    sg.Axes.reset_legend()
    rates = sorted({r["requested_rate_pct"] for r in agg})
    show_rates = [r for r in rates if r in (0, 40, 80)]
    vals, labels = [], []
    for rate in show_rates:
        col = []
        for m in SHOW:
            rows = [r for r in _pick(agg, FOCUS, strategy, m)
                    if r["requested_rate_pct"] == rate]
            col.append(rows[0]["mae"]["mean"] if rows and rows[0]["mae"]["mean"]
                       else 0.0)
        vals.append(col)
        labels.append(f"{rate}%")
    c = sg.Canvas(width=980,
                  title=f"Absolute MAE by model and rate under {strategy} ({FOCUS})",
                  subtitle="Q: does the ordering of the ladder change as telemetry is "
                           "lost? Bars are each model's MAE on the bins it covered, so "
                           "compare WITHIN a rate; across rates use plot 2.")
    ax = sg.Axes(c, (0, 1), (0, max(max(v) for v in vals) * 1.2), "",
                 "MAE (utilization)").frame(xticks=[], yfmt="{:.3f}")
    ax.grouped_bars(SHOW, vals, labels)
    p = out / f"plot4_mae_levels_{strategy}.svg"
    c.write(p)
    return (p.name, "model ranking within each rate")


def plot_across_links(agg, out, strategy="lofc", model="ewma"):
    """Q: is the degradation curve a property of the method or of one link?"""
    sg.Axes.reset_legend()
    series = sorted({a["series"] for a in agg})
    c = sg.Canvas(width=980, height=360,
                  title=f"The same curve on all three distinct loaded links "
                        f"({model}, {strategy})",
                  subtitle="Q: is this a property of the method or of one link? c1 and "
                           "c2 are two hops of one path (r = 1.0000), so only c1, c3 and "
                           "c4 are distinct.")
    rows_all = [r for s in series for r in _pick(agg, s, strategy, model)]
    vals = [r["delta_mae"]["mean"] for r in rows_all
            if r["delta_mae"]["mean"] is not None] or [0.0]
    ax = sg.Axes(c, (-2, 82), (min(vals + [0.0]) * 1.2, max(vals + [0.001]) * 1.25),
                 "requested missing rate (%)", "MAE increase vs complete inputs"
                 ).frame(yfmt="{:.4f}", xfmt="{:.0f}")
    ax.hline(0.0, "#9aa5b1", "4,3", "no change")
    for i, s in enumerate(series):
        rows = _pick(agg, s, strategy, model)
        if not rows:
            continue
        ax.line([r["requested_rate_pct"] for r in rows],
                [r["delta_mae"]["mean"] or 0.0 for r in rows],
                sg.PALETTE[i % len(sg.PALETTE)], s, 1.8)
    p = out / f"plot5_across_links_{model}_{strategy}.svg"
    c.write(p)
    return (p.name, "the degradation curve on each distinct loaded link")


def make_all(agg, out):
    out.mkdir(parents=True, exist_ok=True)
    return [
        plot_coverage(agg, out, "strict"),
        plot_delta_mae(agg, out, "lofc"),
        plot_strategy_contrast(agg, out, "persistence"),
        plot_mae_levels(agg, out, "lofc"),
        plot_across_links(agg, out, "lofc", "ewma"),
    ]


if __name__ == "__main__":
    import json
    root = Path(sys.argv[1] if len(sys.argv) > 1 else ".")
    d = root / "experiments" / "prediction_degraded"
    agg = json.loads((d / "degradation_curve.json").read_text())
    for name, why in make_all(agg, d / "plots"):
        print(f"  {name:<44} {why}")
