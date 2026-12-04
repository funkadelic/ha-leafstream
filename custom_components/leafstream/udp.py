"""Non-blocking UDP listener and connected sender."""

import asyncio
from collections.abc import Callable
from typing import Final

LISTEN_HOST: Final = "0.0.0.0"  # WLED is another host on the LAN.

type DatagramHandler = Callable[[bytes, tuple[str, int]], None]


class _Protocol(asyncio.DatagramProtocol):
    def __init__(self, on_datagram: DatagramHandler | None = None) -> None:
        self._on_datagram = on_datagram
        self.closed: asyncio.Future[None] = asyncio.get_running_loop().create_future()

    def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
        if self._on_datagram is not None:
            self._on_datagram(data, addr)

    def connection_lost(self, exc: Exception | None) -> None:
        self.closed.set_result(None)


class UdpEndpoint:
    """An open datagram transport and its protocol."""

    def __init__(self, transport: asyncio.DatagramTransport, protocol: _Protocol) -> None:
        self._transport = transport
        self._protocol = protocol

    def send(self, data: bytes) -> None:
        """Send one datagram to the connected peer."""
        self._transport.sendto(data)

    async def close(self) -> None:
        """Close the transport and wait until the socket is released."""
        self._transport.close()
        await self._protocol.closed


async def open_listener(port: int, on_datagram: DatagramHandler) -> UdpEndpoint:
    """Bind a listener; OSError propagates when the port is taken."""
    transport, protocol = await asyncio.get_running_loop().create_datagram_endpoint(
        lambda: _Protocol(on_datagram), local_addr=(LISTEN_HOST, port)
    )
    return UdpEndpoint(transport, protocol)


async def open_sender(host: str, port: int) -> UdpEndpoint:
    """Open a datagram socket connected to host:port."""
    transport, protocol = await asyncio.get_running_loop().create_datagram_endpoint(_Protocol, remote_addr=(host, port))
    return UdpEndpoint(transport, protocol)
