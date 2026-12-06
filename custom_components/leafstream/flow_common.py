"""Helpers the config and options flows share."""

from .udp import open_listener


async def port_free(port: int) -> bool:
    """Whether the UDP port can be bound right now; the probe socket is closed at once."""
    try:
        probe = await open_listener(port, lambda data, addr: None)
    except OSError:
        return False
    await probe.close()
    return True
