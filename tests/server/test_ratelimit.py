from server.ratelimit import RequestRate, SlowRequests


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def test_a_client_waits_until_its_bucket_refills_at_the_window_rate() -> None:
    clock = Clock()
    rate = RequestRate(requests=2, window_s=10.0, clock=clock)

    waits = [rate.wait_s("phone") for _ in range(3)]
    clock.now = 5.0

    assert waits == [0.0, 0.0, 5.0]
    assert rate.wait_s("phone") == 0.0
    assert rate.wait_s("phone") == 5.0


def test_each_client_has_its_own_bucket() -> None:
    rate = RequestRate(requests=1, window_s=10.0, clock=Clock())

    assert rate.wait_s("phone") == 0.0
    assert rate.wait_s("laptop") == 0.0
    assert rate.wait_s("phone") > 0.0


def test_the_least_recently_seen_client_is_forgotten_past_the_tracked_limit() -> None:
    rate = RequestRate(requests=1, window_s=10.0, clock=Clock(), max_clients=2)

    for client in ("a", "b", "c"):
        assert rate.wait_s(client) == 0.0

    assert rate.wait_s("c") > 0.0
    assert rate.wait_s("a") == 0.0


def test_slow_requests_are_counted_per_client_and_freed_when_they_end() -> None:
    slow = SlowRequests(limit=2)

    assert slow.enter("phone")
    assert slow.enter("phone")
    assert not slow.enter("phone")
    assert slow.enter("laptop")
    slow.leave("phone")
    assert slow.enter("phone")
