"""Minimal SVG plotting, standard library only.

matplotlib is not installed and cannot be. SVG is a reasonable substitute here rather
than a compromise: it is text, so a plot diffs and reviews like code, and every
coordinate in it can be traced back to a number in results_checkpoint_b.csv.

Deliberately plain. No gradients, no shadows, no decoration. Each function exists to
answer one methodological question and the axis labels say which.
"""

import html
import math

W, H = 900, 380
PAD_L, PAD_R, PAD_T, PAD_B = 70, 150, 42, 52
PALETTE = ["#1f4e79", "#c0392b", "#1e8449", "#8e44ad", "#d68910", "#17a589"]
GRID = "#d8dde3"
AXIS = "#44505c"
TEXT = "#1b2733"


def _esc(s):
    return html.escape(str(s), quote=True)


class Canvas:
    def __init__(self, width=W, height=H, title="", subtitle=""):
        self.w, self.h = width, height
        self.parts = []
        self.title = title
        self.subtitle = subtitle

    def px(self, x, y):
        return f"{x:.2f},{y:.2f}"

    def add(self, s):
        self.parts.append(s)

    def render(self):
        head = [
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.w}" '
            f'height="{self.h}" viewBox="0 0 {self.w} {self.h}" '
            f'font-family="DejaVu Sans, Verdana, sans-serif">',
            f'<rect width="{self.w}" height="{self.h}" fill="#ffffff"/>',
        ]
        if self.title:
            head.append(f'<text x="{PAD_L}" y="22" font-size="15" font-weight="600" '
                        f'fill="{TEXT}">{_esc(self.title)}</text>')
        if self.subtitle:
            head.append(f'<text x="{PAD_L}" y="37" font-size="11" fill="#5b6770">'
                        f'{_esc(self.subtitle)}</text>')
        return "\n".join(head + self.parts + ["</svg>"]) + "\n"

    def write(self, path):
        from pathlib import Path
        Path(path).write_text(self.render(), encoding="utf-8")
        return path


class Axes:
    """Linear axes with a data-to-pixel map."""

    def __init__(self, canvas, xlim, ylim, xlabel="", ylabel=""):
        self.c = canvas
        self.x0, self.x1 = xlim
        self.y0, self.y1 = ylim
        if self.x1 == self.x0:
            self.x1 = self.x0 + 1
        if self.y1 == self.y0:
            self.y1 = self.y0 + 1
        self.xlabel, self.ylabel = xlabel, ylabel
        self.left = PAD_L
        self.right = canvas.w - PAD_R
        self.top = PAD_T
        self.bottom = canvas.h - PAD_B

    def X(self, x):
        return self.left + (x - self.x0) / (self.x1 - self.x0) * (self.right - self.left)

    def Y(self, y):
        return self.bottom - (y - self.y0) / (self.y1 - self.y0) * (self.bottom - self.top)

    def frame(self, xticks=None, yticks=None, xfmt="{:.0f}", yfmt="{:.2f}"):
        c = self.c
        if yticks is None:
            yticks = _ticks(self.y0, self.y1, 5)
        if xticks is None:
            xticks = _ticks(self.x0, self.x1, 6)
        for y in yticks:
            py = self.Y(y)
            c.add(f'<line x1="{self.left}" y1="{py:.2f}" x2="{self.right}" '
                  f'y2="{py:.2f}" stroke="{GRID}" stroke-width="1"/>')
            c.add(f'<text x="{self.left - 8}" y="{py + 4:.2f}" font-size="10" '
                  f'text-anchor="end" fill="{AXIS}">{yfmt.format(y)}</text>')
        for x in xticks:
            pxx = self.X(x)
            c.add(f'<line x1="{pxx:.2f}" y1="{self.top}" x2="{pxx:.2f}" '
                  f'y2="{self.bottom}" stroke="{GRID}" stroke-width="1"/>')
            c.add(f'<text x="{pxx:.2f}" y="{self.bottom + 16:.2f}" font-size="10" '
                  f'text-anchor="middle" fill="{AXIS}">{xfmt.format(x)}</text>')
        c.add(f'<rect x="{self.left}" y="{self.top}" '
              f'width="{self.right - self.left}" height="{self.bottom - self.top}" '
              f'fill="none" stroke="{AXIS}" stroke-width="1.2"/>')
        if self.xlabel:
            c.add(f'<text x="{(self.left + self.right) / 2:.0f}" '
                  f'y="{self.c.h - 12}" font-size="11" text-anchor="middle" '
                  f'fill="{TEXT}">{_esc(self.xlabel)}</text>')
        if self.ylabel:
            cy = (self.top + self.bottom) / 2
            c.add(f'<text x="16" y="{cy:.0f}" font-size="11" text-anchor="middle" '
                  f'fill="{TEXT}" transform="rotate(-90 16 {cy:.0f})">'
                  f'{_esc(self.ylabel)}</text>')
        return self

    def line(self, xs, ys, colour, label=None, width=1.8, dash=None):
        pts = " ".join(f"{self.X(x):.2f},{self.Y(y):.2f}" for x, y in zip(xs, ys))
        d = f' stroke-dasharray="{dash}"' if dash else ""
        self.c.add(f'<polyline points="{pts}" fill="none" stroke="{colour}" '
                   f'stroke-width="{width}"{d}/>')
        if label:
            self._legend(label, colour, dash)
        return self

    def dots(self, xs, ys, colour, label=None, r=2.4):
        for x, y in zip(xs, ys):
            self.c.add(f'<circle cx="{self.X(x):.2f}" cy="{self.Y(y):.2f}" r="{r}" '
                       f'fill="{colour}" fill-opacity="0.85"/>')
        if label:
            self._legend(label, colour)
        return self

    def bars(self, labels, values, colour=PALETTE[0], yfmt="{:.4f}"):
        n = len(values)
        span = (self.right - self.left) / max(1, n)
        for i, (lab, v) in enumerate(zip(labels, values)):
            cx = self.left + span * (i + 0.5)
            bw = span * 0.52
            y = self.Y(max(0.0, v))
            y0 = self.Y(0.0)
            self.c.add(f'<rect x="{cx - bw/2:.2f}" y="{min(y, y0):.2f}" '
                       f'width="{bw:.2f}" height="{abs(y0 - y):.2f}" '
                       f'fill="{colour}" fill-opacity="0.85"/>')
            self.c.add(f'<text x="{cx:.2f}" y="{min(y, y0) - 5:.2f}" font-size="9" '
                       f'text-anchor="middle" fill="{TEXT}">{yfmt.format(v)}</text>')
            self.c.add(f'<text x="{cx:.2f}" y="{self.bottom + 16:.2f}" font-size="9" '
                       f'text-anchor="middle" fill="{AXIS}">{_esc(lab)}</text>')
        return self

    def grouped_bars(self, group_labels, series_values, series_labels,
                     colours=None, yfmt="{:.3f}"):
        colours = colours or PALETTE
        ng, ns = len(group_labels), len(series_values)
        span = (self.right - self.left) / max(1, ng)
        bw = span * 0.72 / ns
        for gi, lab in enumerate(group_labels):
            base = self.left + span * gi + span * 0.14
            for si in range(ns):
                v = series_values[si][gi]
                if v is None:
                    continue
                x = base + si * bw
                y, y0 = self.Y(max(0.0, v)), self.Y(0.0)
                self.c.add(f'<rect x="{x:.2f}" y="{min(y, y0):.2f}" '
                           f'width="{bw*0.9:.2f}" height="{abs(y0-y):.2f}" '
                           f'fill="{colours[si % len(colours)]}" '
                           f'fill-opacity="0.88"/>')
            self.c.add(f'<text x="{self.left + span*(gi+0.5):.2f}" '
                       f'y="{self.bottom + 16:.2f}" font-size="9.5" '
                       f'text-anchor="middle" fill="{AXIS}">{_esc(lab)}</text>')
        for si, lab in enumerate(series_labels):
            self._legend(lab, colours[si % len(colours)])
        return self

    def hline(self, y, colour=AXIS, dash="4,3", label=None):
        py = self.Y(y)
        self.c.add(f'<line x1="{self.left}" y1="{py:.2f}" x2="{self.right}" '
                   f'y2="{py:.2f}" stroke="{colour}" stroke-width="1.2" '
                   f'stroke-dasharray="{dash}"/>')
        if label:
            self.c.add(f'<text x="{self.right - 4}" y="{py - 4:.2f}" font-size="9.5" '
                       f'text-anchor="end" fill="{colour}">{_esc(label)}</text>')
        return self

    def vspan(self, x_lo, x_hi, colour="#e67e22", opacity=0.14, label=None):
        a, b = self.X(x_lo), self.X(x_hi)
        self.c.add(f'<rect x="{a:.2f}" y="{self.top}" width="{max(1.0, b-a):.2f}" '
                   f'height="{self.bottom - self.top}" fill="{colour}" '
                   f'fill-opacity="{opacity}"/>')
        if label:
            self.c.add(f'<text x="{(a+b)/2:.2f}" y="{self.top + 13:.2f}" '
                       f'font-size="9.5" text-anchor="middle" fill="#a0522d">'
                       f'{_esc(label)}</text>')
        return self

    def vline(self, x, colour="#c0392b", dash="3,3", label=None):
        pxx = self.X(x)
        self.c.add(f'<line x1="{pxx:.2f}" y1="{self.top}" x2="{pxx:.2f}" '
                   f'y2="{self.bottom}" stroke="{colour}" stroke-width="1.3" '
                   f'stroke-dasharray="{dash}"/>')
        if label:
            self.c.add(f'<text x="{pxx + 4:.2f}" y="{self.top + 13:.2f}" '
                       f'font-size="9.5" fill="{colour}">{_esc(label)}</text>')
        return self

    _legend_n = 0

    def _legend(self, label, colour, dash=None):
        y = self.top + 6 + Axes._legend_n * 15
        Axes._legend_n += 1
        x = self.right + 12
        d = f' stroke-dasharray="{dash}"' if dash else ""
        self.c.add(f'<line x1="{x}" y1="{y}" x2="{x + 20}" y2="{y}" '
                   f'stroke="{colour}" stroke-width="2.6"{d}/>')
        self.c.add(f'<text x="{x + 25}" y="{y + 3.5}" font-size="10" fill="{TEXT}">'
                   f'{_esc(label)}</text>')

    @staticmethod
    def reset_legend():
        Axes._legend_n = 0


def _ticks(lo, hi, n):
    if hi <= lo:
        return [lo]
    raw = (hi - lo) / n
    mag = 10 ** math.floor(math.log10(raw))
    for m in (1, 2, 2.5, 5, 10):
        if raw <= m * mag:
            step = m * mag
            break
    else:
        step = 10 * mag
    start = math.ceil(lo / step) * step
    out, v = [], start
    while v <= hi + 1e-12:
        out.append(round(v, 10))
        v += step
    return out


def histogram(values, bins=18):
    """(edges, counts) for an error-distribution plot."""
    if not values:
        return [], []
    lo, hi = min(values), max(values)
    if hi == lo:
        hi = lo + 1e-9
    step = (hi - lo) / bins
    counts = [0] * bins
    for v in values:
        i = min(bins - 1, int((v - lo) / step))
        counts[i] += 1
    edges = [lo + i * step for i in range(bins + 1)]
    return edges, counts
