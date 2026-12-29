"""Best-effort limits for the open demo. Held in memory, so each server instance counts separately."""
import time
from collections import defaultdict, deque


class Limiter:
    def __init__(self, per_visitor=6, overall=10, window=60, clock=time.monotonic):
        self.per_visitor, self.overall, self.window, self.clock = per_visitor, overall, window, clock
        self.all = deque()
        self.visitors = defaultdict(deque)

    def allow(self, visitor):
        now = self.clock()
        for key in [k for k, times in self.visitors.items() if times[-1] <= now - self.window]:
            del self.visitors[key]
        mine = self.visitors[visitor]
        for times in (self.all, mine):
            while times and times[0] <= now - self.window:
                times.popleft()
        if len(mine) >= self.per_visitor or len(self.all) >= self.overall:
            if not mine:
                del self.visitors[visitor]
            return False
        self.all.append(now)
        mine.append(now)
        return True
