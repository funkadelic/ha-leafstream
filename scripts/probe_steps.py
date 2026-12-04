"""Probe steps. Each takes the recorder and the parsed arguments and records what the controller answers."""

import argparse
import socket
import struct
import time
from collections.abc import Callable
from typing import Any

from probe_http import Recorder

BAD_TOKEN = "0" * 32
STREAM_PORT = 60222
FRAME_RATE = 10
FRAME_SECONDS = 2.0
RED = (255, 0, 0)
REBOOT_LIMIT = 180.0
REBOOT_POLL = 0.5
DISPLAY_BODY = {"write": {"command": "display", "animType": "extControl", "extControlVersion": "v2"}}


def pack_datagrams(num_leds: int, rgb: tuple[int, int, int], chunk: int) -> list[bytes]:
    """Pack one solid-colour frame as extControl v2 datagrams of at most chunk LEDs each."""
    red, green, blue = rgb
    datagrams = []
    for start in range(0, num_leds, chunk):
        indexes = range(start, min(start + chunk, num_leds))
        leds = b"".join(struct.pack(">HBBBBH", i, red, green, blue, 0, 0) for i in indexes)
        datagrams.append(struct.pack(">H", len(indexes)) + leds)
    return datagrams


def info(rec: Recorder, args: argparse.Namespace) -> None:
    """Read the identity, LED count and current effect, and report whether a serial number exists."""
    root = rec.request("GET", "/")
    rec.request("GET", "/length")
    rec.request("GET", "/effects/select")
    body = root["body"]
    present = isinstance(body, dict) and bool(body.get("serialNo"))
    print(f"serialNo present: {'yes' if present else 'no'}")


def badtoken(rec: Recorder, args: argparse.Namespace) -> None:
    """Send GET / with a fixed wrong token to see whether the controller answers 401."""
    rec.request("GET", "/", token=BAD_TOKEN)


def _stream(rec: Recorder, num_leds: int, chunk: int) -> None:
    datagrams = pack_datagrams(num_leds, RED, chunk)
    frames = int(FRAME_RATE * FRAME_SECONDS)
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.settimeout(2.0)
            for _ in range(frames):
                for datagram in datagrams:
                    sock.sendto(datagram, (rec.host, STREAM_PORT))
                time.sleep(1 / FRAME_RATE)
    except OSError as err:
        rec.note("udp", f"send failed: {type(err).__name__}")
        return
    rec.note("udp", {"frames": frames, "datagrams_per_frame": len(datagrams), "leds": num_leds})


def display(rec: Recorder, args: argparse.Namespace) -> None:
    """Switch to extControl v2, stream solid red for about 2 s, and read the effect before and after."""
    before = rec.request("GET", "/effects/select")
    print(f"effects/select before: {before['body']}")
    length = rec.request("GET", "/length")["body"]
    num_leds = length.get("numLEDs") if isinstance(length, dict) else None
    if not isinstance(num_leds, int) or num_leds < 1:
        rec.note("display", "no LED count from /length; frames not sent")
        return
    input(f"Watch the lights: press Enter to show solid red for {FRAME_SECONDS:g} s ")
    rec.request("PUT", "/effects", DISPLAY_BODY)
    _stream(rec, num_leds, args.chunk)
    after = rec.request("GET", "/effects/select")
    rec.request("GET", "/")
    print(f"effects/select after: {after['body']}")


def off(rec: Recorder, args: argparse.Namespace) -> None:
    """Turn the light off, run display, ask what was seen, and always turn the light back on."""
    try:
        rec.request("PUT", "/state", {"on": {"value": False}})
        print("The lights should now be off.")
        display(rec, args)
        rec.note("answer", input("Did red appear even though the lights were turned off? [y/n] ").strip())
    finally:
        rec.request("PUT", "/state", {"on": {"value": True}})


def scene(rec: Recorder, args: argparse.Namespace) -> None:
    """After the human picks a scene in the Nanoleaf app, read the effect and state."""
    input("Pick a scene in the Nanoleaf app, then press Enter ")
    rec.request("GET", "/effects/select")
    rec.request("GET", "/")


def reboot(rec: Recorder, args: argparse.Namespace) -> None:
    """Poll GET / through a power cycle and record how long the controller was unreachable."""
    input("Press Enter, then power-cycle the controller ")
    began = time.monotonic()
    down: dict[str, Any] | None = None
    up: dict[str, Any] | None = None
    while time.monotonic() - began < REBOOT_LIMIT and up is None:
        record = rec.request("GET", "/", log=False)
        reachable = record["status"] == 200
        if down is None and not reachable:
            down = record
            rec.log(record)
        elif down is not None and reachable:
            up = record
            rec.log(record)
        else:
            time.sleep(REBOOT_POLL)
    gap = round(up["t"] - down["t"], 3) if up and down else None
    rec.note("unreachable_seconds", gap if gap is not None else "timeout or never went down")
    rec.request("GET", "/effects/select")
    rec.request("GET", "/")
    rec.request("GET", "/length")


HELP = {
    "info": "Reads the controller. Nothing to watch.",
    "badtoken": "Sends one request with a wrong token. Nothing to watch.",
    "display": "Shows solid red for 2 s. Check every puck turns red.",
    "off": "Turns the lights off, then sends red. Check whether red appears anyway. The lights come back on after you answer.",
    "scene": "Pick any scene in the Nanoleaf app when asked.",
    "reboot": "Power-cycle the controller when asked. Waits up to 3 minutes for it to come back.",
}

STEPS: dict[str, Callable[[Recorder, argparse.Namespace], None]] = {
    "info": info,
    "badtoken": badtoken,
    "display": display,
    "off": off,
    "scene": scene,
    "reboot": reboot,
}
