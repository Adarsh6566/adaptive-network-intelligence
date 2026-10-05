"""Manifest resolution: authoring YAML -> fully resolved manifest + SHA-256.

The resolved manifest is the reproducibility artifact. The authoring file is a
convenience. Anything that varied during the run (run id, timestamps, discovered
interface names, actual software versions) is recorded here, not inferred later.
"""

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import yaml

DEFAULTS = {
    # duration_s is the MEASUREMENT duration. Traffic runs for warmup_s + duration_s;
    # only the second part is inside the measurement window.
    "run": {"duration_s": 60, "warmup_s": 30, "seed": 0, "id_prefix": "run0_smoke"},
    "traffic": {"source_port": 0},        # 0 = ephemeral; set explicitly for stable flow identity
    "capture": {"enabled": True, "snaplen": 96, "buffer_kb": 4096, "interfaces": "all"},
    "telemetry": {"counter_interval_s": 0.1, "host_metrics_interval_s": 1.0},
    "link": {"type": "default"},          # "tclink" enables HTB/netem shaping
    # link_identification forces an ARP exchange on every core link during warm-up, so
    # offline direction attribution never depends on ARP happening by chance. It is
    # independent of probes.enabled: RTT probing is a measurement, this is a
    # prerequisite for deriving direction at all. Topologies with no core_links
    # (Run 0's single switch) ignore it.
    "probes": {"enabled": False, "interval_s": 1.0,
               "link_identification": {"enabled": True, "count": 2,
                                       "flush_neighbors": True}},
    "measurement": {"quiet_period_s": 1.0},
    "validation": {"min_packets_captured": 1, "min_counter_samples": 10},
}


def _deep_merge(base: dict, override: dict) -> dict:
    out = dict(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def _derive_flows(resolved: dict) -> None:
    """Normalise traffic into a `flows` list and derive its expectations.

    A single `traffic:` block (Run 0, Run 0-TC) becomes a one-element list, so those
    configurations keep working unchanged while multi-flow runs declare `flows:`.
    A topology-only config declares neither and ends up with an empty list.

    Everything derived here is a MEASUREMENT-WINDOW expectation, because that is what
    validation compares against. The generator emits more than this during warm-up;
    that surplus is recorded separately rather than conflated with it.
    """
    warm = resolved["run"].get("warmup_s", 0)
    meas = resolved["run"].get("duration_s", 0)
    resolved["run"]["traffic_duration_s"] = warm + meas

    flows = resolved.get("flows")
    if not flows:
        t = resolved.get("traffic") or {}
        if "payload_bytes" not in t:
            resolved["flows"] = []                 # topology-only configuration
            return
        single = dict(t)
        single.setdefault("id", t.get("flow_id", "f1"))
        flows = [single]

    for f in flows:
        f.setdefault("id", f.get("flow_id", "f1"))
        f.setdefault("flow_id", f["id"])
        f.setdefault("source_port", 0)
        pps = f["packets_per_second"]
        wire = f["payload_bytes"] + 8 + 20 + 14    # UDP + IPv4 + Ethernet
        f["wire_bytes_per_packet"] = wire
        f["intended_packets_total"] = pps * meas
        f["intended_wire_bytes_total"] = wire * pps * meas
        f["intended_wire_bps"] = wire * pps * 8
        f["intended_packets_warmup"] = pps * warm
        f["intended_packets_including_warmup"] = pps * (warm + meas)
    resolved["flows"] = flows

    # Back-compat: single-flow runs keep reading cfg["traffic"][...].
    if len(flows) == 1 and resolved.get("traffic"):
        resolved["traffic"].update(flows[0])

    # Per-link expectation, built from each flow's DECLARED path. Stating the
    # prediction in configuration and testing it against measurement is the point;
    # deriving it from the routing table would only prove the code agrees with itself.
    link_exp = {}
    for f in flows:
        for link_id in (f.get("expected_core_links") or []):
            e = link_exp.setdefault(link_id, {"flows": [], "intended_wire_bps": 0,
                                              "intended_packets_total": 0,
                                              "intended_wire_bytes_total": 0})
            e["flows"].append(f["id"])
            e["intended_wire_bps"] += f["intended_wire_bps"]
            e["intended_packets_total"] += f["intended_packets_total"]
            e["intended_wire_bytes_total"] += f["intended_wire_bytes_total"]
    for cl in (resolved.get("core_links") or []):
        e = link_exp.setdefault(cl["id"], {"flows": [], "intended_wire_bps": 0,
                                           "intended_packets_total": 0,
                                           "intended_wire_bytes_total": 0})
        cap = int(float(cl["bandwidth_mbps"]) * 1_000_000)
        e["capacity_bps"] = cap
        e["expected_utilization"] = round(e["intended_wire_bps"] / cap, 6)
    resolved["link_expectations"] = link_exp


def _load_with_extends(config_path: Path, _seen=None) -> dict:
    """Load YAML, honouring a single `extends:` key naming a sibling config.

    The Diamond-plus topology is shared by every experiment that runs on it, so it is
    defined once and inherited. Mappings deep-merge (child wins); lists are REPLACED
    wholesale, because half-merging a list of links would be unpredictable.
    """
    path = Path(config_path).resolve()
    _seen = _seen or []
    if path in _seen:
        raise ValueError(f"circular extends: {' -> '.join(str(p) for p in _seen + [path])}")
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    parent_name = raw.pop("extends", None)
    if not parent_name:
        return raw
    parent = _load_with_extends(path.parent / parent_name, _seen + [path])
    merged = _deep_merge(parent, raw)
    merged["_extends_chain"] = [str(path.parent / parent_name), str(path)]
    return merged


def load_and_resolve(config_path: Path) -> dict:
    raw = _load_with_extends(Path(config_path))
    resolved = _deep_merge(DEFAULTS, raw)

    started = datetime.now(timezone.utc)
    run_id = f"{resolved['run']['id_prefix']}_{started.strftime('%Y%m%dT%H%M%SZ')}"
    resolved["run"]["id"] = run_id
    resolved["run"]["utc_start"] = started.isoformat()
    resolved["run"]["utc_end"] = None          # filled in at the end
    resolved["run"]["config_source"] = str(Path(config_path).resolve())

    # Derived expectations, recorded so validation compares against the manifest
    # rather than against numbers re-derived by the validator itself.
    _derive_flows(resolved)

    # Link capacity is GROUND TRUTH METADATA, not something inferred from observed
    # traffic. Utilization = measured_rate_bps / capacity_bps, and a capacity that is
    # guessed from throughput would make utilization circular.
    link = resolved.get("link") or {}
    if str(link.get("type", "default")).lower() == "tclink" and link.get("bandwidth_mbps"):
        cap_bps = int(float(link["bandwidth_mbps"]) * 1_000_000)
        resolved["link"]["capacity_bps"] = cap_bps
        resolved["link"]["expected_utilization"] = round(
            resolved["traffic"]["intended_wire_bps"] / cap_bps, 6)
        d = link.get("delay_ms")
        if d is not None:
            # TCLink shapes both interfaces of a link and netem acts on egress, so a
            # packet crosses TWO shaped egress points per direction on h1--s1--h2.
            resolved["link"]["expected_one_way_delay_ms"] = 2 * float(d)
            resolved["link"]["expected_rtt_ms"] = 4 * float(d)
    else:
        resolved["link"]["capacity_bps"] = None
        resolved["link"]["expected_utilization"] = None

    resolved["discovered"] = {"interfaces": None, "host_pids": None, "tc_config": None}
    resolved["software"] = {}
    return resolved


def _canonical(obj) -> str:
    """Deterministic serialization for hashing: sorted keys, no ambiguity."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str)


def write(manifest: dict, run_dir: Path) -> tuple:
    """Write manifest.yaml, its checksum, and the content digest.

    TWO DIFFERENT DIGESTS, because they answer different questions, and conflating
    them is what the earlier version did.

    manifest.sha256 used to contain the SHA-256 of a canonical JSON rendering of the
    manifest dict, formatted as `<digest>  manifest.yaml` -- i.e. exactly like a
    sha256sum line for that file, which it was not. `sha256sum -c manifest.sha256`
    failed on every run directory ever produced, and the obvious reading of the file
    said the manifest had been tampered with. Verified on the Stage 3 pilot: recorded
    7e943e60..., actual file digest 6698a4c0....

    So manifest.sha256 is now what it looks like: the checksum OF THE FILE, verifiable
    with standard tools. The canonical-JSON digest is still produced, because it is the
    stable content identity (independent of YAML formatting and key order, so a PyYAML
    version change does not alter it) and derived artifacts record it -- but it lives in
    manifest_digest.json, labelled, where it cannot be mistaken for a file checksum.

    Note for anyone reading older artifacts: runs before this change have the
    canonical-JSON digest in manifest.sha256. The two generations are told apart by
    whether manifest_digest.json exists.
    """
    run_dir = Path(run_dir)
    run_dir.mkdir(parents=True, exist_ok=True)
    mpath = run_dir / "manifest.yaml"
    mpath.write_text(
        yaml.safe_dump(manifest, sort_keys=True, default_flow_style=False),
        encoding="utf-8",
    )
    content_digest = hashlib.sha256(_canonical(manifest).encode("utf-8")).hexdigest()
    file_digest = hashlib.sha256(mpath.read_bytes()).hexdigest()
    (run_dir / "manifest.sha256").write_text(
        f"{file_digest}  manifest.yaml\n", encoding="utf-8")
    (run_dir / "manifest_digest.json").write_text(json.dumps({
        "manifest_yaml_sha256": file_digest,
        "canonical_json_sha256": content_digest,
        "canonical_json_note": (
            "sha256 of json.dumps(resolved manifest, sort_keys=True, "
            "separators=(',',':'), default=str). Independent of YAML formatting, so "
            "it identifies the CONFIGURATION rather than the file."),
        "scope_note": (
            "Both digests cover the resolved manifest only. Neither covers raw/ or "
            "derived/ -- no artifact checksum manifest is written, so these digests "
            "cannot detect a modified pcap or telemetry CSV."),
    }, indent=2), encoding="utf-8")
    return mpath, content_digest
