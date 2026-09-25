# run0_shakeout_20260925T054430Z

Run 0 smoke test -- NOT research data. Disposable plumbing validation.

Topology: h1 -- s1 -- h2 (LinuxBridge `lxbr`, no controller).
4 interfaces, 2 Ethernet links, 1 end-to-end path.

Traffic: one CBR UDP flow h1 -> h2, 100 pps x 1000 B payload for 10 s.
Expected 1000 packets, 1042000 wire bytes (1042 B/packet incl. UDP+IPv4+Ethernet headers).

Started 2026-09-25T05:44:30.633260+00:00, ended 2026-09-25T05:44:44.398828+00:00.
