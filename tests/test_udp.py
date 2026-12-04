"""Loopback socket tests for the UDP endpoints."""

import asyncio

import pytest

from custom_components.leafstream.pacer import FramePacer
from custom_components.leafstream.udp import UdpEndpoint, _Protocol, open_listener, open_sender

pytestmark = pytest.mark.usefixtures("socket_enabled")


def port_of(endpoint: UdpEndpoint) -> int:
    return int(endpoint._transport.get_extra_info("sockname")[1])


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


async def test_protocol_without_handler_ignores_datagrams() -> None:
    _Protocol().datagram_received(b"x", ("127.0.0.1", 1))
