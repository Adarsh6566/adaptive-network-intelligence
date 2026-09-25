# run0_smoke_20260925T054452Z

Run 0 smoke test -- NOT research data. Disposable plumbing validation.

Topology: h1 -- s1 -- h2 (LinuxBridge `lxbr`, no controller).
4 interfaces, 2 Ethernet links, 1 end-to-end path.

Traffic: one CBR UDP flow h1 -> h2, 100 pps x 1000 B payload for 60 s.
Expected 6000 packets, 6252000 wire bytes (1042 B/packet incl. UDP+IPv4+Ethernet headers).

Started 2026-09-25T05:44:52.196839+00:00, ended 2026-09-25T05:45:55.875123+00:00.
