"""Diamond-plus topology: 5 namespace routers, 5 hosts, 6 core links, 5 access links.

Extends Run0Net rather than replacing it. Everything topology-agnostic is inherited
unchanged -- discover_interfaces(), tc_config_snapshot(), verify_expected_interfaces(),
stop() -- so the calibrated Run 0 apparatus carries straight over. Only build(),
connectivity_check() and node_lookup() are overridden, plus routing and path tracing
which Run 0's single-switch topology had no need for.

There is NO switch here. R1-R5 are Linux network namespaces with ip_forward enabled;
hosts attach directly to a router interface. Mininet's LinuxBridge is not involved.

Interface names are SET explicitly (R1-c1, R4-a3, ...) rather than left to Mininet's
auto-numbering. For Run 0 the rule was "discover, never assume"; here we do better --
we assign deterministic names and then verify the kernel agrees. A name that encodes
its link id makes every downstream artifact self-describing.
"""

import re

from mininet.link import TCLink
from mininet.net import Mininet
from mininet.node import Host, Node

from topology import Run0Net

# iproute2 colourises its output when it believes it is writing to a terminal, and
# Mininet's node.cmd() gives it one. The escapes break token matching ("\x1b[0mvia"
# is not "via") and litter the JSON artifacts, so strip them at the boundary.
_ANSI = re.compile(r"\x1b\[[0-9;]*m")


def _clean(text: str) -> str:
    return _ANSI.sub("", text or "").strip()


class LinuxRouter(Node):
    """A namespace that forwards IPv4.

    Mininet hosts do not forward by default; a router is just a host with
    net.ipv4.ip_forward=1. Forwarding is switched back off on teardown so a leaked
    namespace cannot silently route traffic in a later run.
    """

    def config(self, **params):
        super().config(**params)
        self.cmd("sysctl -w net.ipv4.ip_forward=1")

    def terminate(self):
        self.cmd("sysctl -w net.ipv4.ip_forward=0")
        super().terminate()


class DiamondPlusNet(Run0Net):
    def __init__(self, cfg: dict):
        super().__init__(cfg)
        self.routers = {}
        self.core_links = {}        # id -> mininet Link
        self.access_links = {}      # id -> mininet Link
        self.active_profile = None

    # ------------------------------------------------------------------ build

    def _link_kwargs(self, spec: dict) -> dict:
        d = self.cfg.get("link_defaults") or {}
        kw = {
            "cls": TCLink,
            "bw": float(spec["bandwidth_mbps"]),
            "delay": f"{spec['delay_ms']}ms",
            "use_htb": bool(d.get("use_htb", True)),
        }
        if d.get("max_queue_size") is not None:
            kw["max_queue_size"] = int(d["max_queue_size"])
        return kw

    def build(self):
        cfg = self.cfg
        self.net = Mininet(
            controller=None,
            host=Host,
            link=TCLink,
            waitConnected=False,
            cleanup=True,
            autoSetMacs=True,
        )

        # Mininet.addHost(cls=...) is the generic node adder on the net object;
        # addNode() only exists on Topo. A LinuxRouter is a Host that forwards.
        for name in cfg["routers"]:
            self.routers[name] = self.net.addHost(name, cls=LinuxRouter, ip=None)

        # Hosts are created without an IP here; the address is attached to the
        # specific interface when the access link is built, so a host with several
        # interfaces later cannot inherit an ambiguous "first interface" address.
        for al in cfg["access_links"]:
            h = al["host"]
            self.hosts[h["node"]] = self.net.addHost(h["node"], ip=None)

        for cl in cfg["core_links"]:
            a, b = cl["a"], cl["b"]
            self.core_links[cl["id"]] = self.net.addLink(
                self.routers[a["node"]], self.routers[b["node"]],
                intfName1=a["intf"], params1={"ip": a["ip"]},
                intfName2=b["intf"], params2={"ip": b["ip"]},
                **self._link_kwargs(cl))

        for al in cfg["access_links"]:
            h, rt = al["host"], al["router"]
            self.access_links[al["id"]] = self.net.addLink(
                self.hosts[h["node"]], self.routers[rt["node"]],
                intfName1=h["intf"], params1={"ip": h["ip"]},
                intfName2=rt["intf"], params2={"ip": rt["ip"]},
                **self._link_kwargs(al))

        self.net.start()
        self._install_routes()
        return self

    def node_lookup(self) -> dict:
        lookup = dict(self.hosts)
        lookup.update(self.routers)
        return lookup

    # ---------------------------------------------------------------- routing

    def _install_routes(self):
        """Install host default routes, the always-on static routes, and one profile.

        Exactly one profile is installed. Installing two would give the kernel two
        equal-cost next hops and let it hash flows between them -- and a hash-selected
        path is not a controlled path.
        """
        for al in self.cfg["access_links"]:
            host = self.hosts[al["host"]["node"]]
            gw = al["router"]["ip"].split("/")[0]
            host.cmd(f"ip route replace default via {gw}")

        routing = self.cfg["routing"]
        for rname, routes in (routing.get("static") or {}).items():
            for r in routes:
                self.routers[rname].cmd(f"ip route replace {r['to']} via {r['via']}")

        self.active_profile = routing["active_profile"]
        prof = routing["profiles"][self.active_profile]
        for rname in self.cfg["routers"]:
            for r in (prof.get(rname) or []):
                self.routers[rname].cmd(f"ip route replace {r['to']} via {r['via']}")

    # ------------------------------------------------- controlled interventions

    def fail_link(self, link_id: str, down: bool = True) -> dict:
        """Bring both interfaces of a core link administratively down (or up).

        A REAL failure, not a dataset label: the interfaces go down in their own
        namespaces, the kernel withdraws the connected /30, and any static route
        whose next hop lived on that subnet stops being usable. Traffic then
        blackholes at the router until a new route is installed -- which is the
        point, and why link failure and routing change are separate events with a
        measured gap between them rather than one instantaneous relabelling.

        Both ends are taken down because a one-sided failure is a different fault
        (a black hole with a live peer interface) and would need its own label.
        """
        link = self.core_links.get(link_id)
        if link is None:
            return {"status": "no_such_link", "link_id": link_id,
                    "known": sorted(self.core_links)}
        state = "down" if down else "up"
        touched = []
        for intf in (link.intf1, link.intf2):
            node = intf.node
            node.cmd(f"ip link set dev {intf.name} {state}")
            observed = _clean(node.cmd(f"ip -br link show dev {intf.name}"))
            touched.append({"node": node.name, "iface": intf.name,
                            "requested": state, "observed": observed})
        return {"status": "ok", "link_id": link_id, "state": state,
                "interfaces": touched}

    def apply_profile(self, profile: str) -> dict:
        """Install a different routing profile on a RUNNING network.

        Only the profile's own routes are rewritten. The always-on static routes
        are left alone, so a later routing-change event has exactly one visible
        cause -- the same reasoning that keeps them out of the profiles in config.

        `ip route replace` is used rather than delete-then-add: replace is atomic
        per prefix, so there is no instant at which the prefix has no route at all
        and packets leak to a default or get an unreachable.
        """
        profiles = self.cfg["routing"]["profiles"]
        if profile not in profiles:
            return {"status": "no_such_profile", "profile": profile,
                    "known": sorted(profiles)}
        previous = self.active_profile
        prof = profiles[profile]
        applied = []
        for rname in self.cfg["routers"]:
            for r in (prof.get(rname) or []):
                self.routers[rname].cmd(f"ip route replace {r['to']} via {r['via']}")
                applied.append({"router": rname, "to": r["to"], "via": r["via"]})
        self.active_profile = profile
        return {"status": "ok", "previous_profile": previous, "new_profile": profile,
                "path": prof.get("path"), "routes_applied": applied}

    def routing_tables(self) -> dict:
        out = {}
        for name, node in self.node_lookup().items():
            out[name] = {
                "ip_route": _clean(node.cmd("ip route show")),
                "ip_addr": _clean(node.cmd("ip -4 -br addr show")),
            }
        for name in self.routers:
            out[name]["ip_forward"] = _clean(
                self.routers[name].cmd("sysctl -n net.ipv4.ip_forward"))
        return out

    # ------------------------------------------------------- path inspection

    def trace_path(self, src_host: str, dst_ip: str, max_hops: int = 10) -> dict:
        """Reconstruct the forwarding path by walking `ip route get` hop by hop.

        Preferred over traceroute: it needs no extra package, does not depend on
        routers returning ICMP time-exceeded, and reads the actual FIB rather than
        inferring the path from probe replies.
        """
        ip_to_node = {}
        for cl in self.cfg["core_links"]:
            for side in ("a", "b"):
                ip_to_node[cl[side]["ip"].split("/")[0]] = cl[side]["node"]
        for al in self.cfg["access_links"]:
            ip_to_node[al["host"]["ip"].split("/")[0]] = al["host"]["node"]
            ip_to_node[al["router"]["ip"].split("/")[0]] = al["router"]["node"]

        lookup = self.node_lookup()
        path = [src_host]
        hops = []
        current = src_host
        for _ in range(max_hops):
            node = lookup.get(current)
            if node is None:
                hops.append({"node": current, "error": "unknown node"})
                break
            raw = _clean(node.cmd(f"ip route get {dst_ip}"))
            hops.append({"node": current, "ip_route_get": raw.splitlines()[0] if raw else ""})
            toks = raw.split()
            if "via" in toks:
                nexthop_ip = toks[toks.index("via") + 1]
                nxt = ip_to_node.get(nexthop_ip)
                if nxt is None:
                    path.append(f"?({nexthop_ip})")
                    break
                path.append(nxt)
                current = nxt
                continue
            # No "via" -> destination is on a directly connected subnet.
            dst_node = ip_to_node.get(dst_ip)
            if dst_node and dst_node != current:
                path.append(dst_node)
            break
        return {"src": src_host, "dst_ip": dst_ip, "path": path, "hops": hops}

    # ------------------------------------------------------------ validation

    def connectivity_check(self) -> dict:
        """Ping every configured pair in both directions."""
        v = self.cfg.get("validation") or {}
        pairs = v.get("connectivity_pairs") or []
        count = int(v.get("ping_count", 3))
        host_ip = {al["host"]["node"]: al["host"]["ip"].split("/")[0]
                   for al in self.cfg["access_links"]}

        results = []
        for a, b in pairs:
            for src, dst in ((a, b), (b, a)):
                out = _clean(self.hosts[src].cmd(f"ping -n -c {count} -W 2 {host_ip[dst]}"))
                loss = 100
                for tok in out.split():
                    if tok.endswith("%"):
                        try:
                            loss = int(tok[:-1])
                            break
                        except ValueError:
                            pass
                # min matters more than avg here: the FIRST probe of a pair also pays
                # for ARP resolution at every hop, which inflates a short average.
                # min is the clean propagation figure to compare against the config.
                rmin = ravg = rmax = None
                m = re.search(r"=\s*([\d.]+)/([\d.]+)/([\d.]+)", out)
                if m:
                    rmin, ravg, rmax = (float(m.group(i)) for i in (1, 2, 3))
                results.append({"src": src, "dst": dst, "dst_ip": host_ip[dst],
                                "loss_percent": loss, "rtt_min_ms": rmin,
                                "rtt_avg_ms": ravg, "rtt_max_ms": rmax,
                                "ok": loss == 0})
        return {"ok": all(r["ok"] for r in results) and bool(results),
                "results": results}

    def count_links(self) -> dict:
        return {
            "routers": len(self.routers),
            "hosts": len(self.hosts),
            "core_links": len(self.core_links),
            "access_links": len(self.access_links),
            "total_links": len(self.net.links),
            "total_interfaces": 2 * len(self.net.links),
        }
