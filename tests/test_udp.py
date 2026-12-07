"""Loopback socket tests for the UDP endpoints."""

import asyncio
import logging

import pytest

from custom_components.leafstream import udp
from custom_components.leafstream.pacer import FramePacer
from custom_components.leafstream.udp import UdpEndpoint, _Protocol, open_listener, open_sender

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
