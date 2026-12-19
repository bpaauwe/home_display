"""Thread-safe store of the values the display shows.

The ISY thread writes values; each browser connected over Server-Sent
Events gets its own queue and receives only values that changed.
"""

import queue
import threading


class StateStore:
    def __init__(self):
        self._lock = threading.Lock()
        self._values = {}
        self._subscribers = set()

    def snapshot(self):
        with self._lock:
            return dict(self._values)

    def get(self, key, default=None):
        with self._lock:
            return self._values.get(key, default)

    def update(self, changes):
        """Merge a dict of key -> value. Only real changes are published."""
        with self._lock:
            changed = {k: v for k, v in changes.items() if self._values.get(k) != v}
            if not changed:
                return {}
            self._values.update(changed)
            subscribers = list(self._subscribers)
        for q in subscribers:
            try:
                q.put_nowait(changed)
            except queue.Full:
                # A stalled browser: drop it; it reconnects and gets a snapshot.
                self.unsubscribe(q)
        return changed

    def subscribe(self):
        q = queue.Queue(maxsize=500)
        with self._lock:
            self._subscribers.add(q)
        return q

    def unsubscribe(self, q):
        with self._lock:
            self._subscribers.discard(q)
