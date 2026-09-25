# run0_shakeout_20260925T063758Z

Run 0 smoke test -- NOT research data. Disposable plumbing validation.

Topology: h1 -- s1 -- h2 (LinuxBridge `lxbr`, no controller).
4 interfaces, 2 Ethernet links, 1 end-to-end path.

Traffic: one CBR UDP flow h1:5101 -> h2:5001, 100 pps x 1000 B payload.
Warm-up 5 s (traffic flowing, NOT measured) then 10 s measured; total traffic 15 s.
Expected inside the measurement window: 1000 packets, 1042000 wire bytes (1042 B/packet incl. UDP+IPv4+Ethernet headers).
Additionally generated during warm-up and excluded: 500 packets.

Started 2026-09-25T06:37:58.799750+00:00, ended 2026-09-25T06:38:18.970193+00:00.
