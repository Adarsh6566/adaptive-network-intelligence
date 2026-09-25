"""Run 0 topology: h1 -- s1 -- h2, using the Mininet Python API.

  h1-eth0 ---- s1-eth1 [ s1 LinuxBridge ] s1-eth2 ---- h2-eth0

2 hosts, 1 LinuxBridge switch, 4 interfaces, 2 Ethernet links, 1 end-to-end path.

Switch class is LinuxBridge ('lxbr'), controller=None. LinuxBridge is a MAC-learning
bridge and needs no OpenFlow controller; Mininet's default controller lookup would
search for a binary that ships with Open vSwitch, which is deliberately not installed.

Interface names are DISCOVERED from the running network, never assumed. A capture on
the wrong interface yields a perfectly valid pcap full of the wrong traffic.

Link class is selected from config (`link.type`):
  - "default" -> mininet.link.Link, unshaped (original Run 0 behaviour)
  - "tclink"  -> mininet.link.TCLink, applying HTB bandwidth + netem delay/loss

TCLink applies its parameters to BOTH interfaces of a link, and netem/HTB act on
EGRESS. So a `delay` of D ms configured on each of two links gives a one-way path
delay of 2D and an RTT of 4D, not 2D. That arithmetic is verified by the ping probe,
not assumed.
"""

from mininet.link import Link, TCLink
from mininet.net import Mininet
from mininet.node import Host
from mininet.nodelib import LinuxBridge


class Run0Net:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.net = None
        self.hosts = {}
        self.switch = None
        self.link_cls = Link
        self.link_params = {}

    def _resolve_link(self):
        """Choose link class and per-link tc parameters from config."""
        lcfg = self.cfg.get("link") or {}
        if str(lcfg.get("type", "default")).lower() != "tclink":
            return Link, {}
        params = {}
        if lcfg.get("bandwidth_mbps") is not None:
            params["bw"] = float(lcfg["bandwidth_mbps"])          # Mininet expects Mbps
        if lcfg.get("delay_ms") is not None:
            params["delay"] = f"{lcfg['delay_ms']}ms"
        loss = lcfg.get("loss_percent")
        if loss is not None and float(loss) > 0:
            # Pass loss only when non-zero: a 0% clause adds nothing but noise to the
            # qdisc snapshot, and we want that snapshot to be exactly what we asked for.
            params["loss"] = float(loss)
        if lcfg.get("max_queue_size") is not None:
            # netem's default packet limit is 1000 and silently tail-drops.
            # docs/stage1 requires this to be explicit rather than inherited.
            params["max_queue_size"] = int(lcfg["max_queue_size"])
        params["use_htb"] = bool(lcfg.get("use_htb", True))
        return TCLink, params

    def build(self):
        topo = self.cfg["topology"]
        self.link_cls, self.link_params = self._resolve_link()
        self.net = Mininet(
            controller=None,          # LinuxBridge needs no controller
            switch=LinuxBridge,
            host=Host,
            link=self.link_cls,
            waitConnected=False,      # nothing to "connect" without OpenFlow
            cleanup=True,
            autoSetMacs=True,         # deterministic MACs aid reproducibility
        )
        for hspec in topo["hosts"]:
            self.hosts[hspec["name"]] = self.net.addHost(hspec["name"], ip=hspec["ip"])
        self.switch = self.net.addSwitch(topo["switch_name"], cls=LinuxBridge)
        for name in self.hosts:
            self.net.addLink(self.hosts[name], self.switch, **self.link_params)
        self.net.start()
        return self

    def node_lookup(self) -> dict:
        """name -> Mininet node, for running commands inside the right namespace.

        A hook so topologies with a different node mix (e.g. routers and no switch)
        can reuse tc_config_snapshot unchanged.
        """
        lookup = dict(self.hosts)
        if self.switch is not None:
            lookup[self.switch.name] = self.switch
        return lookup

    def tc_config_snapshot(self, monitored: list) -> dict:
        """Dump the ACTUAL tc qdisc/class state of every monitored interface.

        This is the direct evidence that TCLink installed what the config asked for.
        Running below capacity cannot demonstrate a bandwidth cap; reading back
        `rate 20Mbit` from the HTB class can.
        """
        lookup = self.node_lookup()
        snap = {}
        for m in monitored:
            node = lookup.get(m["node"])
            if node is None:
                snap[m["iface"]] = {"status": "unavailable", "reason": f"no node {m['node']}"}
                continue
            snap[m["iface"]] = {
                "status": "ok",
                "node": m["node"],
                "qdisc": node.cmd(f"tc qdisc show dev {m['iface']}").strip(),
                "class": node.cmd(f"tc class show dev {m['iface']}").strip(),
            }
        return snap

    def discover_interfaces(self) -> dict:
        """Return the real interface mapping from the running network.

        ns_pid is the PID whose network namespace owns the interface, or None for the
        root namespace. The counter sampler uses it to read /proc/<pid>/net/dev, which
        is how namespace interfaces are read without a shell round-trip per sample.
        """
        links = []
        monitored = []
        for idx, link in enumerate(self.net.links, start=1):
            endpoints = []
            for intf in (link.intf1, link.intf2):
                node = intf.node
                in_ns = bool(getattr(node, "inNamespace", False))
                ns_pid = int(node.pid) if in_ns else None
                ep = {
                    "node": node.name,
                    "intf": intf.name,
                    "in_namespace": in_ns,
                    "ns_pid": ns_pid,
                    "mac": intf.MAC(),
                    "ip": intf.IP(),
                }
                endpoints.append(ep)
                monitored.append({"iface": intf.name, "node": node.name, "ns_pid": ns_pid})
            links.append({
                "link_id": f"l{idx}",
                "endpoint_a": endpoints[0],
                "endpoint_b": endpoints[1],
            })

        return {
            "links": links,
            "monitored_interfaces": monitored,
            "host_pids": {n: int(h.pid) for n, h in self.hosts.items()},
            "switch_node": self.switch.name if self.switch is not None else None,
            "interface_names": sorted(m["iface"] for m in monitored),
        }

    def verify_expected_interfaces(self, mapping: dict, expected: list) -> list:
        """Fail loudly if the discovered set differs from what Run 0 requires."""
        found = set(mapping["interface_names"])
        missing = [e for e in expected if e not in found]
        return missing

    def connectivity_check(self) -> dict:
        """Single ping across the end-to-end path, before any measurement starts."""
        h1 = self.hosts[self.cfg["traffic"]["sender"]]
        h2 = self.hosts[self.cfg["traffic"]["receiver"]]
        out = h1.cmd(f"ping -c 2 -W 2 {h2.IP()}")
        ok = " 0% packet loss" in out
        return {"ok": ok, "output": out.strip()}

    def stop(self):
        if self.net is not None:
            self.net.stop()
            self.net = None
