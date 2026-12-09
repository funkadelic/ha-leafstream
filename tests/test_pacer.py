"""Frame pacer tests on a fake clock."""

import itertools
from collections.abc import Callable

import pytest

from custom_components.leafstream.pacer import FramePacer


class FakeHandle:
    def __init__(self, due: float, delay: float, callback: Callable[[], None]) -> None:
        self.due = due
        self.delay = delay
        self.callback = callback
        self.cancelled = False
        self.fired = False

    def cancel(self) -> None:
        self.cancelled = True


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0
        self.calls: list[FakeHandle] = []

    def time(self) -> float:
        return self.now

    def call_later(self, delay: float, callback: Callable[[], None], /) -> FakeHandle:
        handle = FakeHandle(self.now + delay, delay, callback)
        self.calls.append(handle)
        return handle

    def advance_to(self, now: float) -> None:
        """Move time forward, running due callbacks late, at the tick that notices them."""
        self.now = now
        for handle in self.calls:
            if not handle.fired and not handle.cancelled and handle.due <= now:
                handle.fired = True
                handle.callback()


def make(max_fps: int = 20) -> tuple[FakeClock, list[bytes], FramePacer]:
    clock = FakeClock()
    out: list[bytes] = []
    return clock, out, FramePacer(clock, out.append, max_fps)


def test_held_while_disabled_then_sent_on_enable() -> None:
    clock, out, pacer = make()
    pacer.submit(b"a")
    assert clock.calls == []
    pacer.enable()
    assert [c.delay for c in clock.calls] == [0.0]
    clock.advance_to(0.0)
    assert out == [b"a"]


def test_second_submit_before_fire_keeps_one_handle() -> None:
    clock, out, pacer = make()
    pacer.enable()
    pacer.submit(b"a")
    pacer.submit(b"b")
    assert len(clock.calls) == 1
    clock.advance_to(0.0)
    assert out == [b"b"]


def test_enable_with_nothing_waiting_schedules_nothing() -> None:
    clock, _, pacer = make()
    pacer.enable()
    assert clock.calls == []
    pacer.stop()
    assert clock.calls == []


@pytest.mark.parametrize(("max_fps", "interval"), [(1, 1.0), (60, 1 / 60)])
def test_interval_boundaries(max_fps: int, interval: float) -> None:
    clock, _, pacer = make(max_fps)
    pacer.enable()
    pacer.submit(b"a")
    clock.advance_to(0.0)
    pacer.submit(b"b")
    assert clock.calls[1].delay == pytest.approx(interval)


@pytest.mark.parametrize(("now", "delay"), [(1.0, 0.0), (0.999, 0.001)])
def test_next_allowed_time_boundary(now: float, delay: float) -> None:
    clock, _, pacer = make(1)
    pacer.enable()
    pacer.submit(b"a")
    clock.advance_to(0.0)
    clock.now = now
    pacer.submit(b"b")
    assert clock.calls[1].delay == pytest.approx(delay, abs=1e-9)


def test_cap_uses_actual_fire_time() -> None:
    clock = FakeClock()
    fired: list[tuple[float, bytes, bytes]] = []
    newest = b""

    def send(frame: bytes) -> None:
        fired.append((clock.now, frame, newest))

    pacer = FramePacer(clock, send, 20)
    pacer.enable()
    for ms in range(1000):
        clock.advance_to(ms / 1000)
        newest = ms.to_bytes(2)
        pacer.submit(newest)
    assert 15 <= len(fired) <= 21
    assert all(frame == latest for _, frame, latest in fired)
    gaps = [b[0] - a[0] for a, b in itertools.pairwise(fired)]
    assert all(gap >= 0.05 - 1e-9 for gap in gaps)
    pacer.stop()


def test_latest_frame_wins() -> None:
    clock, out, pacer = make()
    pacer.enable()
    for frame in (b"a", b"b", b"c"):
        pacer.submit(frame)
    clock.advance_to(0.0)
    assert out == [b"c"]
    assert (pacer.dropped, pacer.sent) == (2, 1)


def test_stop_is_final() -> None:
    clock, out, pacer = make()
    pacer.enable()
    pacer.submit(b"a")
    pacer.stop()
    assert clock.calls[0].cancelled
    pacer.enable()
    pacer.submit(b"b")
    pacer.stop()
    clock.advance_to(10.0)
    assert len(clock.calls) == 1
    assert out == []
    assert pacer.dropped == 0


def test_hold_cancels_pending_send_and_drops_the_frame() -> None:
    clock, out, pacer = make()
    pacer.enable()
    pacer.submit(b"a")
    pacer.hold()
    assert clock.calls[0].cancelled
    clock.advance_to(10.0)
    pacer.enable()
    clock.advance_to(10.0)
    assert out == []


def test_hold_then_enable_sends_again() -> None:
    clock, out, pacer = make()
    pacer.enable()
    pacer.hold()
    pacer.submit(b"a")
    assert len(clock.calls) == 0
    pacer.enable()
    pacer.submit(b"b")
    clock.advance_to(0.0)
    assert out == [b"b"]


def test_stop_after_hold_stays_terminal() -> None:
    clock, out, pacer = make()
    pacer.enable()
    pacer.hold()
    pacer.stop()
    pacer.enable()
    pacer.submit(b"a")
    clock.advance_to(10.0)
    assert (out, clock.calls) == ([], [])


def test_a_fire_that_outlived_its_cancel_sends_nothing() -> None:
    """A stale tick with no frame waiting sends nothing and counts nothing."""
    clock, out, pacer = make()
    pacer.enable()
    pacer.submit(b"a")
    stale = clock.calls[0]
    pacer.hold()
    stale.callback()
    assert out == []
    assert pacer.sent == 0
