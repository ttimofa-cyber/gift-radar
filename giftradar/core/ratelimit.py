"""Антиспам: лимит уведомлений на пользователя и защита от повторов."""
from __future__ import annotations
import time
from collections import defaultdict, deque


class SlidingLimiter:
    def __init__(self, max_events: int, per_seconds: float, clock=time.monotonic):
        self.max, self.per, self.clock = max_events, per_seconds, clock
        self._ev: dict[int, deque] = defaultdict(deque)

    def allow(self, key: int) -> bool:
        now, q = self.clock(), self._ev[key]
        while q and now - q[0] > self.per:
            q.popleft()
        if len(q) >= self.max:
            return False
        q.append(now)
        return True
