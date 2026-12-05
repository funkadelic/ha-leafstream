"""Controller-state probe steps: what the controller reports around streaming, and what lights-off does."""

import argparse
import time
from collections.abc import Callable

from probe_behavior import DISPLAY_BODY
from probe_frames import ask, background, check_length, stream, walking
from probe_http import EFFECT_SELECT, EFFECTS, STATE, STATE_ON, Recorder

ON = {"on": {"value": True}}


def color_mode(root: object) -> object:
    """GET / nests the color mode under state."""
    state = root.get("state") if isinstance(root, dict) else None
    return state.get("colorMode") if isinstance(state, dict) else None


def _read(rec: Recorder, state: str) -> None:
    selects = [rec.request("GET", EFFECT_SELECT)["body"] for _ in range(3)]
    rec.note("signal", {"state": state, "selects": selects, "color_mode": color_mode(rec.request("GET", "/")["body"])})


def signal(rec: Recorder, args: argparse.Namespace) -> None:
    """Read the effect select and color mode with a solid color, a scene, lights off, and streaming."""
    if not check_length(rec, args.leds):
        return
    rate = args.fps or 10
    rec.request("PUT", STATE, {"on": {"value": True}, "hue": {"value": 120}, "sat": {"value": 100}})
    time.sleep(2)
    _read(rec, "solid")
    input("Pick a scene in the Nanoleaf app, then press Enter ")
    _read(rec, "scene")
    try:
        rec.request("PUT", STATE, {"on": {"value": False}})
        _read(rec, "off")
    finally:
        rec.request("PUT", STATE, ON)
    rec.request("PUT", EFFECTS, DISPLAY_BODY)
    future = background(lambda: stream(rec.host, walking(args.leds, rate), rate, 6))
    _read(rec, "streaming")
    future.result()


def state_shape(rec: Recorder, args: argparse.Namespace) -> None:
    """Record the raw on-state getter, the full state and the root, to settle which one carries on/off."""
    if not check_length(rec, args.leds):
        return
    for path in (STATE_ON, STATE, "/"):
        rec.request("GET", path)


def state_off_live(rec: Recorder, args: argparse.Namespace) -> None:
    """Switch the lights off while frames keep coming, reading the on state and effect each second."""
    if not check_length(rec, args.leds):
        return
    rate = args.fps or 10
    rec.request("PUT", EFFECTS, DISPLAY_BODY)
    future = background(lambda: stream(rec.host, walking(args.leds, rate), rate, 15))
    try:
        time.sleep(3)
        rec.request("PUT", STATE, {"on": {"value": False}})
        for _ in range(8):
            rec.request("GET", STATE_ON)
            rec.request("GET", EFFECT_SELECT)
            time.sleep(1)
        result = future.result()
        answer = ask(rec, "Did the pucks go dark after about 3 s and stay dark to the end? [y/n]")
        rec.note("off_live", {"answer": answer, **result})
    finally:
        rec.request("PUT", STATE, ON)


HELP = {
    "signal": (
        "Reads what the controller reports in four states: solid color, a scene, off, streaming.\n"
        "Pick a scene in the Nanoleaf app when asked."
    ),
    "state_shape": "Reads the controller's on/off and state answers. Nothing to watch.",
    "state_off_live": (
        "The walker runs 15 s and the probe switches the lights off after 3 s while frames keep coming.\n"
        "Watch whether they stay dark."
    ),
}

STEPS: dict[str, Callable[[Recorder, argparse.Namespace], None]] = {
    "signal": signal,
    "state_shape": state_shape,
    "state_off_live": state_off_live,
}
