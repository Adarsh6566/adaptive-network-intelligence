# run0tc_calib_20260925T064013Z

Run 0 smoke test -- NOT research data. Disposable plumbing validation.

Topology: h1 -- s1 -- h2 (LinuxBridge `lxbr`, no controller).
4 interfaces, 2 Ethernet links, 1 end-to-end path.

Traffic: one CBR UDP flow h1:5101 -> h2:5001, 500 pps x 1000 B payload.
Warm-up 30 s (traffic flowing, NOT measured) then 60 s measured; total traffic 90 s.
Expected inside the measurement window: 30000 packets, 31260000 wire bytes (1042 B/packet incl. UDP+IPv4+Ethernet headers).
Additionally generated during warm-up and excluded: 15000 packets.

Started 2026-09-25T06:40:13.860938+00:00, ended 2026-09-25T06:41:49.119404+00:00.
