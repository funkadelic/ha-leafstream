"""Wires DDP in, the pacer and the frame builder, and extControl out."""

import logging
from enum import StrEnum
from typing import TYPE_CHECKING, Final

from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant

from .client import NanoleafClient
from .ddp import DdpAssembler
from .egress import FrameSender
from .enabler import StreamEnabler
from .idle import IDLE_TIMEOUT, IdleTimer
from .issues import NoFramesWatch, ShortFrameWatch
from .mismatch import CountMismatch
from .pacer import FramePacer
from .recovery import LengthRecheck
from .settings import Settings, sole_entry
from .status import Status, fault_counts
from .udp import UdpEndpoint, ddp_listener, open_sender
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
    | mode YIELDED   | watcher YIELD verdict while not PAUSED   | idle, pause                   |
    | pause_set      | first set_paused (the switch's restore)  | never                         |
    | _held          | a frame while PAUSED                     | resume, WLED idle             |
    | receiving      | an accepted WLED frame, in any mode      | WLED idle, stop               |
    | _recovering    | REENABLE verdict, a re-read cut short    | the next successful enable    |
    | _count_checked | WLED count mismatch while live           | WLED idle                     |
    | _rejected      | token rejected; terminal, entry reloads  | never                         |

    Until stopped: _held implies PAUSED and receiving, streaming implies LIVE, _recovering implies not
    streaming, and not pause_set implies PAUSED.
    """

    def __init__(self, hass: HomeAssistant, entry: LeafstreamConfigEntry, client: NanoleafClient, led_count: int) -> None:
        self._hass = hass
        self._entry_id = entry.entry_id
        self._host: str = entry.data[CONF_HOST]
        settings = Settings.from_entry(entry)
        self._source_ip = settings.source_ip
        self.foreign_dropped = 0
        self.status = Status(hass, entry, client, self._on_rejected)
        self._no_frames = NoFramesWatch(hass, entry.entry_id, settings.source_ip)
        self.short_frames = ShortFrameWatch(hass, entry, settings.led_offset, led_count)
        self._mismatch = CountMismatch(settings.led_offset, led_count, sole_entry(hass))
        self._assembler = DdpAssembler(led_count, first_led=settings.led_offset, on_length=self._on_length)
        self._egress = FrameSender(range(led_count), settings.transition, hass.loop.time)
        self._pacer = FramePacer(hass.loop, self._egress.send, settings.max_fps)
        self._watcher = StreamWatcher(
            hass, entry, client, self._on_verdict, self._on_rejected, on_ok=self.status.ok, on_miss=self.status.miss
        )
        self._enabler = StreamEnabler(hass, entry, client, self._on_enabled, self._on_rejected)
        self._recheck = LengthRecheck(hass, entry, client, self._on_rejected)
        self._led_count = led_count
        self._recovering = False  # a reboot verdict or a re-read cut short: the next enable re-reads the LED count
        self._count_checked = False  # a WLED count mismatch re-read this session
        self._ddp = ddp_listener(hass)
        self._listener: UdpEndpoint | None = None
        self._loop = hass.loop
        self._idle = IdleTimer(self._loop, IDLE_TIMEOUT, self._on_idle)
        self.mode = Mode.PAUSED  # until the Paused switch's restored state says otherwise
        self.pause_set = False
        self.receiving = False  # WLED frames arriving, in any mode; drives the WLED sensor
        self._held: tuple[bytes, float] | None = None
        self._rejected = False

    @property
    def streaming(self) -> bool:
        """Whether the display PUT succeeded and frames are being sent."""
        return self._pacer.enabled

    @property
    def frames_sent(self) -> int:
        """How many frames went out to the controller; unchanged frames the delta encoder skips do not count."""
        return self._egress.frames_sent

    def error_counts(self) -> dict[str, int]:
        """Faults by cause since load; closed sockets read 0, and listener callback failures count on this entry only."""
        counts = fault_counts(self._assembler.drops, self._listener, self._egress.endpoint, self._enabler.failures)
        counts["udp_listener"] += self._ddp.callback_errors(self._on_datagram)
        return counts

    async def async_start(self) -> None:
        """Open the sender, then join the shared listener, so no frame arrives without a way out."""
        self._egress.endpoint = await open_sender(self._host, NANOLEAF_UDP_PORT)
        self._listener = await self._ddp.acquire(self._on_datagram)  # WLED's one fixed port, shared by every entry
        self.status.start()
        self._no_frames.start()

    async def async_stop(self) -> None:
        """Stop the pacer, leave the shared listener and close the sender; safe to call twice."""
        self._enabler.stop()  # a PUT answered after this would restart the watcher
        self._idle.cancel()
        self._watcher.stop()
        self._recheck.stop()
        self._pacer.stop()  # before the sender closes, so nothing sends on a closed endpoint
        self.status.stop()
        self._no_frames.stop()
        self.short_frames.stop()
        self._listener = None
        sender, self._egress.endpoint = self._egress.endpoint, None
        await self._ddp.release(self._on_datagram)  # unconditional: a stop racing acquire must not leave a subscription
        if sender is not None:
            await sender.close()
        self.receiving = False  # the idle check that would clear it is cancelled
        self.status.notify()

    def _on_rejected(self) -> None:
        """A rejected token from any request: stop sending, then reload once into the auth-failed state."""
        if not self._rejected:
            self._rejected = True
            _LOGGER.error("Nanoleaf controller rejected the token; reloading the entry")
            self._pacer.stop()  # Streaming reads off at once
            self.status.notify()
            self._hass.config_entries.async_schedule_reload(self._entry_id)  # starts eagerly, so notify first

    def _on_datagram(self, data: bytes, addr: tuple[str, int]) -> None:
        if self._source_ip and addr[0] != self._source_ip:
            self.foreign_dropped += 1
            return
        if (frame := self._assembler.feed(data)) is None:
            return
        self._no_frames.frame()  # before the pause check: a paused bridge still clears it
        self._idle.touch()
        if not self.receiving:
            self.receiving = True
            self.status.notify()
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
        self._egress.reset()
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

    def _on_length(self, wled_leds: int) -> None:
        self.short_frames.push(wled_leds)
        if self._mismatch.check(wled_leds):
            self._on_count_mismatch()

    def _on_count_mismatch(self) -> None:
        """Lights added since setup: re-read the count once per WLED session rather than clip its frames."""
        if self._count_checked or self.mode is not Mode.LIVE:
            return  # paused or handed off: the controller is left alone
        self._count_checked = True
        self._recheck.start(self._led_count)

    def _on_idle(self) -> None:
        self.receiving = False  # _release notifies
        if self.mode is Mode.YIELDED:
            self.mode = Mode.LIVE
        self._count_checked = False
        self.short_frames.idle()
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
