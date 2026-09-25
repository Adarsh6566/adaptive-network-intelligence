"""Ground-truth event log (events.jsonl).

Run 0 injects no network events, but the file is still written and still contains
run_start / run_end. Three reasons:
  - An absent file is ambiguous ("no events" vs "the logger failed").
  - The markers are the authoritative run boundaries on the SAME clock as packet
    timestamps and counter samples. Process start time and shell "now" are not.
  - It exercises the code path before a run we care about uses it.
"""

import json
import time
from datetime import datetime, timezone
from pathlib import Path


class EventLog:
    def __init__(self, path: Path, t0_monotonic: float):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._t0 = t0_monotonic
        self._n = 0
        # Truncate: a run directory is written once.
        self.path.write_text("", encoding="utf-8")

    def emit(self, event_type: str, **params) -> dict:
        self._n += 1
        rec = {
            "event_id": f"e{self._n:04d}",
            "event": event_type,
            "t_wall_utc": datetime.now(timezone.utc).isoformat(),
            "t_run_s": round(time.monotonic() - self._t0, 6),
            "params": params,
        }
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec) + "\n")
        return rec
