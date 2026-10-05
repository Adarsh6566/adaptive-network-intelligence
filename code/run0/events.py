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
            # Mirror of "event". The original key stays because validate_run1.py and
            # every existing artifact already read it; "event_type" is added because
            # that is the unambiguous name for the field a change detector will later
            # be scored against. Renaming would silently break past artifacts.
            "event_type": event_type,
            "t_wall_utc": datetime.now(timezone.utc).isoformat(),
            "t_run_s": round(time.monotonic() - self._t0, 6),
            "params": params,
        }
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec) + "\n")
        return rec


# ---------------------------------------------------------------------------
# Scheduled interventions (added for the first controlled-event experiment).
#
# Until now every event in events.jsonl was a PHASE MARKER emitted inline by the
# runner. This adds the other kind: a deliberate change to the network, fired at
# a configured offset, recorded as ground truth because we caused it.
#
# Deadlines are absolute monotonic instants computed once from the measurement
# window open, never "sleep N seconds" accumulated per tick -- drift across a
# 300 s run would otherwise put the event in a different 10 s bin than the label
# claims, which is exactly the kind of quiet error this project exists to avoid.
# ---------------------------------------------------------------------------


class EventScheduler:
    """Fires configured interventions at absolute offsets from the window open.

    The runner's wait loop already polls for capture and generator death; this
    plugs into it rather than adding a second timing mechanism. `next_deadline()`
    lets that loop shorten its sleep so an event fires within milliseconds of its
    scheduled instant instead of at the next 0.5 s tick.
    """

    def __init__(self, schedule: list, t_zero_monotonic: float, actions: dict, log: "EventLog"):
        self.actions = actions
        self.log = log
        self._t0 = t_zero_monotonic
        self.items = []
        for i, spec in enumerate(sorted(schedule or [], key=lambda s: float(s["at_s"]))):
            self.items.append({
                "index": i,
                "at_s": float(spec["at_s"]),
                "deadline": t_zero_monotonic + float(spec["at_s"]),
                "spec": spec,
                "fired": False,
                "result": None,
            })

    def next_deadline(self):
        for it in self.items:
            if not it["fired"]:
                return it["deadline"]
        return None

    def fire_due(self, now_monotonic: float) -> list:
        fired = []
        for it in self.items:
            if it["fired"] or now_monotonic < it["deadline"]:
                continue
            spec = it["spec"]
            action = spec["action"]
            fn = self.actions.get(action)
            t_actual = time.monotonic()
            if fn is None:
                it["result"] = {"status": "no_such_action", "action": action}
            else:
                try:
                    it["result"] = fn(spec)
                except Exception as exc:                            # noqa: BLE001
                    it["result"] = {"status": "error", "error": str(exc)}
            t_done = time.monotonic()
            it["fired"] = True
            # scheduled / requested / completed are three different instants and all
            # three are recorded.
            #
            # An earlier version recorded only `actual_offset_s`, taken BEFORE the
            # action ran, under a comment claiming it was "the instant the
            # intervention HAPPENED, not the instant it was requested". It was the
            # latter. `fail_link()` issues two `ip link set down` calls in two
            # namespaces, so the event occupies an interval, and a label that names
            # only its leading edge understates when the network actually changed.
            #
            # actual_offset_s keeps its original meaning so past artifacts stay
            # comparable; completed_offset_s and action_duration_ms make the width of
            # that interval explicit instead of leaving a future change detector to be
            # scored against a boundary nobody measured.
            rec = self.log.emit(
                action,
                scheduled_at_s=it["at_s"],
                actual_offset_s=round(t_actual - self._t0, 6),
                completed_offset_s=round(t_done - self._t0, 6),
                action_duration_ms=round((t_done - t_actual) * 1000.0, 3),
                firing_error_ms=round((t_actual - it["deadline"]) * 1000.0, 3),
                result=it["result"],
                **{k: v for k, v in spec.items() if k not in ("at_s", "action")},
            )
            fired.append(rec)
        return fired

    def summary(self) -> list:
        return [{"at_s": it["at_s"], "action": it["spec"]["action"],
                 "fired": it["fired"], "result": it["result"]} for it in self.items]

    @property
    def all_fired(self) -> bool:
        return all(it["fired"] for it in self.items)
