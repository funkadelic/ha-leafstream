#!/usr/bin/env python3
"""Measure how a Nanoleaf controller takes streamed frames, with the token and identifying values redacted.

Stdlib only; it never imports the integration. Run it on the Home Assistant host (Python 3.14). Every step
re-reads GET /length first and stops the whole run when it is not --leds. Prompt answers and pacing stats are recorded in
the redacted capture. The raw log (token masked) goes to ~/.leafstream-probe/ with mode 0600.

Usage:
    python scripts/probe_stream.py --host 192.0.2.1 --steps state_shape,signal,delta_hold,fps

    # Recommended order: state_shape, signal, delta_hold, fps, chunk, silence, state_off_live,
    # poll_disturb, wled_count, dscp, transition. The fps step sets the rate later steps use unless --fps is given.
    # Flags: --host (env LEAFSTREAM_HOST), --token-env (default LEAFSTREAM_TOKEN; --token works but warns), --steps,
    # --leds (expected /length, default 10), --fps, --seconds (per stream, default 10), --out.

    # Check the packer, streamer and ordering without touching a controller.
    python scripts/probe_stream.py --selftest
"""

import argparse
import os
import random
import socket
import sys
import time
from collections.abc import Callable
from pathlib import Path

import probe_behavior
import probe_load
import probe_state
from probe_controller import LOG_DIR, _bounded, _write_outputs
from probe_frames import CS5, Poller, background, blind_order, pack, padded, stream
from probe_http import Recorder

STEPS: dict[str, Callable[[Recorder, argparse.Namespace], None]] = {
    **probe_behavior.STEPS,
    **probe_state.STEPS,
    **probe_load.STEPS,
}
HELP = {**probe_behavior.HELP, **probe_state.HELP, **probe_load.HELP}


def _steps(value: str) -> list[str]:
    names = [name.strip() for name in value.split(",") if name.strip()]
    unknown = [name for name in names if name not in STEPS]
    if unknown or not names:
        raise argparse.ArgumentTypeError(f"unknown steps {unknown}; choose from {', '.join(STEPS)}")
    return names


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Measure how a Nanoleaf controller takes streamed frames, redacted.")
    parser.add_argument("--host", default=os.environ.get("LEAFSTREAM_HOST"), help="controller address")
    parser.add_argument("--token-env", default="LEAFSTREAM_TOKEN", help="environment variable holding the token")
    parser.add_argument("--token", help="token (prefer --token-env, which keeps it out of shell history)")
    parser.add_argument("--steps", type=_steps, default=["fps"], help=f"comma list of: {', '.join(STEPS)}")
    parser.add_argument("--leds", type=_bounded(1), default=10, help="LED count /length must report")
    parser.add_argument("--fps", type=_bounded(1), default=None, help="frame rate after the fps step (default: from it, else 10)")
    parser.add_argument("--seconds", type=_bounded(1), default=10, help="seconds per stream")
    parser.add_argument("--ddp-port", type=_bounded(1, 65535), default=4048, help="UDP port wled_count listens on")
    parser.add_argument("--out", type=Path, default=LOG_DIR / "stream_capture.json", help="redacted capture path")
    parser.add_argument("--selftest", action="store_true", help="check the packer and streamer, then exit")
    parser.set_defaults(fixtures_dir=None)
    return parser.parse_args(argv)


def _reraises() -> bool:
    def boom() -> dict[str, int]:
        raise ValueError

    try:
        background(boom).result()
    except ValueError:
        return True
    return False


def _selftest() -> int:
    one = [(0, (255, 0, 0))]
    listener = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    listener.bind(("127.0.0.1", 0))
    listener.setblocking(False)
    port = listener.getsockname()[1]
    stats = stream("127.0.0.1", lambda n: [pack(one)], 20, 0.5, port=port, tos=CS5)
    now = [0.0]

    def oversleep(seconds: float) -> None:
        now[0] += seconds + 0.005

    # Every sleep wakes 5 ms late, so frames 1 to 9 go out 5 ms past their deadlines.
    lagged = stream("127.0.0.1", lambda n: [pack(one)], 20, 0.5, port=port, clock=lambda: now[0], sleep=oversleep)
    queued = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    queued.bind(("127.0.0.1", 0))
    for _ in range(3):
        queued.sendto(b"x", queued.getsockname())
    drained = probe_load._arrivals(queued, 0.05) == []
    queued.close()
    received = 0
    try:
        while True:
            listener.recv(2048)
            received += 1
    except BlockingIOError:
        pass
    listener.close()
    order = blind_order(["A", "B"], random.Random(1))
    poller = Poller(Recorder("127.0.0.1", "token"), ["/"], 0.05)
    poller.start()
    time.sleep(0.3)
    poller.finish()
    leds = [(i, (i, 0, 0)) for i in range(10)]
    checks = {
        "transition record": pack([(0, (255, 0, 0))], transition=2) == bytes.fromhex("00010000ff000000" + "0002"),
        "183 records": len(pack(padded(leds, 183))) == 1466,
        "184 records": len(pack(padded(leds, 184))) == 1474,
        "padding repeats real records": padded(leds, 12)[10:] == leds[:2],
        "loopback frames": received >= 8 and stats["frames"] == 10,
        "5 ms late wakeups": (lagged["late"], lagged["max_lag_ms"]) == (9, 5.0),
        "background result": background(lambda: {"frames": 1}).result() == {"frames": 1},
        "background re-raises": _reraises(),
        "window drops queued packets": drained,
        "tos read back": stats["tos"] == "0xa0",
        "poller keeps records": len(poller.records) >= 2,
        "delta record": len(pack([(0, (0, 0, 255))])) == 10,
        "transition 2 record": pack([(0, (1, 2, 3))], transition=2).endswith(bytes.fromhex("0002")),
        "blind order cs5 plain": sorted(blind_order(["cs5", "plain"], random.Random(2))) == ["cs5", "cs5", "plain", "plain"],
        "nested color mode": probe_state.color_mode({"state": {"colorMode": "hs"}}) == "hs"
        and probe_state.color_mode({"colorMode": "hs"}) is None,
        "blind order": sorted(order) == ["A", "A", "B", "B"] and order[0] != order[1] and order[:2] == order[2:],
    }
    failed = [name for name, ok in checks.items() if not ok]
    if failed:
        print(f"selftest: FAILED ({', '.join(failed)})", file=sys.stderr)
        return 1
    print("selftest: ok")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    if args.selftest:
        return _selftest()
    if args.token:
        print("warning: --token leaves the token in shell history and the process list; use --token-env instead", file=sys.stderr)
    token = args.token or os.environ.get(args.token_env)
    if not args.host or not token:
        print(f"need --host (or LEAFSTREAM_HOST) and a token in env {args.token_env!a} (or --token)", file=sys.stderr)
        return 2
    rec = Recorder(args.host, token)
    failed = False
    try:
        for position, name in enumerate(args.steps, 1):
            rec.step = name
            print(f"\n== Step {position} of {len(args.steps)}: {name} ==\n{HELP[name]}")
            STEPS[name](rec, args)
    except Exception as err:
        print(f"step {rec.step} failed: {type(err).__name__}", file=sys.stderr)
        failed = True
    finally:
        code = _write_outputs(rec, args)
    return 1 if failed else code


if __name__ == "__main__":
    sys.exit(main())
