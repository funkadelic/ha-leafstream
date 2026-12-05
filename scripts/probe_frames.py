"""Frame packing, deadline-paced streaming and prompt helpers for the stream probe. Stdlib only."""

import colorsys
import random
import socket
import struct
import time
from collections.abc import Callable
from itertools import cycle, islice
from typing import Any

from probe_http import Recorder

STREAM_PORT = 60222
LEVELS = (10, 20, 30, 40, 60)
CS5 = 0xA0

type Led = tuple[int, tuple[int, int, int]]
type Datagrams = Callable[[int], list[bytes]]


def pack(records: list[Led], transition: int = 0) -> bytes:
    """One extControl v2 datagram: a count, then index, rgb, white and transition per LED."""
    body = b"".join(struct.pack(">HBBBBH", index, *rgb, 0, transition) for index, rgb in records)
    return struct.pack(">H", len(records)) + body


def padded(records: list[Led], size: int) -> list[Led]:
    """Repeat the real records until there are size of them; duplicates are idempotent."""
    return list(islice(cycle(records), size))


def _rgb(hue: float, value: float) -> tuple[int, int, int]:
    red, green, blue = colorsys.hsv_to_rgb(hue % 1, 1.0, value)
    return round(red * 255), round(green * 255), round(blue * 255)


def pattern(num_leds: int, tick: int) -> list[Led]:
    """One bright puck walking over dim ones on a slowly turning color wheel; a tick is 0.1 s."""
    lit = tick // 3 % num_leds
    return [(i, _rgb(tick / 100, 1.0 if i == lit else 0.1)) for i in range(num_leds)]


def walking(leds: int, fps: int, transition: int = 0) -> Datagrams:
    """Frame source for stream(): the walking pattern, advancing at the same speed at any fps."""
    return lambda n: [pack(pattern(leds, n * 10 // fps), transition)]


def stream(
    host: str, datagrams_for: Datagrams, fps: int, seconds: float, *, port: int = STREAM_PORT, tos: int | None = None
) -> dict[str, Any]:
    """Send frames on monotonic deadlines and return the pacing stats and the TOS the socket reports."""
    frames, interval = max(1, round(fps * seconds)), 1 / fps
    late, lag = 0, 0.0
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        if tos is not None:
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_TOS, tos)
        readback = sock.getsockopt(socket.IPPROTO_IP, socket.IP_TOS)
        deadline = time.monotonic()
        for n in range(frames):
            for datagram in datagrams_for(n):
                sock.sendto(datagram, (host, port))
            deadline += interval
            if (wait := deadline - time.monotonic()) > 0:
                time.sleep(wait)
            else:
                late, lag = late + 1, max(lag, -wait * 1000)
    return {"frames": frames, "late": late, "max_lag_ms": round(lag, 1), "tos": hex(readback)}


def check_length(rec: Recorder, expected: int) -> bool:
    """Re-read GET /length; on any other count note an abort and return False."""
    body = rec.request("GET", "/length")["body"]
    count = body.get("numLEDs") if isinstance(body, dict) else None
    if count == expected:
        return True
    rec.note("aborted", f"/length reported {count}, expected {expected}")
    return False


def ask(rec: Recorder, prompt: str) -> str:
    """Prompt the human and keep the question and answer in the capture."""
    answer = input(f"{prompt} ").strip()
    rec.note("answer", {"prompt": prompt, "answer": answer})
    return answer


def blind_order(labels: list[str], rng: random.Random) -> list[str]:
    """Shuffle the labels once and repeat them, so two labels run A/B/A/B."""
    order = list(labels)
    rng.shuffle(order)
    return order * 2
