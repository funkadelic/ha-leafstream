"""Probe steps. Each takes the recorder and the parsed arguments and records what the controller answers."""

import argparse
from collections.abc import Callable

from probe_http import Recorder


def info(rec: Recorder, args: argparse.Namespace) -> None:
    """Read the identity, LED count and current effect, and report whether a serial number exists."""
    root = rec.request("GET", "/")
    rec.request("GET", "/length")
    rec.request("GET", "/effects/select")
    body = root["body"]
    present = isinstance(body, dict) and bool(body.get("serialNo"))
    print(f"serialNo present: {'yes' if present else 'no'}")


STEPS: dict[str, Callable[[Recorder, argparse.Namespace], None]] = {"info": info}
