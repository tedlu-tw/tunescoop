from tunescoop.session.dedupe import Deduper


class FakeClock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def test_repeat_within_window_and_sliding():
    clock = FakeClock()
    d = Deduper(180, clock)
    assert not d.is_repeat("k")
    d.mark_seen("k")
    clock.now = 170
    assert d.is_repeat("k")
    d.mark_seen("k")  # still playing: window restarts
    clock.now = 340
    assert d.is_repeat("k")
    clock.now = 520.1
    assert not d.is_repeat("k")


def test_added_tracks_are_remembered_after_the_window():
    clock = FakeClock()
    d = Deduper(180, clock)
    d.mark_added("k")
    assert d.is_repeat("k")
    clock.now = 1000
    assert not d.is_repeat("k")
    assert d.was_added("k")
    assert not d.was_added("other")
