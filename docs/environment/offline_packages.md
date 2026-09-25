# Offline Package Manifest — Ubuntu 26.04 "resolute" / WSL2

**Why this exists:** outbound TCP from WSL is silently dropped by the host security environment (Trellix Endpoint Security filtering the `vEthernet (WSL)` adapter — see the Stage-2 networking diagnosis). Windows itself has working TCP. So packages are downloaded on Windows and installed offline in WSL.

**This is an installation-time workaround only.** Mininet runs entirely inside local network namespaces and needs no internet once installed. Solving this once unblocks the project permanently.

**Resolution method:** the authoritative `Packages` indexes for `resolute/main`, `resolute/universe`, `resolute-updates/main` and `resolute-updates/universe` were downloaded from `archive.ubuntu.com` on Windows (74,521 binary packages indexed), and the dependency closure was computed against the **actual** 544 installed packages + 193 virtual packages present in this WSL instance. Every URL, version, size and SHA-256 below comes from that index. Nothing is guessed.

**Generated:** 2026-09-24 · **Closure status:** complete, zero unresolved dependencies.

---

## 1. Summary

| | |
|---|---|
| Packages to download | **15** |
| Total download size | **2.06 MB** |
| Installed size (approx.) | ~7 MB |
| Unresolved dependencies | **none** |
| Open vSwitch required? | **No** — `Recommends`, not `Depends` |
| Free space on WSL native disk | 955 GB |

---

## 2. Package table

Legend — **M** = mandatory, **O** = optional, **I** = already installed (no download).

All URLs are relative to `http://archive.ubuntu.com/ubuntu/`.

| Package | Req? | Version | Dependency of | Download source (path under archive) | Why needed |
|---|---|---|---|---|---|
| `mininet` | **M** | 2.3.0-1.1build1 | *(requested)* | `pool/universe/m/mininet/mininet_2.3.0-1.1build1_amd64.deb` | The emulator itself |
| `tcpdump` | **M** | 4.99.6-1 | *(requested)* | `pool/main/t/tcpdump/tcpdump_4.99.6-1_amd64.deb` | PCAP ground-truth capture |
| `bridge-utils` | **M** | 1.7.1-4ubuntu3 | *(requested)* | `pool/main/b/bridge-utils/bridge-utils_1.7.1-4ubuntu3_amd64.deb` | LinuxBridge switch backend (`--switch lb`) |
| `cgroup-tools` | **M** | 3.1.0-2build1 | mininet | `pool/universe/libc/libcgroup/cgroup-tools_3.1.0-2build1_amd64.deb` | Mininet CPU-limit support |
| `libcgroup3` | **M** | 3.1.0-2build1 | cgroup-tools | `pool/universe/libc/libcgroup/libcgroup3_3.1.0-2build1_amd64.deb` | Library for cgroup-tools |
| `iperf` | **M** | 2.2.1+dfsg-1build1 | mininet | `pool/universe/i/iperf/iperf_2.2.1+dfsg-1build1_amd64.deb` | Hard dep; used by `mn --test iperf` |
| `net-tools` | **M** | 2.10-2ubuntu1 | mininet | `pool/main/n/net-tools/net-tools_2.10-2ubuntu1_amd64.deb` | Mininet calls `ifconfig`/`route` |
| `socat` | **M** | 1.8.1.1-1ubuntu0.1 | mininet | `pool/main/s/socat/socat_1.8.1.1-1ubuntu0.1_amd64.deb` | Mininet host terminal plumbing |
| `libwrap0` | **M** | 7.6.q-36build2 | socat | `pool/main/t/tcp-wrappers/libwrap0_7.6.q-36build2_amd64.deb` | Library for socat |
| `telnet` | **M** | 0.17+2.7-2ubuntu1.1 | mininet | `pool/main/i/inetutils/telnet_0.17+2.7-2ubuntu1.1_all.deb` | Satisfies `telnet \| telnet-client` (3.6 KB transitional) |
| `inetutils-telnet` | **M** | 2:2.7-2ubuntu1.1 | telnet | `pool/main/i/inetutils/inetutils-telnet_2.7-2ubuntu1.1_amd64.deb` | Real telnet implementation |
| `libpcap0.8t64` | **M** | 1.10.6-1ubuntu1 | tcpdump | `pool/main/libp/libpcap/libpcap0.8t64_1.10.6-1ubuntu1_amd64.deb` | Packet capture library |
| `libibverbs1` | **M** | 61.0-2ubuntu3 | libpcap0.8t64 | `pool/main/r/rdma-core/libibverbs1_61.0-2ubuntu3_amd64.deb` | libpcap RDMA capture support |
| `libnl-3-200` | **M** | 3.12.0-2 | libibverbs1, libnl-route-3-200 | `pool/main/libn/libnl3/libnl-3-200_3.12.0-2_amd64.deb` | Netlink library |
| `libnl-route-3-200` | **M** | 3.12.0-2 | libibverbs1 | `pool/main/libn/libnl3/libnl-route-3-200_3.12.0-2_amd64.deb` | Netlink routing library |
| `openvswitch-switch` | **O** | — | mininet (*Recommends*) | *not downloaded* | **Deliberately excluded.** LinuxBridge is our Run 0 switch; OVS on WSL2 adds kernel-datapath and systemd-service risk for no benefit. |
| `iperf3` | **O** | — | — | *not downloaded* | Stage 2 Run 1 calibration only. Not needed for Run 0. |
| `python3-pyarrow` / `python3-pandas` | **O** | — | — | *not downloaded* | See §5 — Run 0 writes CSV. |

### Already installed — no download required

| Package | Version | Satisfies |
|---|---|---|
| `python3` | 3.14.3-0ubuntu2 (interpreter 3.14.4) | mininet, Run 0 code |
| `python3-packaging` | 26.0-1 | mininet |
| `python3-setuptools` | 78.1.1-0.1build1 | mininet |
| `python3-yaml` | 6.0.3-1build1 | Run 0 manifest handling |
| `libc6` | 2.43-2ubuntu2 | everything (`>= 2.38` required) |
| `libssl3t64` | 3.5.5-1ubuntu3 | tcpdump |
| `systemd` | 259.5-0ubuntu3 | tcpdump |
| `iproute2` (`ip`, `tc`) | present | topology, link shaping, counters |

---

## 3. SHA-256 checksums

Save as `SHA256SUMS` in the download directory and verify with `sha256sum -c SHA256SUMS`.

```
fe159468efadf84fb169a0386dde78283ed952b3b268a61c713d08c8bed82ef9  bridge-utils_1.7.1-4ubuntu3_amd64.deb
1274a1d3da380cb6d9f8799587361efa067dc9557310cb3b18bda1c24daa328e  cgroup-tools_3.1.0-2build1_amd64.deb
176bb3938b13bb885cf0cbe600b4d91f41f1638ade3e67416b310c77a70fe2bf  inetutils-telnet_2.7-2ubuntu1.1_amd64.deb
f2d4d83b37a582ea8a5a392884f66a0658b309ea5340295fa0fb068b1097b28c  iperf_2.2.1+dfsg-1build1_amd64.deb
dae54f48520acdedf8c672a667ffed450199a218e0000fb97ac2b8d1babe0894  libcgroup3_3.1.0-2build1_amd64.deb
1d9e2e86e6500dabb6143c04adea8d122c7caa72aae3832de88d7ada4fa97201  libibverbs1_61.0-2ubuntu3_amd64.deb
52fda1b991baa2d0fbe82f5dfb15584dcb1f25a7e3d311e2e319cc33858b4f2c  libnl-3-200_3.12.0-2_amd64.deb
58c5fa3c2f5226ffb1846db6cf7318196dbf5294a4354edd00fdae2db30a45dc  libnl-route-3-200_3.12.0-2_amd64.deb
69a466a55042ba8fe1bf738c29b01dd54edaf260c44426edbf0a08677ec29b1d  libpcap0.8t64_1.10.6-1ubuntu1_amd64.deb
a3784ca083c626c3ae41cdd32d4c5898554650dc77d2b54dbb1197a38198adf8  libwrap0_7.6.q-36build2_amd64.deb
ddc78f0a09b02c8b63a6c2b92360e94bc51d5339268cf428540b8992608430f6  mininet_2.3.0-1.1build1_amd64.deb
b357b7f6d954c531a286d57c7f69cd9ed4f4f3648950f9fa627076f14a993d7d  net-tools_2.10-2ubuntu1_amd64.deb
7e216496b3dfd7c0d7d655f5230e3062c0db028e0a95afff79b00ee17f557188  socat_1.8.1.1-1ubuntu0.1_amd64.deb
64998d1599a8a07fde09379e591ac67b6ed0a5246c05cfd99b5208fb003f533e  tcpdump_4.99.6-1_amd64.deb
5bb2efaa1cf34dbbcc853404bfc64598d7e6e4c7ac783fd289742be156ced4f6  telnet_0.17+2.7-2ubuntu1.1_all.deb
```

---

## 4. Package vs source install

**Recommendation: the Ubuntu package. Do not install from source.**

| | Ubuntu package | Upstream source (`install.sh -nfv`) |
|---|---|---|
| Needs working WSL network | **No** (offline `.deb`) | **Yes** — clones from GitHub *and* runs `apt-get install` for its own deps |
| Python 3.14 patches | Ubuntu rebuilt it (`build1`) for resolute's Python | Upstream 2.3.0 (Feb 2021) predates Python 3.12's `distutils` removal entirely |
| Reproducible version pin | Exact version + SHA-256 | Moving target |

The decisive point is the first row: **source install requires exactly the network access that is broken.** It is not an available option, not merely a worse one. Beyond that, Debian/Ubuntu carry Python-compatibility patches that upstream 2.3.0 does not.

---

## 5. Python packages actually required for Run 0

| Need | Status |
|---|---|
| `PyYAML` — manifest load/resolve | **Installed** (6.0.3) |
| `mininet` Python module | Ships in the `mininet` `.deb` |
| `socket`, `subprocess`, `json`, `time`, `hashlib`, `pathlib`, `csv`, `signal` | **stdlib** |
| `pyarrow` / `pandas` — Parquet | **Not installed, not needed for Run 0** |
| `psutil` — host metrics | **Not needed** (not in the Run 0 artifact set) |

> **Deliberate deviation from the Stage 2 Part A spec.** Part A specifies `raw/counters/iface_counters_100ms.parquet`. For Run 0 we write **CSV** instead.
>
> *Why:* Run 0 is a 60-second smoke test producing roughly 600 samples × 4 interfaces ≈ 2,400 rows. Parquet's advantages — columnar compression, typed schema, fast re-binning — matter at 8-hour research scale, not here. Installing `pyarrow` would mean pulling a large Python stack through a constrained offline channel to serialise a file smaller than the library.
>
> *When to revisit:* at Run 1, or as soon as WSL networking is fixed — whichever comes first. The writer will be a single function so the format swap is one-line. **The Parquet convention stands for the project; only Run 0 is exempt.**

---

## 6. Compatibility concerns for Ubuntu 26.04

**1. Mininet 2.3.0 on Python 3.14 — the main risk.** Mininet 2.3.0 is from early 2021; Python 3.12 removed `distutils` and `imp`. Ubuntu's `2.3.0-1.1build1` is a rebuild against resolute's Python 3.14 and ships in the release, which means the archive rebuild caught import-time breakage. That is good evidence, **not proof**. `mn --test pingpair` is what settles it — and it is cheap to run.

**2. WSL2 kernel modules.** `openvswitch`, `sch_netem`, `sch_htb`, `veth` all resolve via `modinfo`. `sch_netem`/`sch_htb` matter for later link shaping; `veth` is essential now.

**3. `iperf` v2, not `iperf3`.** Mininet depends on `iperf` (v2). `mn --test iperf` uses it. Run 0 uses a custom CBR generator, so this is only relevant to Mininet's self-tests. `iperf3` is a separate Run 1 concern.

**4. LinuxBridge needs `bridge-utils`.** Included. Mininet's `--switch lb` shells out to `brctl`.

**5. `resolute-security` not indexed.** Versions here come from `resolute` + `resolute-updates`. Security-pocket updates may supersede some. Harmless for a local testbed, and pinned versions are *better* for reproducibility. Record them in `env.json`.

**6. `/mnt/c` is 33 MB/s vs 1.2 GB/s WSL-native.** Copy the `.debs` into WSL before installing, and keep all future run output on WSL-native disk.

---

## 7. Verified installation result (2026-09-24)

All 15 packages downloaded, SHA-256 verified on Windows, re-verified after copy into WSL, and installed with `dpkg -i` (exit 0, `dpkg -C` clean). **Mininet 2.3.0 imports and runs correctly on Python 3.14.4** — the main compatibility risk is resolved empirically, not by assumption.

### The correct invocation — two corrections to earlier guidance

```bash
mn --switch lxbr --controller none --test pingpair
```

1. **LinuxBridge is `lxbr`, not `lb`.** This build accepts only `['user', 'ovs', 'ovsbr', 'ovsk', 'ivs', 'lxbr', 'default']`. `--switch lb` fails with `lb is unknown`.
2. **`--controller none` is required.** Mininet's default controller lookup searches for an OpenFlow controller binary that ships with Open vSwitch. Since we deliberately excluded OVS, the default fails with `Could not find a default controller`. LinuxBridge is a MAC-learning bridge and needs no controller, so this is correct rather than a workaround.

### Known warning — `bridge-nf-call-*`

Mininet emits three warnings when creating a LinuxBridge switch:

```
Warning: Linux bridge may not work with net.bridge.bridge-nf-call-arptables = 1
Warning: Linux bridge may not work with net.bridge.bridge-nf-call-iptables = 1
Warning: Linux bridge may not work with net.bridge.bridge-nf-call-ip6tables = 1
```

These mean bridged frames are passed up through netfilter hooks. **It is currently harmless** — `pingpair` passed with 0% loss, and no `iptables`/`nftables` rules exist in this WSL instance to act on the traffic. But it adds a per-packet code path and could surprise us later under load or once `tc` shaping is added.

Not changed, because nothing requires it yet. If it becomes a problem, the non-destructive fix is `sysctl -w net.bridge.bridge-nf-call-iptables=0` (and the arptables/ip6tables equivalents), applied per-run and recorded in `env.json` rather than persisted globally.

### Exit codes are not a success signal

`mn` returned **exit code 0 even when it threw an exception** and aborted — because its cleanup handler completes successfully. **Parse the output for `*** Results: ... 0% dropped`; never trust `$?`.** This matters for the Run 0 process supervisor.
