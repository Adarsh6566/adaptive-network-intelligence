"""Tests for the acceptance gates and the validators that use them (Milestone 2).

Run:  python3 code/run0/test_validation.py

Each validator test copies a committed Run 0 artifact to a temporary directory, breaks
exactly one thing, and requires the validator to notice -- and to say WHY, as a FAIL or
an UNAVAILABLE, rather than crash or pass. The committed artifact is never written.
Deterministic, no network, no Mininet, a few seconds.
"""

import csv
import hashlib
import json
import shutil
import struct
import sys
import tempfile
import tracemalloc
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "prediction"))

import env_record                                                  # noqa: E402
import gates                                                       # noqa: E402
import manifest as manifest_mod                                    # noqa: E402
import pcap_reader                                                 # noqa: E402
import validate                                                   # noqa: E402
import validate_run1                                               # noqa: E402
import validate_workload                                           # noqa: E402
from test_prediction import Result as TestResult                   # noqa: E402

REPO = HERE.parent.parent
FIXTURE = REPO / "experiments/runs/run0_smoke_20260925T063830Z"
LIVE = "no residual Mininet state after cleanup"      # reads the live host, not the artifact


def _checks(res):
    return {c["name"]: c for c in res.checks}


def _find(res, prefix):
    return next((c for c in res.checks if c["name"].startswith(prefix)), None)


def _copy_fixture(tmp: Path) -> Path:
    dst = tmp / FIXTURE.name
    shutil.copytree(FIXTURE, dst)
    return dst


def _cpu_csv(raw: Path, start: datetime, values, spacing_s=1.0, times=None):
    """times: explicit offsets in seconds; otherwise i * spacing_s."""
    d = raw / "host_metrics"
    d.mkdir(parents=True, exist_ok=True)
    times = times if times is not None else [i * spacing_s for i in range(len(values))]
    with open(d / "host_metrics.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["t_run_s", "t_wall_utc", "cpu_percent"])
        w.writeheader()
        for off, v in zip(times, values):
            w.writerow({"t_run_s": off,
                        "t_wall_utc": (start + timedelta(seconds=off)).isoformat(),
                        "cpu_percent": v})


def _rewrite_pcap(src: Path, dst: Path, edit):
    """Copy a pcap record by record, letting edit(index, frame, orig) change orig_len."""
    data = src.read_bytes()
    out, off, i = bytearray(data[:24]), 24, 0
    while off + 16 <= len(data):
        ts_s, ts_frac, incl, orig = struct.unpack("<IIII", data[off:off + 16])
        frame = data[off + 16:off + 16 + incl]
        orig = edit(i, frame, orig)
        out += struct.pack("<IIII", ts_s, ts_frac, incl, orig) + frame
        off += 16 + incl
        i += 1
    dst.write_bytes(bytes(out))


def test_result(t):
    r = validate.Result()
    t.add("an empty result is not a pass", not r.passed, "no checks -> no verdict")
    r.add("a", True)
    r.add("b", True, status="unavailable")
    r.add("c", False)
    t.add("unavailable counts as a failure", not r.passed and not _checks(r)["b"]["ok"],
          _checks(r)["b"])
    t.add("check totals are exact", r.counts() == {"pass": 1, "fail": 1, "unavailable": 1}
          and "3 checks: 1 pass, 1 fail, 1 unavailable" in r.render(), r.counts())


def test_drops(t):
    def run(stats):
        r = validate.Result()
        gates.capture_drops(r, [{"iface": "x", "stats": stats}], 0.1)
        return r.checks[0]
    ok = run({"packets_dropped_by_kernel": 0, "packets_captured": 1000})
    bad = run({"packets_dropped_by_kernel": 2, "packets_captured": 998})
    edge = run({"packets_dropped_by_kernel": 1, "packets_captured": 999})
    none = run({"packets_captured": 1000})
    zero_unk = run({"packets_dropped_by_kernel": 0, "packets_captured": None})
    some_unk = run({"packets_dropped_by_kernel": 3, "packets_captured": None})
    t.add("zero drops pass", ok["status"] == "pass", ok["detail"])
    t.add("0 drops with an unparsed captured-count is still 0%",
          zero_unk["status"] == "pass", zero_unk["detail"])
    t.add("non-zero drops with no denominator are UNAVAILABLE",
          some_unk["status"] == "unavailable", some_unk["detail"])
    t.add("0.2% drops fail a 0.1% gate", bad["status"] == "fail", bad["detail"])
    t.add("exactly 0.1% passes (gate is <=)", edge["status"] == "pass", edge["detail"])
    t.add("a missing drop statistic is UNAVAILABLE, not zero",
          none["status"] == "unavailable", none["detail"])


def test_cpu(t, tmp: Path):
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    w0, w1 = start.timestamp() + 5, start.timestamp() + 40

    def run(values, w=(w0, w1)):
        raw = tmp / f"cpu_{len(list(tmp.iterdir()))}"
        _cpu_csv(raw, start, values)
        r = validate.Result()
        gates.host_cpu(r, raw, *w)
        return _find(r, "host CPU below"), _find(r, "host CPU not sustained")

    base = [20.0] * 50
    nine = base[:10] + [80.0] * 9 + base[19:]
    ten = base[:10] + [80.0] * 10 + base[20:]
    pre = [80.0] * 4 + base[4:]                       # high, but before the window opens
    spike = base[:30] + [95.0] + base[31:]
    p, s = run(nine)
    t.add("9 s above 70% is not sustained", s["status"] == "pass", s["detail"])
    p, s = run(ten)
    t.add("10 s above 70% inside the window fails", s["status"] == "fail", s["detail"])
    p, s = run(pre)
    t.add("high CPU outside the measurement window is not counted as sustained",
          s["status"] == "pass", s["detail"])
    p, s = run(spike)
    t.add("one sample above 90% fails the peak gate", p["status"] == "fail", p["detail"])
    r = validate.Result()
    gates.host_cpu(r, tmp / "nowhere", w0, w1)
    t.add("missing host-metrics table makes both CPU gates UNAVAILABLE",
          [c["status"] for c in r.checks] == ["unavailable", "unavailable"],
          [c["detail"] for c in r.checks])

    # Sustained is TIME above 70 %, not a sample count (review finding, 2026-10-27).
    wide = (start.timestamp(), start.timestamp() + 1000)

    def run_t(times, values):
        raw = tmp / f"cpu_{len(list(tmp.iterdir()))}"
        _cpu_csv(raw, start, values, times=times)
        r = validate.Result()
        gates.host_cpu(r, raw, *wide)
        return _find(r, "host CPU not sustained"), r

    # Sampler stalled under load: one sample reports 80 % over the 15 s since the last.
    times = [float(i) for i in range(20)] + [34.0] + [35.0 + i for i in range(10)]
    values = [20.0] * 20 + [80.0] + [20.0] * 10
    s, _ = run_t(times, values)
    t.add("a single sample covering a 15 s stall at 80% fails", s["status"] == "fail",
          s["detail"])
    # Uneven spacing: 0.1 s sampling, then 30 s of 1 s samples at 80 %.
    fast = [i * 0.1 for i in range(200)]
    slow = [20.0 + i for i in range(1, 31)]
    s, _ = run_t(fast + slow, [20.0] * 200 + [80.0] * 30)
    t.add("30 s at 80% fails even when the rest of the run is sampled faster",
          s["status"] == "fail", s["detail"])
    # Exactly 10.0 s at 70.1 % in 0.1 s steps: float noise must not let it pass.
    ts = [i * 0.1 for i in range(150)]
    vals = [20.0] * 20 + [70.1] * 100 + [20.0] * 30
    s, _ = run_t(ts, vals)
    t.add("exactly 10.0 s above 70% at 0.1 s spacing fails (gate is >= 10 s)",
          s["status"] == "fail", s["detail"])
    s, _ = run_t(ts, [20.0] * 20 + [70.1] * 99 + [20.0] * 31)
    t.add("9.9 s above 70% at 0.1 s spacing passes", s["status"] == "pass", s["detail"])
    s, _ = run_t(ts, [20.0] * 20 + [70.0] * 120 + [20.0] * 10)
    t.add("exactly 70.0% is not above 70%", s["status"] == "pass", s["detail"])
    # Duplicate or backwards timestamps: no duration, reported as UNAVAILABLE, no crash.
    s, r = run_t([0.0, 1.0, 1.0, 2.0, 3.0], [20.0] * 5)
    t.add("a non-increasing timestamp makes the sustained gate UNAVAILABLE, not a crash",
          s["status"] == "unavailable" and len(r.checks) == 2, s["detail"])


def test_manifest(t, tmp: Path):
    cur = tmp / "man_current"
    manifest_mod.write({"run": {"id": "x"}, "n": 1}, cur)
    r = validate.Result()
    gates.manifest_integrity(r, cur)
    t.add("current-generation checksum verifies", r.checks[0]["status"] == "pass",
          r.checks[0]["detail"])
    with open(cur / "manifest.yaml", "a", encoding="utf-8") as fh:
        fh.write("# edited\n")
    r = validate.Result()
    gates.manifest_integrity(r, cur)
    t.add("a one-line edit to manifest.yaml fails verification",
          r.checks[0]["status"] == "fail", r.checks[0]["detail"])

    leg = tmp / "man_legacy"
    leg.mkdir()
    m = {"run": {"id": "y"}, "n": 2}
    (leg / "manifest.yaml").write_text("n: 2\nrun:\n  id: y\n", encoding="utf-8")
    canon = json.dumps(m, sort_keys=True, separators=(",", ":"), default=str)
    (leg / "manifest.sha256").write_text(
        hashlib.sha256(canon.encode()).hexdigest() + "  manifest.yaml\n", encoding="utf-8")
    r = validate.Result()
    gates.manifest_integrity(r, leg)
    t.add("legacy canonical-JSON digest is reproduced, not reported as tampering",
          r.checks[0]["status"] == "pass" and "legacy" in r.checks[0]["detail"],
          r.checks[0]["detail"])
    r = validate.Result()
    gates.manifest_integrity(r, tmp / "absent")
    t.add("missing manifest is UNAVAILABLE", r.checks[0]["status"] == "unavailable",
          r.checks[0]["detail"])


def test_guards(t, tmp: Path):
    r = validate.Result()
    gates.run_guarded(r, lambda r_: (_ for _ in ()).throw(KeyError("window_open_epoch")))
    c = r.checks[-1]
    t.add("an exception inside a validator becomes an explicit UNAVAILABLE check",
          c["status"] == "unavailable" and "KeyError" in c["detail"], c["detail"])
    empty = tmp / "empty_run"
    empty.mkdir()
    for mod in (validate_run1, validate_workload):
        res = mod.validate(empty)
        t.add(f"{mod.__name__} on an empty directory reports missing inputs, no crash",
              not res.passed and res.checks[0]["status"] == "unavailable"
              and "missing" in res.checks[0]["detail"], res.checks[0]["detail"][:120])


def _tree_digest(root: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(root.rglob("*")):
        if p.is_file():
            h.update(str(p.relative_to(root)).encode() + b"\0" + p.read_bytes())
    return h.hexdigest()


def test_run0_fixture(t, tmp: Path):
    before = _tree_digest(FIXTURE)
    run = _copy_fixture(tmp / "ok")
    res = validate.validate(run)
    bad = [c for c in res.checks if not c["ok"] and c["name"] != LIVE]
    t.add("committed Run 0 artifact passes every artifact check", not bad,
          f"{len(res.checks)} checks; failing: {[(c['name'], c['detail'][:100]) for c in bad]}")
    t.add("sender == sink is enforced on the success fixture",
          _checks(res).get("sink received every packet the sender sent", {}).get("ok"),
          _checks(res).get("sink received every packet the sender sent"))

    def mutated(tag, fn):
        d = _copy_fixture(tmp / tag)
        fn(d)
        return validate.validate(d)

    def gen_loss(d):
        p = d / "raw/generator_stats.json"
        g = json.loads(p.read_text())
        g["sink"]["packets_received"] -= 1
        p.write_text(json.dumps(g))
    c = _checks(mutated("loss", gen_loss))["sink received every packet the sender sent"]
    t.add("one lost packet fails sender == sink", c["status"] == "fail", c["detail"])

    def no_drops(d):
        p = d / "raw/capture_stats.json"
        cs = json.loads(p.read_text())
        cs[0]["stats"].pop("packets_dropped_by_kernel", None)
        p.write_text(json.dumps(cs))
    c = _find(mutated("nodrops", no_drops), "capture drop rate")
    t.add("missing tcpdump drop count fails as UNAVAILABLE", c["status"] == "unavailable",
          c["detail"])

    def early(d):
        p = d / "raw/capture_stats.json"
        cs = json.loads(p.read_text())
        cs[1]["stop_method"], cs[1]["exit_status"] = "already-exited", 0
        p.write_text(json.dumps(cs))
    c = _checks(mutated("early", early))["tcpdump: none terminated unexpectedly"]
    t.add("a tcpdump that exited 0 before teardown is an early exit", c["status"] == "fail",
          c["detail"])

    def corrupt(d):
        p = d / "raw/pcap/s1-eth1.pcap"
        b = bytearray(p.read_bytes())
        b[:4] = b"\x00\x00\x00\x00"
        p.write_bytes(bytes(b))
    res = mutated("corrupt", corrupt)
    c = _checks(res)["pcap parse ok"]
    t.add("a corrupted pcap header fails parsing and the validator still completes",
          c["status"] == "fail" and "bad magic" in c["detail"]
          and _checks(res)["validator ran to completion"]["ok"], c["detail"][:140])

    def wrong_size(d):
        p = d / "raw/pcap/h2-eth0.pcap"
        hit = []

        def edit(_i, frame, orig):
            # first UDP frame to the flow's port (Ethernet 14 + IPv4 20, dst port at 36)
            if not hit and len(frame) >= 38 and int.from_bytes(frame[36:38], "big") == 5001:
                hit.append(orig)
                return orig + 1
            return orig
        _rewrite_pcap(p, p, edit)
    c = _find(mutated("size", wrong_size), "flow packets are exactly")
    t.add("one flow packet of the wrong size on one interface fails the size gate",
          c["status"] == "fail", c["detail"][:160])

    def bad_events(d):
        with open(d / "raw/events.jsonl", "a", encoding="utf-8") as fh:
            fh.write("{not json\n")
    c = _checks(mutated("events", bad_events))["validator ran to completion"]
    t.add("a malformed event log is reported, not a crash",
          c["status"] == "unavailable" and "JSONDecodeError" in c["detail"], c["detail"][:140])

    def no_cpu(d):
        (d / "raw/host_metrics/host_metrics.csv").unlink()
    res = mutated("nocpu", no_cpu)
    st = [c["status"] for c in res.checks if c["name"].startswith("host CPU")]
    t.add("missing CPU samples make the CPU gates UNAVAILABLE",
          st == ["unavailable", "unavailable"], st)

    def tamper(d):
        with open(d / "manifest.yaml", "a", encoding="utf-8") as fh:
            fh.write("tampered: true\n")
    c = _checks(mutated("tamper", tamper))["manifest.sha256 verifies manifest.yaml"]
    t.add("an edited manifest no longer verifies", not c["ok"], c["detail"][:140])

    after = _tree_digest(FIXTURE)
    t.add("the committed fixture itself was not modified", before == after,
          f"tree sha256 {before[:16]}... before, {after[:16]}... after")


def test_pcap_streaming(t, tmp: Path):
    src = FIXTURE / "raw/pcap/h1-eth0.pcap"
    ref = pcap_reader.read(src)
    ref_iter = list(pcap_reader.iter_packets(src))
    saved = pcap_reader.CHUNK
    try:
        # A chunk far smaller than one record forces every record across a boundary.
        pcap_reader.CHUNK = 37
        small = pcap_reader.read(src)
        small_iter = list(pcap_reader.iter_packets(src))
        w = (ref["first_ts"] + 5, ref["last_ts"] - 5)
        small_w = pcap_reader.read(src, *w)
    finally:
        pcap_reader.CHUNK = saved
    t.add("read() is independent of chunk size", small == ref,
          f"{ref['packets']} packets, {ref['total_orig_bytes']} orig bytes")
    t.add("iter_packets() is independent of chunk size", small_iter == ref_iter,
          f"{len(ref_iter)} records")
    t.add("windowed read() is independent of chunk size",
          small_w == pcap_reader.read(src, *w), f"{small_w['packets']} in window")
    sc = pcap_reader.scan(src)
    t.add("scan() counts the same records and reports a clean end",
          sc["records"] == len(ref_iter) and sc["complete"] and ref["complete"], sc)

    cut = tmp / "cut.pcap"
    cut.write_bytes(src.read_bytes()[:-10])
    c = pcap_reader.read(cut)
    t.add("a capture cut mid-record is flagged incomplete, earlier packets still counted",
          not c["complete"] and c["trailing_bytes"] > 0 and c["packets"] == ref["packets"] - 1
          and len(list(pcap_reader.iter_packets(cut))) == len(ref_iter) - 1
          and pcap_reader.scan(cut)["trailing_bytes"] == c["trailing_bytes"],
          f"trailing {c['trailing_bytes']} bytes, {c['packets']} packets")
    hdr = tmp / "hdr.pcap"
    hdr.write_bytes(src.read_bytes() + b"\x00" * 7)
    h = pcap_reader.read(hdr)
    t.add("a partial record header at EOF is flagged incomplete",
          not h["complete"] and h["trailing_bytes"] == 7 and h["packets"] == ref["packets"],
          f"trailing {h['trailing_bytes']}")

    # A corrupt header claiming ~4 GB must not make the reader try to allocate it.
    data = src.read_bytes()
    off = 24
    for _ in range(2):                                  # keep two genuine records
        off += 16 + struct.unpack("<I", data[off + 8:off + 12])[0]
    huge = tmp / "huge_incl.pcap"
    huge.write_bytes(data[:off] + struct.pack("<IIII", 1, 0, 0xFFFFFFF0, 60) + b"\x00" * 40)
    tracemalloc.start()
    hres = pcap_reader.read(huge)
    hcount = len(list(pcap_reader.iter_packets(huge)))
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    t.add("a corrupt ~4 GB record length is reported as truncation without allocating it",
          hres["packets"] == 2 and hcount == 2 and not hres["complete"]
          and hres["trailing_bytes"] == 56
          and pcap_reader.scan(huge)["trailing_bytes"] == 56 and peak < 64 * 2**20,
          f"packets {hres['packets']}, trailing {hres['trailing_bytes']}, "
          f"peak traced allocation {peak / 2**20:.1f} MiB")

    d = _copy_fixture(tmp / "partial")
    p = d / "raw/pcap/s1-eth2.pcap"
    p.write_bytes(p.read_bytes()[:-10])
    c = _find(validate.validate(d), "pcaps end on a record boundary")
    t.add("the Run 0 validator fails a partial capture", c and c["status"] == "fail",
          c and c["detail"])


def test_env(t):
    g = env_record._git_state(REPO)
    commit = (g.get("commit") or {}).get("value") or ""
    t.add("env_record reads this checkout's commit",
          g["available"]["value"] is True and len(commit) == 40, g)
    n = env_record._git_state(Path(tempfile.gettempdir()))
    t.add("a directory outside any repository is reported as such",
          n["available"]["value"] is False, n)
    t.add("CPU model recorded or explicitly unavailable",
          env_record._cpu_model()["status"] in ("ok", "unavailable"),
          env_record._cpu_model())
    cs = env_record._clock_sync()
    t.add("clock-sync fields each carry a status",
          all(v.get("status") in ("ok", "unavailable") for v in cs.values()),
          {k: v.get("status") for k, v in cs.items()})


def main():
    t = TestResult()
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        test_result(t)
        test_drops(t)
        test_cpu(t, tmp)
        test_manifest(t, tmp)
        test_guards(t, tmp)
        test_run0_fixture(t, tmp)
        test_pcap_streaming(t, tmp)
        test_env(t)
    print(t.render("MILESTONE 2 -- GATE AND VALIDATOR TESTS"))
    return 0 if t.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
