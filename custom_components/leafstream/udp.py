"""UDP endpoints plus the one DDP listener every entry shares."""

import asyncio
import contextlib
import logging
from collections.abc import Callable
from typing import Final

from homeassistant.core import HomeAssistant
from homeassistant.util.hass_dict import HassKey

from . import const  # module access: tests patch const.DEFAULT_PORT
from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

LISTEN_HOST: Final = "0.0.0.0"  # WLED is another host on the LAN.
CLOSE_TIMEOUT: Final = 1.0

type DatagramHandler = Callable[[bytes, tuple[str, int]], None]


class _Protocol(asyncio.DatagramProtocol):
    def __init__(self, on_datagram: DatagramHandler | None = None) -> None:
        self._on_datagram = on_datagram
        self._failing: set[str] = set()
        self.errors = 0
        self.closed: asyncio.Future[None] = asyncio.get_running_loop().create_future()

    def fail(self, kind: str) -> None:
        """Count a failure; warn on the first of a streak, debug after."""
        self.errors += 1
        level = logging.DEBUG if kind in self._failing else logging.WARNING
        self._failing.add(kind)
        _LOGGER.log(level, "UDP %s failed", kind, exc_info=True)

    def ok(self, kind: str) -> None:
        """End the failure streak for kind."""
        self._failing.discard(kind)

    def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
        if self._on_datagram is None:
            return
        try:
            self._on_datagram(data, addr)
        except Exception:
            self.fail("datagram callback")
        else:
            self.ok("datagram callback")

    def error_received(self, exc: Exception) -> None:
        self.errors += 1
        _LOGGER.debug("UDP error received: %s", exc)

    def connection_lost(self, exc: Exception | None) -> None:
        self.closed.set_result(None)


class UdpEndpoint:
    """An open datagram transport and its protocol."""

    def __init__(self, transport: asyncio.DatagramTransport, protocol: _Protocol) -> None:
        self._transport = transport
        self._protocol = protocol

    @property
    def errors(self) -> int:
        """Callback, send and socket errors seen so far."""
        return self._protocol.errors

    def send(self, data: bytes) -> bool:
        """Send one datagram to the connected peer; failures are counted and return False, not raised."""
        try:
            self._transport.sendto(data)
        except OSError:
            self._protocol.fail("send")
            return False
        self._protocol.ok("send")
        return True

    async def close(self) -> None:
        """Close the transport and wait up to CLOSE_TIMEOUT for the socket to be released."""
        if self._protocol.closed.done():
            return
        self._transport.close()
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(asyncio.shield(self._protocol.closed), CLOSE_TIMEOUT)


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


class SharedListener:
    """The DDP listener, opened by the first subscriber and closed after the last leaves."""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._subscribers: dict[DatagramHandler, None] = {}  # insertion-ordered; doubles as the refcount
        self._endpoint: UdpEndpoint | None = None

    @property
    def held(self) -> bool:
        """Whether the listener is open."""
        return self._endpoint is not None

    async def acquire(self, on_datagram: DatagramHandler) -> UdpEndpoint:
        """Subscribe, binding the port first if nobody holds it; OSError leaves nothing subscribed."""
        async with self._lock:
            if self._endpoint is None:
                self._endpoint = await open_listener(const.DEFAULT_PORT, self._fan_out)
            self._subscribers[on_datagram] = None
            return self._endpoint

    async def release(self, on_datagram: DatagramHandler) -> None:
        """Unsubscribe at once, then close the port if that was the last subscriber."""
        self._subscribers.pop(on_datagram, None)
        async with self._lock:
            self._subscribers.pop(on_datagram, None)  # again: an acquire in flight may have subscribed it meanwhile
            if self._subscribers or self._endpoint is None:
                return
            await self._endpoint.close()
            self._endpoint = None  # only now, so a config flow never probes a port still closing

    def _fan_out(self, data: bytes, addr: tuple[str, int]) -> None:
        """Deliver to every subscriber; the first failure is re-raised after the rest, so the endpoint counts it."""
        failure: Exception | None = None
        for on_datagram in tuple(self._subscribers):
            try:
                on_datagram(data, addr)
            except Exception as err:
                if failure is None:
                    failure = err
                else:
                    _LOGGER.exception("DDP subscriber failed")
        if failure is not None:
            raise failure


DDP_LISTENER: HassKey[SharedListener] = HassKey(f"{DOMAIN}_ddp_listener")


def ddp_listener(hass: HomeAssistant) -> SharedListener:
    """The install-wide DDP listener registry."""
    if (listener := hass.data.get(DDP_LISTENER)) is None:
        listener = hass.data[DDP_LISTENER] = SharedListener()
    return listener
