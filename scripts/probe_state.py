"""Controller-state probe steps: what the controller reports around streaming, and what lights-off does."""

import argparse
import time
from collections.abc import Callable

from probe_behavior import DISPLAY_BODY
from probe_frames import ask, background, check_length, stream, walking
from probe_http import Recorder

ON = {"on": {"value": True}}


def _read(rec: Recorder, state: str) -> None:
    selects = [rec.request("GET", "/effects/select")["body"] for _ in range(3)]
    root = rec.request("GET", "/")["body"]
    mode = root.get("colorMode") if isinstance(root, dict) else None
    rec.note("signal", {"state": state, "selects": selects, "color_mode": mode})


def signal(rec: Recorder, args: argparse.Namespace) -> None:
    """Read the effect select and color mode with a solid color, a scene, lights off, and streaming."""
    if not check_length(rec, args.leds):
        return
    rate = args.fps or 10
    rec.request("PUT", "/state", {"on": {"value": True}, "hue": {"value": 120}, "sat": {"value": 100}})
    time.sleep(2)
    _read(rec, "solid")
    input("Pick a scene in the Nanoleaf app, then press Enter ")
    _read(rec, "scene")
    try:
        rec.request("PUT", "/state", {"on": {"value": False}})
        _read(rec, "off")
    finally:
        rec.request("PUT", "/state", ON)
    rec.request("PUT", "/effects", DISPLAY_BODY)
    thread, _ = background(lambda: stream(rec.host, walking(args.leds, rate), rate, 6))
    _read(rec, "streaming")
    thread.join()


def state_shape(rec: Recorder, args: argparse.Namespace) -> None:
    """Record the raw on-state getter, the full state and the root, to settle which one carries on/off."""
    if not check_length(rec, args.leds):
        return
    for path in ("/state/on", "/state", "/"):
        rec.request("GET", path)


def state_off_live(rec: Recorder, args: argparse.Namespace) -> None:
    """Switch the lights off while frames keep coming, reading the on state and effect each second."""
    if not check_length(rec, args.leds):
        return
    rate = args.fps or 10
    rec.request("PUT", "/effects", DISPLAY_BODY)
    thread, result = background(lambda: stream(rec.host, walking(args.leds, rate), rate, 15))
    try:
        time.sleep(3)
        rec.request("PUT", "/state", {"on": {"value": False}})
        for _ in range(8):
            rec.request("GET", "/state/on")
            rec.request("GET", "/effects/select")
            time.sleep(1)
        thread.join()
        answer = ask(rec, "Did the lights go dark and stay dark while frames kept coming? [y/n]")
        rec.note("off_live", {"answer": answer, **result})
    finally:
        rec.request("PUT", "/state", ON)


HELP = {
    "signal": "Reads the effect select and color mode in four states. Pick a scene in the Nanoleaf app when asked.",
    "state_shape": "Records the raw on-state, state and root answers. Nothing to watch.",
    "state_off_live": "Streams for 15 s and switches the lights off after 3 s. Say whether they went dark and stayed dark.",
}

STEPS: dict[str, Callable[[Recorder, argparse.Namespace], None]] = {
    "signal": signal,
    "state_shape": state_shape,
    "state_off_live": state_off_live,
}
