"""Environment capture (env.json).

Rule: never silently omit a field. If a value cannot be collected it is recorded as
{"value": null, "status": "unavailable", "reason": ...}. A missing key and an
uncollectable value mean different things, and only the second is honest.
"""

import json
import os
import platform
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path


def _ok(value, **extra):
    d = {"value": value, "status": "ok"}
    d.update(extra)
    return d


def _unavailable(reason):
    return {"value": None, "status": "unavailable", "reason": str(reason)}


def _run(cmd, first_line=True, timeout=15):
    """Run a command, return its output, or an 'unavailable' record explaining why."""
    exe = cmd[0]
    if shutil.which(exe) is None:
        return _unavailable(f"{exe} not found on PATH")
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        out = (p.stdout or p.stderr).strip()
        if not out:
            return _unavailable(f"{exe} produced no output (rc={p.returncode})")
        return _ok(out.splitlines()[0].strip() if first_line else out)
    except Exception as exc:                                   # noqa: BLE001
        return _unavailable(exc)


def _read_text(path):
    try:
        return _ok(Path(path).read_text(encoding="utf-8").strip())
    except Exception as exc:                                   # noqa: BLE001
        return _unavailable(exc)


def _sysctl(name):
    # /proc is authoritative and needs no sysctl binary.
    return _read_text("/proc/sys/" + name.replace(".", "/"))


def _git(repo_dir, *args):
    # The harness runs as root; the repository is owned by the working user. Without
    # an explicit safe.directory, git refuses ("dubious ownership") and every run
    # before 2026-10-27 recorded that refusal as "not a git repository". Scoped to
    # this one invocation -- no global config is touched.
    return subprocess.run(
        ["git", "-c", f"safe.directory={repo_dir}", "-C", str(repo_dir), *args],
        capture_output=True, text=True, timeout=15,
    )


def _git_state(repo_dir):
    if shutil.which("git") is None:
        return {"available": _unavailable("git not on PATH")}
    repo_dir = Path(repo_dir).resolve()
    try:
        inside = _git(repo_dir, "rev-parse", "--is-inside-work-tree")
        if inside.returncode != 0:
            err = (inside.stderr or "").strip()
            if "not a git repository" in err:
                return {"available": _ok(False), "note": "not a git repository"}
            # Any other refusal is a failure to observe, not an observation.
            return {"available": _unavailable(f"git rev-parse failed (rc={inside.returncode}): {err}")}
        head = _git(repo_dir, "rev-parse", "HEAD")
        if head.returncode != 0:
            return {"available": _unavailable(f"git rev-parse HEAD failed: {head.stderr.strip()}")}
        # Tracked modifications decide `dirty`. Untracked files are counted separately:
        # run output lands inside the repo, so they say nothing about the code.
        tracked = _git(repo_dir, "status", "--porcelain", "--untracked-files=no")
        untracked = _git(repo_dir, "status", "--porcelain", "--untracked-files=normal")
        if tracked.returncode != 0 or untracked.returncode != 0:
            return {"available": _unavailable(f"git status failed: {tracked.stderr.strip()}")}
        changed = [l for l in tracked.stdout.splitlines() if l.strip()]
        n_untracked = sum(1 for l in untracked.stdout.splitlines() if l.startswith("??"))
        return {
            "available": _ok(True),
            "commit": _ok(head.stdout.strip()),
            "dirty": _ok(bool(changed)),
            "dirty_files": _ok(changed[:50]),
            "untracked_count": _ok(n_untracked),
        }
    except Exception as exc:                                   # noqa: BLE001
        return {"available": _unavailable(exc)}


def _cpu_model():
    try:
        for line in Path("/proc/cpuinfo").read_text(encoding="utf-8").splitlines():
            if line.startswith("model name"):
                return _ok(line.split(":", 1)[1].strip())
        return _unavailable("no 'model name' line in /proc/cpuinfo")
    except Exception as exc:                                   # noqa: BLE001
        return _unavailable(exc)


def _clock_sync():
    """Clock-synchronisation state as reported by the OS, never inferred.

    pcap timestamps are CLOCK_REALTIME, so whether something was steering that clock
    during a run is relevant to every realtime-derived bin boundary.
    """
    td = _run(["timedatectl", "show", "-p", "NTP", "-p", "NTPSynchronized",
               "-p", "Timezone"], first_line=False)
    if td["status"] == "ok":
        fields = dict(l.split("=", 1) for l in td["value"].splitlines() if "=" in l)
        td = _ok(fields) if fields else _unavailable(f"unparseable timedatectl output: {td['value']!r}")
    return {
        "timedatectl": td,
        "chronyc_tracking": _run(["chronyc", "-n", "tracking"], first_line=False),
        "clocksource": _read_text("/sys/devices/system/clocksource/clocksource0/current_clocksource"),
    }


def _mem_total_kb():
    try:
        for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
            if line.startswith("MemTotal:"):
                return _ok(int(line.split()[1]))
        return _unavailable("MemTotal not present in /proc/meminfo")
    except Exception as exc:                                   # noqa: BLE001
        return _unavailable(exc)


def _mininet_version():
    try:
        from mininet.net import VERSION
        return _ok(str(VERSION))
    except Exception as exc:                                   # noqa: BLE001
        return _unavailable(exc)


def collect(repo_dir: Path) -> dict:
    return {
        "collected_utc": datetime.now(timezone.utc).isoformat(),
        "hostname": _ok(platform.node()),
        "kernel": _ok(platform.release()),
        "kernel_full": _run(["uname", "-a"]),
        "os_release": _read_text("/etc/os-release"),
        "python": _ok(sys.version.replace("\n", " ")),
        "python_executable": _ok(sys.executable),
        "mininet_module": _mininet_version(),
        "mininet_cli": _run(["mn", "--version"]),
        "tcpdump": _run(["tcpdump", "--version"], first_line=False),
        "iproute2": _run(["ip", "-V"]),
        "brctl_present": _ok(shutil.which("brctl") is not None),
        "ovs_present": _ok(shutil.which("ovs-vsctl") is not None),
        "cpu_count": _ok(os.cpu_count()),
        "cpu_model": _cpu_model(),
        "mem_total_kb": _mem_total_kb(),
        "clock_sync": _clock_sync(),
        "kernel_net_settings": {
            # Mininet warns about these when creating a LinuxBridge switch; they put
            # bridged frames through netfilter hooks. Recorded so a later behaviour
            # change is attributable rather than mysterious.
            "net.bridge.bridge-nf-call-iptables": _sysctl("net.bridge.bridge-nf-call-iptables"),
            "net.bridge.bridge-nf-call-ip6tables": _sysctl("net.bridge.bridge-nf-call-ip6tables"),
            "net.bridge.bridge-nf-call-arptables": _sysctl("net.bridge.bridge-nf-call-arptables"),
            "net.ipv4.ip_forward": _sysctl("net.ipv4.ip_forward"),
        },
        "git": _git_state(repo_dir),
        "euid": _ok(os.geteuid()),
    }


def write(env: dict, run_dir: Path) -> Path:
    path = Path(run_dir) / "env.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(env, indent=2, sort_keys=True), encoding="utf-8")
    return path
