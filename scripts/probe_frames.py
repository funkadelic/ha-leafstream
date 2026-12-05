"""Frame packing, deadline-paced streaming and prompt helpers for the stream probe. Stdlib only."""

import colorsys
import random
import socket
import struct
import threading
import time
from collections.abc import Callable
from concurrent.futures import Future
from itertools import cycle, islice
from typing import Any

from probe_http import Recorder

STREAM_PORT = 60222
LEVELS = (10, 20, 30, 40, 60)
CS5 = 0xA0
LATE_MS = 1.0  # a frame sent more than this past its deadline counts as late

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


def fade(leds: int, fps: int, transition: int = 0) -> Datagrams:
    """Frame source for stream(): every puck on one color wheel that turns once in 10 s."""
    return lambda n: [pack([(i, _rgb(n / (fps * 10), 1.0)) for i in range(leds)], transition)]


def stream(
    host: str,
    datagrams_for: Datagrams,
    fps: int,
    seconds: float,
    *,
    port: int = STREAM_PORT,
    tos: int | None = None,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """Send frames on monotonic deadlines and return the pacing stats and the TOS the socket reports."""
    frames, interval = max(1, round(fps * seconds)), 1 / fps
    late, lag = 0, 0.0
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        if tos is not None:
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_TOS, tos)
        readback = sock.getsockopt(socket.IPPROTO_IP, socket.IP_TOS)
        deadline = clock()
        for n in range(frames):
            if (wait := deadline - clock()) > 0:
                sleep(wait)
            for datagram in datagrams_for(n):
                sock.sendto(datagram, (host, port))
            # Lag is how far past its own deadline this frame went out.
            lag_ms = (clock() - deadline) * 1000
            late, lag = late + (lag_ms > LATE_MS), max(lag, lag_ms)
            deadline += interval
        if (wait := deadline - clock()) > 0:
            sleep(wait)  # hold the last frame for its interval, so back-to-back streams keep their timing
    return {"frames": frames, "late": late, "max_lag_ms": round(lag, 1), "tos": hex(readback)}


class LengthAbort(RuntimeError):
    """GET /length disagreed with --leds; the whole run stops."""


def check_length(rec: Recorder, expected: int) -> None:
    """Re-read GET /length; on any other count note an abort and raise LengthAbort."""
    body = rec.request("GET", "/length")["body"]
    count = body.get("numLEDs") if isinstance(body, dict) else None
    if count != expected:
        message = f"/length reported {count}, expected {expected}"
        rec.note("aborted", message)
        raise LengthAbort(message)


STUTTER = "Stutter score: 0 smooth, 1 one or two hitches, 2 repeated hitches, 3 freezes or dropouts?"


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


def background(fn: Callable[[], dict[str, Any]]) -> Future[dict[str, Any]]:
    """Run fn (a stream) in a thread; result() on the returned future waits, then returns or re-raises."""
    future: Future[dict[str, Any]] = Future()

    def run() -> None:
        try:
            future.set_result(fn())
        except Exception as err:
            future.set_exception(err)

    threading.Thread(target=run, daemon=True).start()
    return future


class Poller(threading.Thread):
    """GET each path every interval in the background; failed requests are recorded, never raised."""

    def __init__(self, rec: Recorder, paths: list[str], interval: float) -> None:
        super().__init__(daemon=True)
        self.rec, self.paths, self.interval = rec, paths, interval
        self.records: list[dict[str, Any]] = []
        self._done = threading.Event()

    def run(self) -> None:
        while not self._done.is_set():
            for path in self.paths:
                self.records.append(self.rec.request("GET", path, log=False))
            self._done.wait(self.interval)

    def finish(self) -> None:
        """Stop polling and move the timed records into the capture."""
        self._done.set()
        self.join()
        self.rec.records.extend(self.records)


def blind_scores(rec: Recorder, labels: list[str], run: Callable[[str], None], kind: str) -> None:
    """Run each label twice in blind order, ask a stutter score after each, then note scores, order and means."""
    order = blind_order(labels, random.Random())
    scores: list[str] = []
    for n, label in enumerate(order, 1):
        print(f"Run {n} of {len(order)}")
        run(label)
        scores.append(ask(rec, STUTTER))
    rec.note(f"{kind}_scores", scores)
    rec.note(f"{kind}_arms", order)
    means = {}
    for label in labels:
        marks = [int(s) for s, arm in zip(scores, order, strict=True) if arm == label and s in {"0", "1", "2", "3"}]
        means[label] = sum(marks) / len(marks) if marks else None
    rec.note(f"{kind}_means", means)
