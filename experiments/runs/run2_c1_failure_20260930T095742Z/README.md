# run2_c1_failure_20260930T095742Z

CALIBRATION run -- not research data.

Topology: diamond_plus_run2_c1_failure (kind=routed_static)
5 routers, 5 hosts, 6 core links; routing profile primary_r2.

Warm-up 30 s (traffic flowing, NOT measured), then 300 s measured; total traffic 330 s.

Flows (expectations are for the MEASUREMENT WINDOW only):
  A: h1:5101 -> h3:5001  500 pps x 1000 B  = 4,168,000 bps wire; 150,000 packets in-window, 15,000 excluded as warm-up; links ['c1', 'c2']
  B: h2:5102 -> h4:5002  250 pps x 1000 B  = 2,084,000 bps wire; 75,000 packets in-window, 7,500 excluded as warm-up; links ['c1', 'c2']
  C: h5:5103 -> h3:5003  375 pps x 1000 B  = 3,126,000 bps wire; 112,500 packets in-window, 11,250 excluded as warm-up; links ['c4']
  link c1 = A+B: 6,252,000 bps, utilization 0.3126
  link c2 = A+B: 6,252,000 bps, utilization 0.3126
  link c4 = C: 3,126,000 bps, utilization 0.3126

Started 2026-09-30T09:57:42.744855+00:00, ended 2026-09-30T10:04:48.272120+00:00.
