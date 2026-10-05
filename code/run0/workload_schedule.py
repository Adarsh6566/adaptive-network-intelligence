"""Deterministic workload schedule: config + master seed -> explicit intended demand.

A pure function. No I/O, no sockets, no clock. Given the same config and seed it
returns the same schedule, which is what makes the workload reproducible even though
the resulting packet timings are not.

WHY PRECOMPUTE. The alternative is senders that draw randomly as they run. That works
but gives up the project's central property: intended demand must be a RECORDED INPUT,
independent of anything measured, so that a measured rate can be compared against
something that was not derived from it. Computing the whole schedule up front means
the artifact contains the demand curve itself, per layer, per second -- and a sender
is then a dumb replayer rather than a second source of randomness.

WHAT IS REPRODUCIBLE: the schedule, exactly. WHAT IS NOT: the packet stream. TCP
decides its own timing, the kernel schedules when it schedules, and veth queues
behave as they behave. See seeds.py.
"""

import math

import seeds as seeds_mod


# --------------------------------------------------------------------- distributions

def _pareto(rng, alpha: float, scale_s: float, max_s: float) -> float:
    """Truncated Pareto. x = x_m / U^(1/alpha), resampled past the cap.

    Truncation is not cosmetic: with alpha < 2 the variance is infinite, so an
    untruncated draw can exceed the whole run length and turn one source into a
    constant. The cap is recorded in the config and in the schedule summary.
    """
    for _ in range(100):
        x = scale_s / (rng.random() ** (1.0 / alpha))
        if x <= max_s:
            return x
    return max_s


def _exponential(rng, mean_s: float) -> float:
    return -mean_s * math.log(1.0 - rng.random())


def _lognormal(rng, median: float, sigma: float, lo: float, hi: float) -> float:
    """median * exp(sigma * Z). Parameterised by MEDIAN rather than mu because the
    median is the number a reader can sanity-check against a file-size intuition."""
    for _ in range(100):
        x = median * math.exp(sigma * rng.gauss(0.0, 1.0))
        if lo <= x <= hi:
            return x
    return min(max(median, lo), hi)


def _truncated_gauss(rng, sigma: float, k: float = 3.0) -> float:
    for _ in range(100):
        z = rng.gauss(0.0, sigma)
        if abs(z) <= k * sigma:
            return z
    return 0.0


# --------------------------------------------------------------------- layer B

def diurnal_series(wl: dict, n_steps: int, master_seed: int) -> list:
    """Per-step demand multiplier. Sinusoid + second harmonic + bounded noise.

    Not a pure sinusoid on purpose. A clean sine is recoverable to machine precision
    once a model guesses the period, which would make a seasonal baseline look
    unbeatable for a reason that has nothing to do with network behaviour. The second
    harmonic breaks the symmetry; the noise leaves residual uncertainty that no
    amount of period-fitting removes.
    """
    d = (wl.get("diurnal") or {})
    if not d.get("enabled"):
        return [1.0] * n_steps
    rng = seeds_mod.rng_for(master_seed, "diurnal")
    period = float(d["period_s"])
    phase = float(d.get("phase_offset_s", 0.0))
    mean = float(d.get("mean", 1.0))
    amp = float(d.get("amplitude", 0.0))
    a2 = float(d.get("harmonic2_amplitude", 0.0))
    p2 = float(d.get("harmonic2_phase", 0.0))
    sigma = float(d.get("noise_sigma", 0.0))
    lo, hi = d.get("clamp", [0.0, 10.0])

    out = []
    for i in range(n_steps):
        t = i + phase
        base = (mean
                + amp * math.sin(2.0 * math.pi * t / period)
                + a2 * math.sin(4.0 * math.pi * t / period + p2))
        val = base * (1.0 + _truncated_gauss(rng, sigma)) if sigma > 0 else base
        out.append(min(max(val, float(lo)), float(hi)))
    return out


# --------------------------------------------------------------------- layer C

def _onoff_timeline(rng, wl_burst: dict, n_steps: int) -> list:
    """0/1 per step for one ON/OFF source.

    Starts in a seeded phase rather than always ON, so three sources do not switch
    on together at t=0 and create an artificial synchronised burst at the start of
    every run.
    """
    on_cfg = wl_burst["on_duration"]
    off_cfg = wl_burst["off_duration"]
    state = rng.random() < 0.5
    remaining = (_pareto(rng, on_cfg["alpha"], on_cfg["scale_s"], on_cfg["max_s"])
                 if state else _exponential(rng, off_cfg["mean_s"]))
    remaining *= rng.random()                      # start mid-period
    out = []
    for _ in range(n_steps):
        out.append(1 if state else 0)
        remaining -= 1.0
        while remaining <= 0.0:
            state = not state
            dur = (_pareto(rng, on_cfg["alpha"], on_cfg["scale_s"], on_cfg["max_s"])
                   if state else _exponential(rng, off_cfg["mean_s"]))
            remaining += max(dur, 1e-9)
    return out


# --------------------------------------------------------------------- build

def build(cfg: dict) -> dict:
    """Return the full schedule. Keys: udp_streams, tcp_short, tcp_long, diurnal,
    event, meta.

    ONE-SECOND STEPS ARE A HARD ASSUMPTION, not a parameter. `workload.step_s` is
    recorded in meta and used by the UDP replayer's pacing, but the schedule itself
    treats the step INDEX as seconds in five places: the diurnal argument (t = i),
    the ON/OFF countdown (remaining -= 1.0), the arrival-process horizon (t >= n),
    the event step index, and the offered-bps denominator. A value other than 1.0
    would leave the recorded step_s describing something the schedule does not do --
    the diurnal period would be wrong by that factor while the artifact still claimed
    the configured period. Refused here rather than half-honoured.
    """
    wl = cfg.get("workload") or {}
    if not wl:
        return {}
    step_s = float(wl.get("step_s", 1.0))
    if abs(step_s - 1.0) > 1e-9:
        raise ValueError(
            f"workload.step_s = {step_s}; only 1.0 is implemented. The schedule "
            f"generator and the per-second replayers both assume one-second steps, "
            f"so any other value would be recorded in the artifact but not applied.")
    master = int(cfg["run"]["seed"])
    warm = int(cfg["run"].get("warmup_s", 0))
    dur = int(cfg["run"]["duration_s"])
    n = warm + dur

    host_ip = {al["host"]["node"]: al["host"]["ip"].split("/")[0]
               for al in cfg["access_links"]}

    diurnal = diurnal_series(wl, n, master)

    # ---- the one workload event: a demand multiplier from a given step onward ----
    ev_scale = [1.0] * n
    ev_meta = None
    for spec in ((cfg.get("events") or {}).get("schedule") or []):
        if spec.get("action") != "workload_intensity_change":
            continue
        step = warm + int(float(spec["at_s"]))
        ev_meta = {"at_s_after_window_open": float(spec["at_s"]),
                   "step_index": step, "scale": float(spec["scale"]),
                   "layers": list(spec.get("layers") or [])}
        for i in range(step, n):
            ev_scale[i] = float(spec["scale"])

    def _mult(layer_name, i, apply_diurnal):
        m = diurnal[i] if apply_diurnal else 1.0
        if ev_meta and layer_name in ev_meta["layers"]:
            m *= ev_scale[i]
        return m

    udp_streams = []

    # ---------------------------------------------------------- layer A background
    bg = wl.get("background") or {}
    if bg.get("enabled"):
        rng = seeds_mod.rng_for(master, "background")
        jitter = float(bg.get("jitter_frac", 0.0))
        for k, p in enumerate(bg["pairs"]):
            pps = []
            for i in range(n):
                j = (1.0 + rng.uniform(-jitter, jitter)) if jitter else 1.0
                pps.append(max(0.0, p["pps"] * _mult("background", i, bg.get("apply_diurnal")) * j))
            udp_streams.append({
                "id": f"bg{k+1}", "layer": "background",
                "src": p["src"], "dst": p["dst"],
                "src_ip": host_ip[p["src"]], "dst_ip": host_ip[p["dst"]],
                "src_port": p["src_port"], "dst_port": p["dst_port"],
                "payload_bytes": int(bg["payload_bytes"]),
                "pps_by_step": [round(x, 4) for x in pps],
                "seed": seeds_mod.stream_seed(master, "background", k),
            })

    # -------------------------------------------------------------- layer C bursts
    bu = wl.get("burst") or {}
    if bu.get("enabled"):
        for k, s in enumerate(bu["sources"]):
            rng = __import__("random").Random(seeds_mod.stream_seed(master, "burst", k))
            onoff = _onoff_timeline(rng, bu, n)
            pps = [s["on_pps"] * onoff[i] * _mult("burst", i, bu.get("apply_diurnal"))
                   for i in range(n)]
            udp_streams.append({
                "id": f"burst{k+1}", "layer": "burst",
                "src": s["src"], "dst": s["dst"],
                "src_ip": host_ip[s["src"]], "dst_ip": host_ip[s["dst"]],
                "src_port": s["src_port"], "dst_port": s["dst_port"],
                "payload_bytes": int(bu["payload_bytes"]),
                "pps_by_step": [round(x, 4) for x in pps],
                "onoff_by_step": onoff,
                "seed": seeds_mod.stream_seed(master, "burst", k),
            })

    # ------------------------------------------------------ layer F controlled UDP
    uc = wl.get("udp_controlled") or {}
    if uc.get("enabled"):
        for k, f in enumerate(uc["flows"]):
            pps = [f["pps"] * _mult("udp_controlled", i, uc.get("apply_diurnal"))
                   for i in range(n)]
            udp_streams.append({
                "id": f"udp{k+1}", "layer": "udp_controlled",
                "src": f["src"], "dst": f["dst"],
                "src_ip": host_ip[f["src"]], "dst_ip": host_ip[f["dst"]],
                "src_port": f["src_port"], "dst_port": f["dst_port"],
                "payload_bytes": int(f["payload_bytes"]),
                "pps_by_step": [round(x, 4) for x in pps],
                "seed": seeds_mod.stream_seed(master, "udp", k),
            })

    # ------------------------------------------------------- layer D short TCP
    tcp_short = []
    st = wl.get("short_tcp") or {}
    if st.get("enabled"):
        rng = seeds_mod.rng_for(master, "short_tcp")
        pairs = st["pairs"]
        weights = [p.get("weight", 1) for p in pairs]
        total_w = float(sum(weights))
        size = st["size_bytes"]
        base_port = int(st["server_port_base"])
        # Poisson process = exponential inter-arrival times. Arrivals are generated
        # over the WHOLE run including warm-up: warm-up traffic is real traffic.
        t, idx = 0.0, 0
        rate = float(st["arrival"]["rate_per_s"])
        while True:
            t += _exponential(rng, 1.0 / rate)
            if t >= n:
                break
            u = rng.random() * total_w
            acc, pick = 0.0, 0
            for pi, w in enumerate(weights):
                acc += w
                if u <= acc:
                    pick = pi
                    break
            p = pairs[pick]
            nbytes = int(_lognormal(rng, float(size["median"]), float(size["sigma"]),
                                    float(size["min"]), float(size["max"])))
            tcp_short.append({
                "index": idx, "t_start_s": round(t, 4),
                "src": p["src"], "dst": p["dst"],
                "dst_ip": host_ip[p["dst"]],
                "server_port": base_port + pick,
                "bytes": nbytes,
                "in_window": t >= warm,
            })
            idx += 1

    # -------------------------------------------------------- layer E long TCP
    tcp_long = []
    lt = wl.get("long_tcp") or {}
    if lt.get("enabled"):
        rng = seeds_mod.rng_for(master, "long_tcp")
        jlo, jhi = lt.get("start_jitter_s", [0, 0])
        for k, f in enumerate(lt["flows"]):
            tcp_long.append({
                "id": f"long{k+1}", "src": f["src"], "dst": f["dst"],
                "dst_ip": host_ip[f["dst"]],
                "server_port": int(f["server_port"]),
                "target_bps": float(f["target_mbps"]) * 1_000_000.0,
                "t_start_s": round(rng.uniform(float(jlo), float(jhi)), 3),
                "duration_s": None,          # filled by the runner: runs to traffic end
                "seed": seeds_mod.stream_seed(master, "long_tcp", k),
            })

    return {
        "meta": {
            "workload_version": wl.get("version"),
            "master_seed": master,
            "sub_seeds": seeds_mod.all_sub_seeds(master),
            "step_s": float(wl.get("step_s", 1.0)),
            "n_steps": n,
            "warmup_steps": warm,
            "duration_steps": dur,
        },
        "diurnal": [round(x, 6) for x in diurnal],
        "event": ev_meta,
        "udp_streams": udp_streams,
        "tcp_short": tcp_short,
        "tcp_long": tcp_long,
    }


def _q(sorted_x: list, q: float):
    """Same index rule as analyze_workload.quantile().

    Deliberately shared-by-duplication: the schedule summary and the measured
    analysis report percentiles side by side in the write-up, and two different
    index conventions in one project make those columns quietly non-comparable.
    The previous rule here was sorted_x[int(0.95 * n) - 1], which also returns the
    MAXIMUM for a single-element list.
    """
    if not sorted_x:
        return None
    i = min(len(sorted_x) - 1, max(0, int(round(q * (len(sorted_x) - 1)))))
    return sorted_x[i]


def summarise(sched: dict) -> dict:
    """Intended-demand summary, computed from the schedule alone.

    Deliberately separate from anything measured: this is what we ASKED for. Any
    difference between this and the derived telemetry is a result, and it cannot be a
    result if both sides come from the same place.
    """
    if not sched:
        return {}
    warm = sched["meta"]["warmup_steps"]
    out = {"udp_layers": {}, "n_steps": sched["meta"]["n_steps"]}
    for s in sched["udp_streams"]:
        win = s["pps_by_step"][warm:]
        wire = s["payload_bytes"] + 8 + 20 + 14
        layer = out["udp_layers"].setdefault(s["layer"], {
            "streams": 0, "mean_pps_in_window": 0.0, "mean_wire_bps_in_window": 0.0,
            "peak_pps": 0.0})
        layer["streams"] += 1
        layer["mean_pps_in_window"] += sum(win) / max(1, len(win))
        layer["mean_wire_bps_in_window"] += (sum(win) / max(1, len(win))) * wire * 8
        layer["peak_pps"] = max(layer["peak_pps"], max(win) if win else 0.0)
    for v in out["udp_layers"].values():
        v["mean_pps_in_window"] = round(v["mean_pps_in_window"], 2)
        v["mean_wire_bps_in_window"] = round(v["mean_wire_bps_in_window"], 1)
        v["peak_pps"] = round(v["peak_pps"], 2)

    short = [x for x in sched["tcp_short"] if x["in_window"]]
    sizes = sorted(x["bytes"] for x in short)
    dur = max(1, sched["meta"]["duration_steps"])
    # APP vs WIRE. The UDP layers above report wire bps; a transfer size is
    # application bytes. Reporting both under one "offered_bps" name put two
    # different quantities in one dict and made the layers look comparable when they
    # were not -- the TCP figure omitted ~3.7% of segment headers plus the entire
    # handshake, and omitted the reverse-direction ACKs completely.
    #
    # The wire figure is an ESTIMATE and is named as one: full-MSS segmentation,
    # 54 B of Ethernet+IP+TCP per segment, and 2 extra segments per connection for
    # the handshake and FIN on the client->server direction. Pure ACKs travel the
    # other way and are not counted here.
    mss, seg_overhead = 1460, 54
    wire_est = sum(n + seg_overhead * ((n + mss - 1) // mss + 2) for n in sizes)
    out["short_tcp"] = {
        "scheduled_total": len(sched["tcp_short"]),
        "scheduled_in_window": len(short),
        "bytes_total_in_window": sum(sizes),
        "size_median": _q(sizes, 0.50),
        "size_p95": _q(sizes, 0.95),
        "size_max": sizes[-1] if sizes else None,
        "mean_offered_app_bps_in_window": round(sum(sizes) * 8 / dur, 1),
        "mean_offered_wire_bps_in_window_estimated": round(wire_est * 8 / dur, 1),
        "wire_estimate_note": (f"forward direction only; assumes MSS {mss} B, "
                              f"{seg_overhead} B/segment, +2 segments per connection"),
    }
    out["long_tcp"] = {
        "flows": len(sched["tcp_long"]),
        # Application pacing target. What reaches the wire is this plus TCP/IP/Ethernet
        # headers (~3.7% at full MSS), and TCP may not achieve it at all.
        "target_app_bps_total": sum(f["target_bps"] for f in sched["tcp_long"]),
        "target_bps_total": sum(f["target_bps"] for f in sched["tcp_long"]),
    }
    d = sched["diurnal"][warm:]
    out["diurnal"] = {"min": min(d), "max": max(d),
                      "mean": round(sum(d) / len(d), 6)} if d else {}
    return out
