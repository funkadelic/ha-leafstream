"""Loopback socket tests for the UDP endpoints."""

import asyncio
import logging

import pytest

from custom_components.leafstream import const, udp
from custom_components.leafstream.pacer import FramePacer
from custom_components.leafstream.udp import SharedListener, UdpEndpoint, _Protocol, open_listener, open_sender

from .conftest import port_of

pytestmark = pytest.mark.usefixtures("socket_enabled")


class FlakyTransport:
    """Transport stub whose sendto fails on demand."""

    def __init__(self) -> None:
        self.fail = True

    def sendto(self, data: bytes) -> None:
        if self.fail:
            raise OSError("refused")


async def test_datagram_crosses_listener_pacer_and_sender() -> None:
    loop = asyncio.get_running_loop()
    arrived: asyncio.Future[bytes] = loop.create_future()
    receiver = await open_listener(0, lambda data, addr: arrived.set_result(data))
    sender = await open_sender("127.0.0.1", port_of(receiver))
    pacer = FramePacer(loop, sender.send, 50)
    pacer.enable()
    source = await open_listener(0, lambda data, addr: pacer.submit(data))
    plain = await open_sender("127.0.0.1", port_of(source))
    try:
        plain.send(b"frame")
        async with asyncio.timeout(1):
            assert await arrived == b"frame"
    finally:
        pacer.stop()
        for endpoint in (plain, source, sender, receiver):
            await endpoint.close()


async def test_protocol_without_handler_ignores_datagrams(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    protocol = _Protocol()
    protocol.datagram_received(b"x", ("127.0.0.1", 1))
    assert protocol.errors == 0
    assert caplog.text == ""


async def test_callback_error_is_contained(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG, logger="custom_components.leafstream.udp")
    done: asyncio.Future[None] = asyncio.get_running_loop().create_future()

    def handler(data: bytes, addr: tuple[str, int]) -> None:
        if data.startswith(b"bad"):
            raise ValueError("boom")
        if data == b"end":
            done.set_result(None)

    listener = await open_listener(0, handler)
    sender = await open_sender("127.0.0.1", port_of(listener))
    try:
        for data in (b"bad1", b"bad2", b"ok", b"bad3", b"end"):
            sender.send(data)
        async with asyncio.timeout(1):
            await done
        assert listener.errors == 3
        records = [r for r in caplog.records if r.msg == "UDP %s failed"]
        assert [r.levelno for r in records] == [logging.WARNING, logging.DEBUG, logging.WARNING]
    finally:
        await sender.close()
        await listener.close()


async def test_send_oserror_is_counted(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG, logger="custom_components.leafstream.udp")
    transport = FlakyTransport()
    endpoint = UdpEndpoint(transport, _Protocol())  # type: ignore[arg-type]
    assert endpoint.send(b"x") is False
    assert endpoint.send(b"x") is False
    assert endpoint.errors == 2
    transport.fail = False
    assert endpoint.send(b"x") is True
    transport.fail = True
    endpoint.send(b"x")
    assert endpoint.errors == 3
    levels = [r.levelno for r in caplog.records if r.msg == "UDP %s failed"]
    assert levels == [logging.WARNING, logging.DEBUG, logging.WARNING]


async def test_error_received_is_counted(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG, logger="custom_components.leafstream.udp")
    sender = await open_sender("127.0.0.1", 9)
    try:
        sender._protocol.error_received(ConnectionRefusedError("refused"))
        sender._protocol.error_received(ConnectionRefusedError("refused"))
        assert sender.errors == 2
        assert any(r.levelno == logging.DEBUG and "refused" in r.getMessage() for r in caplog.records)
    finally:
        await sender.close()


async def test_close_is_idempotent_and_frees_port() -> None:
    listener = await open_listener(0, lambda data, addr: None)
    port = port_of(listener)
    await listener.close()
    await listener.close()
    again = await open_listener(port, lambda data, addr: None)
    await again.close()


async def test_taken_port_raises_oserror() -> None:
    first = await open_listener(0, lambda data, addr: None)
    try:
        with pytest.raises(OSError):
            await open_listener(port_of(first), lambda data, addr: None)
    finally:
        await first.close()


async def test_close_gives_up_when_the_socket_never_confirms(monkeypatch: pytest.MonkeyPatch) -> None:
    """A transport that never reports connection_lost cannot hold close() past CLOSE_TIMEOUT."""
    monkeypatch.setattr(udp, "CLOSE_TIMEOUT", 0.05)

    class SilentTransport:
        def close(self) -> None:
            pass

    endpoint = UdpEndpoint(SilentTransport(), _Protocol())  # type: ignore[arg-type]
    async with asyncio.timeout(2):
        await endpoint.close()


def recorder() -> tuple[asyncio.Queue[bytes], udp.DatagramHandler]:
    """A subscriber that queues what it receives."""
    queue: asyncio.Queue[bytes] = asyncio.Queue()
    return queue, lambda data, addr: queue.put_nowait(data)


async def next_of(queue: asyncio.Queue[bytes], wait: float = 1.0) -> bytes:
    """The next datagram a recorder got, or TimeoutError."""
    async with asyncio.timeout(wait):
        return await queue.get()


async def test_shared_listener_opens_once_and_closes_after_the_last_release() -> None:
    """Both subscribers share one bind; the port frees only after the last release."""
    shared = SharedListener()
    (a, on_a), (b, on_b) = recorder(), recorder()
    endpoint = await shared.acquire(on_a)
    assert await shared.acquire(on_b) is endpoint
    assert port_of(endpoint) == const.DEFAULT_PORT
    sender = await open_sender("127.0.0.1", const.DEFAULT_PORT)
    try:
        sender.send(b"one")
        assert (await next_of(a), await next_of(b)) == (b"one", b"one")
        await shared.release(on_a)
        assert shared.held
        sender.send(b"two")
        assert await next_of(b) == b"two"
        with pytest.raises(TimeoutError):
            await next_of(a, 0.1)
        await shared.release(on_b)
        assert not shared.held
        assert endpoint._protocol.closed.done()
    finally:
        await sender.close()
    again = await open_listener(const.DEFAULT_PORT, lambda data, addr: None)
    await again.close()


async def test_concurrent_acquires_bind_once() -> None:
    """Two entries starting together get the same endpoint, not a second bind."""
    shared = SharedListener()
    (_, on_a), (_, on_b) = recorder(), recorder()
    first, second = await asyncio.gather(shared.acquire(on_a), shared.acquire(on_b))
    assert first is second
    await shared.release(on_a)
    await shared.release(on_b)
    assert not shared.held


async def test_a_failed_bind_leaves_nothing_subscribed() -> None:
    """A taken port raises and leaves no count behind to keep a later listener open."""
    shared = SharedListener()
    _, on_a = recorder()
    holder = await open_listener(const.DEFAULT_PORT, lambda data, addr: None)
    try:
        with pytest.raises(OSError):
            await shared.acquire(on_a)
        assert not shared.held
        assert not shared._subscribers
    finally:
        await holder.close()
    await shared.acquire(on_a)
    await shared.release(on_a)
    assert not shared.held


async def test_a_raising_subscriber_does_not_starve_the_others() -> None:
    """Every subscriber still gets each datagram, and each failure counts against the failing subscriber only."""
    shared = SharedListener()
    queue, on_b = recorder()

    def broken(data: bytes, addr: tuple[str, int]) -> None:
        raise ValueError("boom")

    endpoint = await shared.acquire(broken)
    await shared.acquire(on_b)
    sender = await open_sender("127.0.0.1", port_of(endpoint))
    try:
        for data in (b"1", b"2", b"3"):
            sender.send(data)
        assert [await next_of(queue) for _ in range(3)] == [b"1", b"2", b"3"]
        assert (shared.callback_errors(broken), shared.callback_errors(on_b), endpoint.errors) == (3, 0, 0)
    finally:
        await sender.close()
        await shared.release(broken)
        await shared.release(on_b)


async def test_releasing_an_unknown_callback_keeps_the_listener_open() -> None:
    """A stray release neither closes the port under a subscriber nor fails on a fresh registry."""
    _, stray = recorder()
    await SharedListener().release(stray)
    shared = SharedListener()
    _, on_a = recorder()
    await shared.acquire(on_a)
    await shared.release(stray)
    assert shared.held
    await shared.release(on_a)
    assert not shared.held


async def test_the_listener_stays_held_until_its_socket_closes(monkeypatch: pytest.MonkeyPatch) -> None:
    """A config flow submitted mid-close must not probe the port Leafstream is still releasing."""
    shared = SharedListener()
    _, on_a = recorder()
    endpoint = await shared.acquire(on_a)
    held_while_closing: list[bool] = []
    close = endpoint.close

    async def watched_close() -> None:
        held_while_closing.append(shared.held)
        await close()

    monkeypatch.setattr(endpoint, "close", watched_close)
    await shared.release(on_a)
    assert held_while_closing == [True]
    assert not shared.held


async def test_every_failing_subscriber_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    """Both failures on one datagram are counted and logged against their own subscriber."""
    shared = SharedListener()

    def broken(data: bytes, addr: tuple[str, int]) -> None:
        raise ValueError("boom")

    def also_broken(data: bytes, addr: tuple[str, int]) -> None:
        raise KeyError("bang")

    queue, on_c = recorder()  # same fan-out call, so both failures are in once it hears the datagram
    endpoint = await shared.acquire(broken)
    await shared.acquire(also_broken)
    await shared.acquire(on_c)
    sender = await open_sender("127.0.0.1", port_of(endpoint))
    try:
        with caplog.at_level(logging.DEBUG, logger=udp.__name__):
            sender.send(b"x")
            await next_of(queue)
        assert (shared.callback_errors(broken), shared.callback_errors(also_broken), endpoint.errors) == (1, 1, 0)
        failed = [r for r in caplog.records if r.msg == "UDP %s failed" and r.levelno == logging.WARNING]
        assert [("boom" in (r.exc_text or ""), "bang" in (r.exc_text or "")) for r in failed] == [(True, False), (False, True)]
    finally:
        await sender.close()
        await shared.release(broken)
        await shared.release(also_broken)
        await shared.release(on_c)


async def test_a_release_racing_an_acquire_leaves_nothing_subscribed(monkeypatch: pytest.MonkeyPatch) -> None:
    """A stop that lands while the first bind is still in flight must still free the port."""
    shared = SharedListener()
    _, on_a = recorder()
    binding = asyncio.Event()
    real_open = udp.open_listener

    async def slow_open(port: int, on_datagram: udp.DatagramHandler) -> UdpEndpoint:
        binding.set()
        await asyncio.sleep(0)  # let the release queue on the lock while this bind holds it
        return await real_open(port, on_datagram)

    monkeypatch.setattr(udp, "open_listener", slow_open)
    acquiring = asyncio.create_task(shared.acquire(on_a))
    await binding.wait()
    await shared.release(on_a)
    await acquiring
    assert not shared.held
    assert not shared._subscribers
