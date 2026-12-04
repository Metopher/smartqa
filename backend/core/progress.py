"""Live progress messages for each run, shared between the agents and the API.

Agents call report(run_id, ...) as they work; the API's /events stream reads
them with events_since(). Messages are kept in memory (they are only needed
while someone is watching) and also printed to the terminal.

WORKFLOW: every step reports here; api/main.py streams it to the browser.
"""

import threading
import time

_events = {}            # run_id -> list of event dicts
_lock = threading.Lock()


def report(run_id, message, step=None, kind="log"):
    """Record one progress message for a run, e.g. report(3, "Wrote 4 tests", "design")."""
    event = {"time": time.time(), "kind": kind, "step": step, "message": message}
    with _lock:
        _events.setdefault(run_id, []).append(event)
    print(f"[run {run_id}] {step or ''} {message}", flush=True)


def events_since(run_id, index):
    """Return the run's events from position `index` onwards (for streaming)."""
    with _lock:
        return list(_events.get(run_id, [])[index:])
