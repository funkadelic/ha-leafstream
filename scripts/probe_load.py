"""Wi-Fi A/B probe steps and the WLED packet counter. Stdlib only."""

import argparse
import random
import socket
import time
from collections.abc import Callable

from probe_behavior import DISPLAY_BODY
from probe_frames import CS5, ask, background, blind_scores, check_length, fade, stream, walking
from probe_http import Recorder


def dscp(rec: Recorder, args: argparse.Namespace) -> None:
    """Check CS5 marks reach the wire, then blind A/B marked against unmarked frames under a download."""
    if not check_length(rec, args.leds):
        return
    rate = args.fps or 10
    rec.request("PUT", "/effects", DISPLAY_BODY)
    thread, result = background(lambda: stream(rec.host, walking(args.leds, rate), rate, 15, tos=CS5))
    seen = ask(rec, "Run tcpdump -vni any udp port 60222 on the host now. Does it show tos 0xa0? [y/n]")
    thread.join()
    rec.note("dscp_wire", {"marked": seen.lower() == "y", **result})
    if seen.lower() != "y":
        return
    ask(rec, "Describe the sustained download and the AP model, then start the download")

    def run(arm: str) -> bool:
        if not check_length(rec, args.leds):
            return False
        rec.request("PUT", "/effects", DISPLAY_BODY)
        stream(rec.host, walking(args.leds, rate), rate, 20, tos=CS5 if arm == "cs5" else None)
        return True

    blind_scores(rec, ["cs5", "plain"], run, "dscp")


def transition(rec: Recorder, args: argparse.Namespace) -> None:
    """Blind A/B of transition 0, 1 and 2 on a fast effect and a slow fade, scoring stutter and smear."""
    if not check_length(rec, args.leds):
        return
    ask(rec, "Is the sustained download running? [y/n]")
    rate, rng = args.fps or 10, random.Random()
    for effect, source in (("fast", walking), ("slow", fade)):
        order = rng.sample([0, 1, 2], 3)
        scores = []
        for n, level in enumerate(order, 1):
            print(f"Run {n} of {len(order)}")
            if not check_length(rec, args.leds):
                return
            rec.request("PUT", "/effects", DISPLAY_BODY)
            stream(rec.host, source(args.leds, rate, level), rate, 10)
            scores.append(
                {"stutter": ask(rec, "Stutter score 0 (none) to 3 (bad)?"), "smear": ask(rec, "Smear score 0 (none) to 3 (bad)?")}
            )
        rec.note(f"transition_{effect}_scores", scores)
        rec.note(f"transition_{effect}_order", order)


def _arrivals(sock: socket.socket, seconds: float) -> list[float]:
    """Arrival times of packets for a while; the payload and sender are dropped unread."""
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
        input("Set WLED to a static solid color, then press Enter ")
        static = _arrivals(sock, 10)
        input("Turn WLED off and press Enter at the same moment ")
        off_at = time.monotonic()
        after = _arrivals(sock, 10)
    last = round(after[-1] - off_at, 2) if after else None
    rec.note("wled_count", {"static_packets_per_second": len(static) / 10, "last_packet_after_off_s": last})


HELP = {
    "dscp": "Needs tcpdump and a sustained Wi-Fi download. Checks the marks reach the wire, then scores marked vs plain.",
    "transition": "Needs the same download. Scores stutter and smear for transition 0, 1 and 2 on a fast and a slow effect.",
    "wled_count": "Disable the leafstream entry first so --ddp-port is free. Counts WLED packets, static and after WLED off.",
}

STEPS: dict[str, Callable[[Recorder, argparse.Namespace], None]] = {
    "dscp": dscp,
    "transition": transition,
    "wled_count": wled_count,
}
