"""Wi-Fi A/B probe steps and the WLED packet counter. Stdlib only."""

import argparse
import random
import socket
import time
from collections.abc import Callable
from contextlib import suppress

from probe_behavior import DISPLAY_BODY
from probe_frames import CS5, STUTTER, ask, background, blind_scores, check_length, fade, stream, walking
from probe_http import EFFECTS, Recorder

SMEAR = "Smear score: 0 crisp changes, 1 slight blur, 2 colors bleed between pucks or steps, 3 motion is a blur?"


def dscp(rec: Recorder, args: argparse.Namespace) -> None:
    """Check CS5 marks reach the wire, then blind A/B marked against unmarked frames under a download."""
    if not check_length(rec, args.leds):
        return
    rate = args.fps or 10
    rec.request("PUT", EFFECTS, DISPLAY_BODY)
    future = background(lambda: stream(rec.host, walking(args.leds, rate), rate, 15, tos=CS5))
    seen = ask(
        rec,
        "In the other shell, start tcpdump -v -ni any -c 5 'udp port 60222' first. Answer y if the lines show tos 0xa0 [y/n]",
    )
    rec.note("dscp_wire", {"marked": seen.lower() == "y", **future.result()})
    if seen.lower() != "y":
        return
    ask(rec, "Start the download on the second device if it is not running. Type what it is and the AP model, then Enter")

    def run(arm: str) -> bool:
        if not check_length(rec, args.leds):
            return False
        rec.request("PUT", EFFECTS, DISPLAY_BODY)
        stream(rec.host, walking(args.leds, rate), rate, 20, tos=CS5 if arm == "cs5" else None)
        return True

    blind_scores(rec, ["cs5", "plain"], run, "dscp")


def transition(rec: Recorder, args: argparse.Namespace) -> None:
    """Blind A/B of transition 0, 1 and 2 on a fast effect and a slow fade, scoring stutter and smear."""
    if not check_length(rec, args.leds):
        return
    if ask(rec, "Is the download on the second device still running? [y/n]").lower() != "y":
        return
    rate, rng = args.fps or 10, random.Random()
    for effect, source in (("fast", walking), ("slow", fade)):
        order = rng.sample([0, 1, 2], 3)
        scores = []
        for n, level in enumerate(order, 1):
            print(f"Run {n} of {len(order)}")
            if not check_length(rec, args.leds):
                return
            rec.request("PUT", EFFECTS, DISPLAY_BODY)
            stream(rec.host, source(args.leds, rate, level), rate, 10)
            scores.append({"stutter": ask(rec, STUTTER), "smear": ask(rec, SMEAR)})
        rec.note(f"transition_{effect}_scores", scores)
        rec.note(f"transition_{effect}_order", order)


def _arrivals(sock: socket.socket, seconds: float) -> list[float]:
    """Arrival times of packets for a while; the payload and sender are dropped unread."""
    sock.setblocking(False)
    with suppress(BlockingIOError):
        while True:
            sock.recv(65535)  # drop what queued during the prompt, so the window counts only its own packets
    times, end = [], time.monotonic() + seconds
    while (left := end - time.monotonic()) > 0:
        sock.settimeout(left)
        try:
            sock.recv(65535)
        except TimeoutError:
            break
        times.append(time.monotonic())
    return times


def wled_count(rec: Recorder, args: argparse.Namespace) -> None:
    """Count the DDP packets WLED sends under a static effect, and how long they continue after WLED is off."""
    if not check_length(rec, args.leds):
        return
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind(("", args.ddp_port))
        input("Set WLED to a static solid color, then press Enter (counts for 10 s) ")
        static = _arrivals(sock, 10)
        input("Turn WLED off and press Enter at the same moment (watches for 10 s) ")
        off_at = time.monotonic()
        after = _arrivals(sock, 10)
    last = round(after[-1] - off_at, 2) if after else None
    rec.note("wled_count", {"static_packets_per_second": len(static) / 10, "last_packet_after_off_s": last})


HELP = {
    "dscp": (
        "Start tcpdump in a second shell before running this step. Have a download running on another Wi-Fi device.\n"
        "The walker runs 15 s with a priority mark; confirm tcpdump shows it.\n"
        "Then four 20 s runs, two marked and two not (you are not told which)."
    ),
    "transition": (
        "Keep the download running. Six 10 s runs: the walker, then a slow color fade, each at three blend settings\n"
        "in hidden order. Score stutter (hitches) and smear (blur between changes) after each."
    ),
    "wled_count": (
        "The Leafstream entry must be disabled so the probe can listen for WLED. The lights do not change: it counts\n"
        "how often WLED sends while static, and how long it keeps sending after WLED is turned off."
    ),
}

STEPS: dict[str, Callable[[Recorder, argparse.Namespace], None]] = {
    "dscp": dscp,
    "transition": transition,
    "wled_count": wled_count,
}
