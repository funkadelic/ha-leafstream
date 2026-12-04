"""Frame pacer tests on a fake clock."""

from collections.abc import Callable

from custom_components.leafstream.pacer import FramePacer


class FakeHandle:
    def __init__(self) -> None:
        self.cancelled = False

    def cancel(self) -> None:
        self.cancelled = True


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0
        self.calls: list[tuple[float, Callable[[], None], FakeHandle]] = []

    def time(self) -> float:
        return self.now

    def call_later(self, delay: float, callback: Callable[[], None], /) -> FakeHandle:
        handle = FakeHandle()
        self.calls.append((delay, callback, handle))
        return handle


def make(max_fps: int = 20) -> tuple[FakeClock, list[bytes], FramePacer]:
    clock = FakeClock()
    sent: list[bytes] = []
    return clock, sent, FramePacer(clock, sent.append, max_fps)


def test_held_while_disabled_then_sent_on_enable() -> None:
    clock, sent, pacer = make()
    pacer.submit(b"a")
    assert clock.calls == []
    pacer.enable()
    assert [c[0] for c in clock.calls] == [0.0]
    clock.calls[0][1]()
    assert sent == [b"a"]


def test_second_submit_before_fire_keeps_one_handle() -> None:
    clock, sent, pacer = make()
    pacer.enable()
    pacer.submit(b"a")
    pacer.submit(b"b")
    assert len(clock.calls) == 1
    clock.calls[0][1]()
    assert sent == [b"b"]


def test_enable_with_nothing_waiting_schedules_nothing() -> None:
    clock, _, pacer = make()
    pacer.enable()
    assert clock.calls == []
    pacer.stop()
    assert clock.calls == []


def test_stop_cancels_pending_handle_and_drops_frame() -> None:
    clock, sent, pacer = make()
    pacer.enable()
    pacer.submit(b"a")
    pacer.stop()
    assert clock.calls[0][2].cancelled
    assert sent == []
