"""Per-client request budgets kept in memory: a token bucket for the request rate and a count of
slow requests in flight."""

import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass

# Past this many addresses the least recently seen bucket is dropped, so a client cycling through
# addresses cannot grow memory; a dropped client only starts again with a full bucket.
MAX_CLIENTS = 1024


@dataclass
class _Bucket:
    tokens: float
    updated: float


class RequestRate:
    """At most `requests` per `window_s` for each client, refilled continuously."""

    def __init__(self, requests: int, window_s: float,
                 clock: Callable[[], float] = time.monotonic,
                 max_clients: int = MAX_CLIENTS) -> None:
        self.capacity = float(requests)
        self.per_second = requests / window_s
        self.clock = clock
        self.max_clients = max_clients
        self.buckets: OrderedDict[str, _Bucket] = OrderedDict()

    def wait_s(self, client: str) -> float:
        """0 when the request may go ahead (and is counted), else seconds until it may."""
        now = self.clock()
        bucket = self.buckets.pop(client, None) or _Bucket(self.capacity, now)
        bucket.tokens = min(self.capacity,
                            bucket.tokens + (now - bucket.updated) * self.per_second)
        bucket.updated = now
        self.buckets[client] = bucket
        if len(self.buckets) > self.max_clients:
            self.buckets.popitem(last=False)
        if bucket.tokens >= 1:
            bucket.tokens -= 1
            return 0.0
        return (1 - bucket.tokens) / self.per_second


class SlowRequests:
    """At most `limit` slow requests running at once for each client."""

    def __init__(self, limit: int) -> None:
        self.limit = limit
        self.running: dict[str, int] = {}

    def enter(self, client: str) -> bool:
        count = self.running.get(client, 0)
        if count >= self.limit:
            return False
        self.running[client] = count + 1
        return True

    def leave(self, client: str) -> None:
        count = self.running[client] - 1
        if count:
            self.running[client] = count
        else:
            del self.running[client]
