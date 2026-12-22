"""In-process counters and timing samples for the public /status page.

Everything here is measured, never estimated."""
from __future__ import annotations

import time
from collections import Counter, deque


def percentile(values, p: float) -> float | None:
    if not values:
        return None
    s = sorted(values)
    k = min(len(s) - 1, max(0, round(p / 100 * (len(s) - 1))))
    return round(s[k], 1)


class Metrics:
    def __init__(self) -> None:
        self.started = time.time()
        # ms from "ball created" (before the DB write) to "written to this fan's socket"
        self.delivery_ms: deque[float] = deque(maxlen=5000)
        self.save_ms: deque[float] = deque(maxlen=500)
        self.ball_times: dict[str, deque[float]] = {}
        self.counters: Counter = Counter()
        # sequence problems reported by clients (gaps they had to repair, duplicates they ignored)
        self.client_reports = 0
        self.client_gaps = 0
        self.client_dupes = 0
        self.client_unrepaired = 0
        self.consistency: dict | None = None

    def ball_bowled(self, match_id: str) -> None:
        self.ball_times.setdefault(match_id, deque(maxlen=200)).append(time.time())

    def ball_gaps(self, match_id: str) -> dict:
        t = list(self.ball_times.get(match_id, ()))
        gaps = [(b - a) * 1000 for a, b in zip(t, t[1:])]
        recent = [x for x in t if x > time.time() - 60]
        return {
            "ballsLastMinute": len(recent),
            "avgGapMs": round(sum(gaps) / len(gaps)) if gaps else None,
            "maxGapMs": round(max(gaps)) if gaps else None,
        }

    def delivery(self) -> dict:
        d = list(self.delivery_ms)
        return {
            "samples": len(d),
            "p50Ms": percentile(d, 50),
            "p95Ms": percentile(d, 95),
            "p99Ms": percentile(d, 99),
            "maxMs": round(max(d), 1) if d else None,
            "under1sPct": round(100 * sum(1 for x in d if x < 1000) / len(d), 2) if d else None,
            "dbSaveP95Ms": percentile(list(self.save_ms), 95),
        }


metrics = Metrics()


class SlidingWindowLimiter:
    """At most `limit` events per `window` seconds per key (in memory, one process)."""

    def __init__(self, limit: int, window: float) -> None:
        self.limit, self.window = limit, window
        self.events: dict[object, deque[float]] = {}

    def hit(self, key: object) -> float:
        """Record an attempt. Returns 0 if allowed, else seconds until the next slot frees."""
        now = time.monotonic()
        q = self.events.setdefault(key, deque())
        while q and q[0] <= now - self.window:
            q.popleft()
        if len(q) >= self.limit:
            return round(q[0] + self.window - now, 2)
        q.append(now)
        return 0.0

    def count(self, key: object) -> None:
        """Record an event that must count against the limit (e.g. a blocked message)."""
        self.events.setdefault(key, deque()).append(time.monotonic())
