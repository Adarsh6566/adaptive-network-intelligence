"""Measure what the workload actually produced.

The point of this file is to prevent a specific mistake: declaring a workload
"realistic" because it contains TCP, UDP and bursts. Containing those ingredients
says nothing about whether the resulting time series has usable structure. So this
measures, and reports, and asserts nothing.

It also deliberately does NOT evaluate predictability with a model. The one number
here that touches prediction is the lag-1 persistence error, which is arithmetic on
the series itself (mean |x[t] - x[t-1]|) and not a fitted model. It is included
because the single most useful thing to know about a candidate forecasting dataset is
whether the trivial predictor already solves it.

Usage:
    python3 code/run0/analyze_workload.py --run experiments/runs/<run_id>
"""

import argparse
import json
import math
import statistics
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import yaml                                                        # noqa: E402

import derive                                                      # noqa: E402
from pcap_reader import iter_packets                               # noqa: E402
from tabular import read_table, write_table                       # noqa: E402

LOADED_DIR = {"c1": "R1->R2", "c2": "R2->R4", "c3": "R1->R3",
              "c4": "R3->R4", "c5": "R1->R5", "c6": "R5->R4"}


# ------------------------------------------------------------------ statistics

def acf(x: list, lag: int) -> float:
    """Sample autocorrelation at one lag. Returns None when undefined (a constant
    series has zero variance, and 'undefined' is the honest answer there -- reporting
    0.0 would read as 'no autocorrelation' when the truth is 'no variation')."""
    n = len(x)
    if n <= lag + 1:
        return None
    m = statistics.fmean(x)
    denom = sum((v - m) ** 2 for v in x)
    if denom <= 0:
        return None
    num = sum((x[i] - m) * (x[i + lag] - m) for i in range(n - lag))
    return num / denom


def quantile(sorted_x: list, q: float):
    if not sorted_x:
        return None
    i = min(len(sorted_x) - 1, max(0, int(round(q * (len(sorted_x) - 1)))))
    return sorted_x[i]


def dominant_period(x: list, step_s: float, min_lag: int, max_lag: int,
                    expected_period_s: float = None):
    """Lag of the LARGEST POSITIVE local ACF maximum beyond the short-lag decay.

    Two earlier versions were wrong in different ways, and the docstring is explicit
    about both because the metric's failure mode is to return a plausible number.

    (1) The first took the global maximum over the search range. ACF decays
        monotonically at short lags, so the global max is always the smallest lag
        searched: it reported "20 s" for a series with a configured 600 s cycle. Not a
        weak seasonal signal -- a metric incapable of detecting one.

    (2) The second searched for local maxima but accepted any of them, and the
        docstring called it "the first local maximum". On the Stage 3 pilot the first
        local maximum past the decay sits at lag 33 with ACF -0.318: a local maximum of
        a trough, where the series is ANTI-correlated with itself. Describing a period
        there would be worse than reporting none. It only avoided that answer because
        it then took the largest candidate, so the code and its own description
        disagreed about the method while agreeing on the output.

    What it does now: a periodic component at P makes the ACF fall, go negative near
    P/2, and rise again to a peak at P. The search starts after the ACF first turns
    negative, considers only local maxima with POSITIVE autocorrelation -- a recurrence
    means the series resembles itself, which a negative value denies -- and returns the
    largest of them.

    acf_at_expected is reported alongside: the configured period is known, so the
    honest question is whether the ACF is elevated at that lag, not only whether a
    blind search rediscovers it.
    """
    n = len(x)
    max_lag = min(max_lag, n // 2 - 1)
    if max_lag <= min_lag + 2:
        return {"lag": None, "period_s": None, "acf": None}
    vals = {}
    for lag in range(1, max_lag + 1):
        v = acf(x, lag)
        if v is not None:
            vals[lag] = v

    # Start searching after the ACF first turns negative; that is past the decay and
    # past the P/2 trough, so anything found after it is a genuine recurrence.
    first_neg = next((lag for lag in sorted(vals) if vals[lag] < 0), None)
    start = max(min_lag, (first_neg + 1) if first_neg else min_lag)

    best, best_v = None, None
    candidates = []
    for lag in range(start + 1, max_lag):
        v, prev, nxt = vals.get(lag), vals.get(lag - 1), vals.get(lag + 1)
        if v is None or prev is None or nxt is None:
            continue
        if v > prev and v >= nxt:
            candidates.append(lag)
            if v > 0 and (best_v is None or v > best_v):
                best, best_v = lag, v

    out = {"lag": best,
           "period_s": round(best * step_s, 2) if best else None,
           "acf": round(best_v, 4) if best_v is not None else None,
           "search_started_at_lag": start,
           "local_maxima_lags": candidates,
           "local_maxima_rejected_negative": [l for l in candidates
                                              if (vals.get(l) or 0) <= 0],
           "first_negative_acf_lag": first_neg,
           "first_negative_acf_period_s": round(first_neg * step_s, 2) if first_neg else None}
    if expected_period_s:
        exp_lag = int(round(expected_period_s / step_s))
        out["expected_period_s"] = expected_period_s
        out["expected_lag"] = exp_lag
        out["acf_at_expected"] = (round(vals[exp_lag], 4) if exp_lag in vals else None)
        out["acf_at_half_expected"] = (round(vals[exp_lag // 2], 4)
                                       if exp_lag // 2 in vals else None)
    return out


def run_lengths(flags: list) -> list:
    out, cur = [], 0
    for f in flags:
        if f:
            cur += 1
        elif cur:
            out.append(cur)
            cur = 0
    if cur:
        out.append(cur)
    return out


def describe(x: list, nd=6) -> dict:
    if not x:
        return {}
    s = sorted(x)
    return {
        "n": len(x), "mean": round(statistics.fmean(x), nd),
        "sd": round(statistics.pstdev(x), nd) if len(x) > 1 else 0.0,
        "min": round(s[0], nd), "max": round(s[-1], nd),
        "p05": round(quantile(s, .05), nd), "p25": round(quantile(s, .25), nd),
        "p50": round(quantile(s, .50), nd), "p75": round(quantile(s, .75), nd),
        "p95": round(quantile(s, .95), nd), "p99": round(quantile(s, .99), nd),
    }


def pearson(a: list, b: list):
    n = min(len(a), len(b))
    if n < 3:
        return None
    ma, mb = statistics.fmean(a[:n]), statistics.fmean(b[:n])
    va = sum((a[i] - ma) ** 2 for i in range(n))
    vb = sum((b[i] - mb) ** 2 for i in range(n))
    if va <= 0 or vb <= 0:
        return None
    cov = sum((a[i] - ma) * (b[i] - mb) for i in range(n))
    return cov / math.sqrt(va * vb)


# ------------------------------------------------------------------ per-link

def load_series(run_dir: Path, delta: int, t0: float, warm_end: float):
    """Directed in-window series per link, from the derived table.

    Incomplete bins are excluded: a short bin is a real measurement of a short interval
    but not comparable with the others, and mixing them would bias every statistic
    below.

    SORTED AND CHECKED, not assumed. Everything downstream -- acf(), persistence_mae,
    run_lengths, pearson -- reads consecutive list elements as consecutive time steps.
    The earlier version appended in whatever order the CSV happened to arrive in and
    said nothing about it. derive_run.py does emit bins in index order, so the result
    was correct, but it was correct by coincidence: any reordering, or any bin dropped
    because its utilization was empty, would have silently redefined what "lag 1" meant
    and changed every number in this file without changing a single error message.

    bin_index is carried out with the series so correlations can be aligned on it
    instead of on list position, and a gap is recorded rather than hidden.
    """
    p = run_dir / "derived" / f"link_telemetry_{delta}s.csv"
    if not p.is_file():
        return {}
    rows = read_table(p)
    staged = {}
    for x in rows:
        if x["bin_complete"] != "1":
            continue
        if float(x["bin_start_epoch"]) < warm_end:
            continue
        key = (x["link_id"], x["direction"])
        u = x["pcap_utilization_total"]
        w = x["pcap_utilization_workload"]
        if u in ("", None):
            staged.setdefault(key, {"rows": [], "skipped": 0,
                                    "capacity_bps": int(x["capacity_bps"])})
            staged[key]["skipped"] += 1
            continue
        s = staged.setdefault(key, {"rows": [], "skipped": 0,
                                    "capacity_bps": int(x["capacity_bps"])})
        s["rows"].append((int(x["bin_index"]), float(u),
                          float(w) if w not in ("", None) else 0.0,
                          int(x["pcap_bytes_total"] or 0),
                          float(x["bin_start_epoch"]) - t0))
    out = {}
    for key, s in staged.items():
        rs = sorted(s["rows"], key=lambda y: y[0])
        idx = [y[0] for y in rs]
        out[key] = {
            "bin_index": idx,
            "util": [y[1] for y in rs],
            "util_workload": [y[2] for y in rs],
            "bytes": [y[3] for y in rs],
            "t": [y[4] for y in rs],
            "capacity_bps": s["capacity_bps"],
            # True when the retained bins are consecutive, i.e. when list position IS
            # time. False means lag-k statistics below do not describe k*delta seconds.
            "contiguous": idx == list(range(idx[0], idx[0] + len(idx))) if idx else True,
            "bins_without_utilization": s["skipped"],
        }
    return out


def per_link_stats(series: dict, step_s: float, diurnal_period_s: float) -> dict:
    out = {}
    for (link, direction), d in sorted(series.items()):
        u = d["util"]
        if not u:
            continue
        s = sorted(u)
        rec = describe(u)
        rec["direction"] = direction
        rec["capacity_bps"] = d["capacity_bps"]
        rec["frac_above_0.50"] = round(sum(1 for v in u if v > .50) / len(u), 4)
        rec["frac_above_0.70"] = round(sum(1 for v in u if v > .70) / len(u), 4)
        rec["frac_above_0.90"] = round(sum(1 for v in u if v > .90) / len(u), 4)
        # Lags chosen to straddle the configured period: at a 600 s cycle and 10 s
        # bins, lag 30 is the half-period trough and lag 60 the recurrence peak.
        lags = (1, 2, 3, 5, 10, 20, 30, 45, 60, 90, 120)
        rec["acf"] = {}
        for k in lags:                       # computed once per lag, not twice
            if k >= len(u) - 1:
                continue
            a = acf(u, k)
            rec["acf"][f"lag{k}"] = round(a, 4) if a is not None else None
        # Carried into the report so a reader can see whether "lag k" means k*delta
        # seconds on this series, rather than having to trust that it does.
        rec["bins_contiguous"] = d.get("contiguous", True)
        rec["bins_without_utilization"] = d.get("bins_without_utilization", 0)
        rec["dominant_period"] = dominant_period(
            u, step_s, min_lag=2, max_lag=int(2.5 * diurnal_period_s / step_s) or 10,
            expected_period_s=diurnal_period_s)
        # Persistence is arithmetic on the series, NOT a fitted model: mean absolute
        # one-step change. Reported because the first thing worth knowing about a
        # candidate forecasting dataset is whether the trivial predictor solves it.
        diffs = [abs(u[i] - u[i - 1]) for i in range(1, len(u))]
        rec["persistence_mae"] = round(statistics.fmean(diffs), 6) if diffs else None
        rec["persistence_mae_over_sd"] = (
            round(statistics.fmean(diffs) / statistics.pstdev(u), 4)
            if diffs and len(u) > 1 and statistics.pstdev(u) > 0 else None)
        # Burst / quiet structure, thresholded at the link's own median so the
        # definition does not depend on an arbitrary absolute utilization.
        med = quantile(s, .50)
        hi = run_lengths([v > med for v in u])
        lo = run_lengths([v <= med for v in u])
        rec["above_median_runs"] = describe([float(x) for x in hi], nd=2)
        rec["below_median_runs"] = describe([float(x) for x in lo], nd=2)
        out[f"{link} {direction}"] = rec
    return out


def cross_link(series: dict) -> dict:
    """Pearson correlation between every pair of directed series, aligned on bin index.

    ALIGNMENT IS THE WHOLE DIFFICULTY. The earlier version passed two lists to
    pearson(), which truncates to the shorter and pairs them by POSITION. That is only
    a correlation between two links at the same instants if both series contain the
    same bins; if one link had a bin without a usable utilization, every subsequent
    pair was offset by one bin and the number reported was a correlation between
    different points in time. Nothing would have indicated it. Correlating on the
    shared bin indices makes the alignment a fact about the data instead of an
    assumption about the file.

    Reported, never targeted. Under primary_r2 c1 and c2 carry identical traffic by
    construction, so a correlation near 1.0 between them is a property of the routing
    and says nothing about the workload -- it is listed as structural so it cannot be
    mistaken for a finding.
    """
    keys = [k for k, d in sorted(series.items())
            if len(d["util"]) > 1 and statistics.pstdev(d["util"]) > 0]
    maps = {k: dict(zip(series[k]["bin_index"], series[k]["util"])) for k in keys}
    out, structural, pairs_n = {}, [], {}
    for i, a in enumerate(keys):
        for b in keys[i + 1:]:
            shared = sorted(set(maps[a]) & set(maps[b]))
            if len(shared) < 3:
                continue
            r = pearson([maps[a][i_] for i_ in shared],
                        [maps[b][i_] for i_ in shared])
            if r is None:
                continue
            name = f"{a[0]} {a[1]} ~ {b[0]} {b[1]}"
            out[name] = round(r, 4)
            pairs_n[name] = len(shared)
            if {a[0], b[0]} == {"c1", "c2"}:
                structural.append(name)
    return {"pearson": out, "structurally_identical_pairs": structural,
            "aligned_bins": pairs_n,
            "alignment": "paired on shared bin_index, not on list position",
            "note": "c1 and c2 carry identical traffic under primary_r2; their "
                    "correlation is a routing property, not a workload result"}


# ------------------------------------------------------------------ flow level

def flow_level(run_dir: Path, cfg: dict) -> dict:
    raw = run_dir / "raw"
    gen = json.loads((raw / "generator_stats.json").read_text(encoding="utf-8"))
    sched = json.loads((raw / "workload_schedule.json").read_text(encoding="utf-8"))
    warm = sched["meta"]["warmup_steps"]

    short_recs = []
    for c in (gen.get("tcp_short") or {}).values():
        short_recs += [t for t in (c.get("transfers") or []) if t.get("ok")]
    in_win = [t for t in short_recs if t["t_scheduled_s"] >= warm]
    sizes = [float(t["bytes_sent"]) for t in in_win]
    durs = [float(t["duration_s"]) for t in in_win]
    rates = [float(t["achieved_bps"]) for t in in_win if t.get("achieved_bps")]

    out = {
        "short_tcp": {
            "completed_in_window": len(in_win),
            "size_bytes": describe(sizes, nd=1),
            "duration_s": describe(durs, nd=4),
            "achieved_bps": describe(rates, nd=1),
        },
        "long_tcp": {k: {"target_bps": f.get("target_bps"),
                         "achieved_bps": f.get("achieved_bps"),
                         "fidelity": f.get("fidelity"),
                         "send_stalls": f.get("send_stalls")}
                     for k, f in (gen.get("tcp_long") or {}).items()},
        "udp_streams": {k: {"layer": s.get("layer"),
                            "intended_packets": s.get("intended_packets"),
                            "actual_packets_sent": s.get("actual_packets_sent"),
                            "fidelity": s.get("fidelity")}
                        for k, s in (gen.get("udp_streams") or {}).items()},
    }
    return out


def protocol_mix(run_dir: Path, cfg: dict, t0: float, t1: float, warm_end: float) -> dict:
    """TCP vs UDP vs control, counted from the capture on each loaded core link.

    Measured from ground truth rather than inferred from the generators: the
    generators know what they sent, the capture knows what crossed the link, and for
    a protocol MIX the second is the quantity of interest.
    """
    raw = run_dir / "raw"
    wp = derive.workload_ports(cfg)
    dirs = {d["link_id"]: d for d in derive.directed_interfaces(cfg)
            if d["direction"] == LOADED_DIR.get(d["link_id"])}
    out = {}
    for link in ("c1", "c2", "c3", "c4"):
        d = dirs.get(link)
        if not d:
            continue
        pcap = raw / "pcap" / f"{d['egress_iface']}.pcap"
        if not pcap.is_file():
            continue
        own = derive.learn_mac_bindings(pcap).get(d["egress_ip"])
        if not own:
            continue
        kinds, kb = Counter(), Counter()
        for ts, orig, pkt in iter_packets(pcap):
            if ts < warm_end or ts >= t1:
                continue
            if len(pkt) < 12 or derive._mac(pkt[6:12]) != own:
                continue
            _lab, kind = derive.classify_workload(pkt, wp)
            kinds[kind] += 1
            kb[kind] += orig
        tot_p, tot_b = sum(kinds.values()), sum(kb.values())
        out[link] = {
            "packets_total": tot_p, "bytes_total": tot_b,
            "by_kind_packets": dict(kinds.most_common()),
            "by_kind_bytes": dict(kb.most_common()),
            "tcp_byte_frac": round(sum(v for k, v in kb.items()
                                       if k.startswith("tcp")) / tot_b, 4) if tot_b else None,
            "udp_byte_frac": round(sum(v for k, v in kb.items()
                                       if k.startswith("udp")) / tot_b, 4) if tot_b else None,
            "control_byte_frac": round(sum(v for k, v in kb.items()
                                           if k in ("icmp", "arp")) / tot_b, 6) if tot_b else None,
            # tcp + udp + control need not sum to 1: a frame that is not IPv4, is a
            # later IP fragment, or carries some other IP protocol lands in none of
            # them. Reported so the residual is visible rather than inferred from
            # three fractions that quietly fail to add up.
            "other_byte_frac": round(sum(v for k, v in kb.items()
                                         if not k.startswith(("tcp", "udp"))
                                         and k not in ("icmp", "arp")) / tot_b, 6)
            if tot_b else None,
        }
    return out


# ------------------------------------------------------------------ main

def analyze(run_dir: Path, deltas=(10, 1)) -> dict:
    run_dir = Path(run_dir)
    raw = run_dir / "raw"
    cfg = yaml.safe_load((run_dir / "manifest.yaml").read_text(encoding="utf-8"))
    win = json.loads((raw / "measurement_window.json").read_text(encoding="utf-8"))
    sched = json.loads((raw / "workload_schedule.json").read_text(encoding="utf-8"))
    t0, t1 = win["window_open_epoch"], win["window_close_epoch"]
    warm_end = t0                      # window already starts after warm-up
    period = float(((cfg.get("workload") or {}).get("diurnal") or {}).get("period_s", 600))

    report = {
        "run_id": cfg["run"]["id"],
        "workload_version": (cfg.get("workload") or {}).get("version"),
        "master_seed": sched["meta"]["master_seed"],
        "sub_seeds": sched["meta"]["sub_seeds"],
        "window": {"open_epoch": t0, "close_epoch": t1,
                   "duration_s": win["window_duration_s"],
                   "clock_skew_s": win.get("clock_skew_s")},
        "diurnal_config": {"period_s": period,
                           "cycles_in_window": round(win["window_duration_s"] / period, 3)},
        "event": sched.get("event"),
        "per_link": {}, "cross_link": {}, "temporal": {},
    }

    for delta in deltas:
        series = load_series(run_dir, delta, t0, warm_end)
        if not series:
            continue
        report["per_link"][f"dt{delta}s"] = per_link_stats(series, float(delta), period)
        report["cross_link"][f"dt{delta}s"] = cross_link(series)

    report["flow_level"] = flow_level(run_dir, cfg)
    report["protocol_mix"] = protocol_mix(run_dir, cfg, t0, t1, warm_end)
    return report


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True)
    ap.add_argument("--deltas", default="10,1")
    a = ap.parse_args()
    run_dir = Path(a.run)
    deltas = tuple(int(x) for x in a.deltas.split(","))
    rep = analyze(run_dir, deltas)

    out_dir = run_dir / "analysis"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "workload_summary.json").write_text(json.dumps(rep, indent=2),
                                                   encoding="utf-8")
    # Flat CSV of the per-link table, for reading without a JSON viewer.
    cols = ["delta_s", "link", "direction", "n", "mean", "sd", "min", "p05", "p50",
            "p95", "max", "frac_above_0.50", "frac_above_0.70", "frac_above_0.90",
            "acf_lag1", "acf_lag3", "acf_lag10", "dominant_period_s",
            "persistence_mae", "persistence_mae_over_sd"]
    rows = []
    for dkey, table in rep["per_link"].items():
        for name, r in table.items():
            link, direction = name.split(" ", 1)
            rows.append({"delta_s": dkey.replace("dt", "").replace("s", ""),
                         "link": link, "direction": direction,
                         "n": r["n"], "mean": r["mean"], "sd": r["sd"],
                         "min": r["min"], "p05": r["p05"], "p50": r["p50"],
                         "p95": r["p95"], "max": r["max"],
                         "frac_above_0.50": r["frac_above_0.50"],
                         "frac_above_0.70": r["frac_above_0.70"],
                         "frac_above_0.90": r["frac_above_0.90"],
                         # .get, because the acf dict only contains lags shorter
                         # than the series; a short run used to raise KeyError here.
                         "acf_lag1": r["acf"].get("lag1"),
                         "acf_lag3": r["acf"].get("lag3"),
                         "acf_lag10": r["acf"].get("lag10"),
                         "dominant_period_s": r["dominant_period"]["period_s"],
                         "persistence_mae": r["persistence_mae"],
                         "persistence_mae_over_sd": r["persistence_mae_over_sd"]})
    write_table(out_dir / "workload_summary", cols, rows)
    print(json.dumps({k: v for k, v in rep.items()
                      if k in ("run_id", "workload_version", "master_seed",
                               "window", "diurnal_config", "event")}, indent=2))
    print(f"\nwrote {out_dir/'workload_summary.json'} and .csv")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
