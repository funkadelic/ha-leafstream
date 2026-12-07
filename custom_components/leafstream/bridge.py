"""Wires DDP in, the pacer and the frame builder, and extControl out."""

import logging
from enum import StrEnum
from typing import TYPE_CHECKING, Final

from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant

from .client import NanoleafClient
from .const import KEYFRAME_INTERVAL
from .ddp import DdpAssembler
from .delta import DeltaEncoder
from .enabler import StreamEnabler
from .frame import build_datagrams, gamma_lut
from .idle import IDLE_TIMEOUT, IdleTimer
from .issues import NoFramesWatch
from .mapping import Mapper
from .pacer import FramePacer
from .recovery import LengthRecheck
from .settings import Settings
from .status import Status, fault_counts
from .udp import UdpEndpoint, open_listener, open_sender
from .watcher import StreamWatcher, Verdict

if TYPE_CHECKING:
    from . import LeafstreamConfigEntry

_LOGGER = logging.getLogger(__name__)

NANOLEAF_UDP_PORT: Final = 60222
HELD_MAX_AGE: Final = 2.0


class Mode(StrEnum):
    """Who has the lights."""

    LIVE = "live"  # WLED frames go to the controller
    PAUSED = "paused"  # the Paused switch is on, or not yet restored: frames are held
    YIELDED = "yielded"  # a scene or color pick, or lights off: hands off until WLED idles or pause changes


class Bridge:
    """Frames from WLED to the controller, newest only, capped at max_fps.

    | Field          | Set by                                   | Cleared by                    |
    |----------------|------------------------------------------|-------------------------------|
    | mode PAUSED    | construction, Paused switch on           | resume (to LIVE)              |
    | mode YIELDED   | watcher YIELD verdict while LIVE         | WLED idle (LIVE), pause       |
    | pause_set      | first set_paused (the switch's restore)  | never                         |
    | _held          | a frame while PAUSED                     | resume, WLED idle             |
    | _recovering    | REENABLE verdict, a re-read cut short    | the next successful enable    |
    | _count_checked | WLED count mismatch while live           | WLED idle, unanswered re-read |
    | _rejected      | token rejected; terminal, entry reloads  | never                         |

    Until _rejected: _held implies PAUSED, streaming implies LIVE, _recovering implies not
    streaming, and not pause_set implies PAUSED.
    """

    def __init__(self, hass: HomeAssistant, entry: LeafstreamConfigEntry, client: NanoleafClient, mapper: Mapper) -> None:
        self._hass = hass
        self._entry_id = entry.entry_id
        self._host: str = entry.data[CONF_HOST]
        settings = Settings.from_entry(entry)
        self._port = settings.port
        self._transition = settings.transition
        self._source_ip = settings.source_ip
        self.foreign_dropped = 0
        self._frames_sent = 0
        self.status = Status(hass, entry, client, self._on_rejected)
        self._no_frames = NoFramesWatch(hass, entry.entry_id, settings.port, settings.source_ip)
        self._lut = gamma_lut(settings.gamma)
        self._assembler = DdpAssembler(mapper.led_count, self._on_count_mismatch)
        self._ids = mapper.ids()
        self._delta = DeltaEncoder(self._ids, KEYFRAME_INTERVAL, hass.loop.time)
        self._pacer = FramePacer(hass.loop, self._send, settings.max_fps)
        self._watcher = StreamWatcher(
            hass, entry, client, self._on_verdict, self._on_rejected, on_ok=self.status.ok, on_miss=self.status.miss
        )
        self._enabler = StreamEnabler(hass, entry, client, self._on_enabled, self._on_rejected)
        self._recheck = LengthRecheck(hass, entry, client, self._on_rejected, on_unanswered=self._on_recheck_unanswered)
        self._led_count = mapper.led_count
        self._recovering = False  # a reboot verdict or a re-read cut short: the next enable re-reads the LED count
        self._count_checked = False  # a WLED count mismatch re-read this session
        self._listener: UdpEndpoint | None = None
        self._sender: UdpEndpoint | None = None
        self._loop = hass.loop
        self._idle = IdleTimer(self._loop, IDLE_TIMEOUT, self._on_idle)
        self.mode = Mode.PAUSED  # until the Paused switch's restored state says otherwise
        self.pause_set = False
        self._held: tuple[bytes, float] | None = None
        self._rejected = False

    @property
    def streaming(self) -> bool:
        """Whether the display PUT succeeded and frames are being sent."""
        return self._pacer.enabled

    @property
    def frames_sent(self) -> int:
        """How many frames went out to the controller; unchanged frames the delta encoder skips do not count."""
        return self._frames_sent

    def error_counts(self) -> dict[str, int]:
        """Faults by cause since load; closed sockets read 0."""
        return fault_counts(self._assembler.drops, self._listener, self._sender, self._enabler.failures)

    async def async_start(self) -> None:
        """Open the sender, then the listener, so no frame arrives without a way out."""
        self._sender = await open_sender(self._host, NANOLEAF_UDP_PORT)
        self._listener = await open_listener(self._port, self._on_datagram)
        self.status.start()
        self._no_frames.start()

    async def async_stop(self) -> None:
        """Stop the pacer, then close both sockets; safe to call twice."""
        self._enabler.stop()  # a PUT answered after this would restart the watcher
        self._idle.cancel()
        self._watcher.stop()
        self._recheck.stop()
        self._pacer.stop()
        self.status.stop()
        self._no_frames.stop()
        listener, self._listener = self._listener, None
        sender, self._sender = self._sender, None
        if listener is not None:
            await listener.close()
        if sender is not None:
            await sender.close()
        self.status.notify()

    async def _on_rejected(self) -> None:
        """A rejected token from any request: stop, then reload once into the auth-failed state."""
        if self._rejected:
            return
        self._rejected = True
        _LOGGER.error("Nanoleaf controller rejected the token; reloading the entry")
        await self.async_stop()
        self._hass.config_entries.async_schedule_reload(self._entry_id)

    def _on_datagram(self, data: bytes, addr: tuple[str, int]) -> None:
        if self._source_ip and addr[0] != self._source_ip:
            self.foreign_dropped += 1
            return
        if (frame := self._assembler.feed(data)) is None:
            return
        self._no_frames.frame()  # before the pause check: a paused bridge still clears it
        self._idle.touch()
        if self.mode is not Mode.LIVE:
            if self.mode is Mode.PAUSED:
                self._held = (frame, self._loop.time())
            return
        self._pacer.submit(frame)
        self._enabler.on_frame()

    def _release(self) -> None:
        """Go silent: nothing is sent and the next eligible frame re-arms with a fresh display PUT."""
        self._pacer.hold()
        self._enabler.reset()
        self._delta.reset()
        self._watcher.stop()
        if self._recheck.stop():
            self._recovering = True  # cut short: the next enable re-runs it
        self.status.notify()

    def _on_enabled(self) -> None:
        """The display PUT succeeded: send, and start watching the controller."""
        self._pacer.enable()
        self._watcher.start()
        if self._recovering:
            self._recovering = False
            self._recheck.start(self._led_count)
        self.status.notify()

    def _on_verdict(self, verdict: Verdict) -> None:
        """A reboot re-arms through the next frame's display PUT; a yield waits for idle or a pause toggle."""
        if self.mode is not Mode.PAUSED:
            self.mode = Mode.YIELDED if verdict is Verdict.YIELD else Mode.LIVE
        self._recovering = self._recovering or verdict is Verdict.REENABLE
        self._release()

    def _on_count_mismatch(self) -> None:
        """Lights added since setup: re-read the count once per WLED session rather than clip its frames."""
        if self._count_checked or self.mode is not Mode.LIVE:
            return  # paused or handed off: the controller is left alone
        self._count_checked = True
        self._recheck.start(self._led_count)

    def _on_recheck_unanswered(self) -> None:
        """A failed read does not use up the session's check."""
        self._count_checked = False

    def _on_idle(self) -> None:
        if self.mode is Mode.YIELDED:
            self.mode = Mode.LIVE
        self._count_checked = False
        self._release()
        self._held = None

    def set_paused(self, paused: bool) -> None:
        """Hold frames while paused; on resume send the held one if it is fresh."""
        self.pause_set = True
        if paused:
            self.mode = Mode.PAUSED  # clears any yield
            self._release()
            return
        if self.mode is not Mode.PAUSED:
            return  # a no-op resume keeps any yield
        self.mode = Mode.LIVE
        self._enabler.reset(forget_backoff=True)  # an explicit resume retries at once
        held, self._held = self._held, None
        if held is not None and self._loop.time() - held[1] < HELD_MAX_AGE:
            self._pacer.submit(held[0])
            self._enabler.on_frame()

    def _send(self, rgb: bytes) -> None:
        assert self._sender is not None  # the pacer stops before the sender closes
        if self._lut is not None:
            rgb = rgb.translate(self._lut)  # the held frame stays raw
        if (encoded := self._delta.encode(rgb)) is None:
            return
        failed = sum(not self._sender.send(d) for d in build_datagrams(*encoded, transition=self._transition))
        if failed:  # sum() sends every datagram; a frame counts only when all left
            self._delta.reset()  # the next frame goes out in full, so the lost LEDs do not stay stale
            return
        self._frames_sent += 1
