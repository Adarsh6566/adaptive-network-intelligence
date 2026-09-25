# run0tc_calib_20260925T062749Z

Run 0 smoke test -- NOT research data. Disposable plumbing validation.

Topology: h1 -- s1 -- h2 (LinuxBridge `lxbr`, no controller).
4 interfaces, 2 Ethernet links, 1 end-to-end path.

Traffic: one CBR UDP flow h1 -> h2, 500 pps x 1000 B payload for 60 s.
Expected 30000 packets, 31260000 wire bytes (1042 B/packet incl. UDP+IPv4+Ethernet headers).

Started 2026-09-25T06:27:49.263114+00:00, ended 2026-09-25T06:28:53.965742+00:00.
