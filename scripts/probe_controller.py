#!/usr/bin/env python3
"""Record what a Nanoleaf controller answers, with the token and identifying values redacted.

Stdlib only; it never imports the integration. The raw log (token masked, other fields kept)
goes to ~/.leafstream-probe/ with mode 0600. The redacted capture is safe to share.

Usage:
    python scripts/probe_controller.py --steps info --fixtures-dir tests/fixtures

    # Steps: info, badtoken, display, off, scene, reboot. display, off, scene and reboot touch the lights.
    # Flags: --host (default env LEAFSTREAM_HOST), --token-env (default LEAFSTREAM_TOKEN; --token works but warns),
    # --steps (comma list), --chunk (LEDs per datagram), --out (redacted capture path),
    # --fixtures-dir (write get_root.json and get_length.json from the info step).
    python scripts/probe_controller.py --host 192.0.2.1 --steps info,badtoken --out capture.json

    # Check the redactor and frame packer without touching a controller.
    python scripts/probe_controller.py --selftest
"""

import argparse
import json
import os
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from probe_http import (
    IPV4_PLACEHOLDER,
    NAME_PLACEHOLDER,
    SERIAL_PLACEHOLDER,
    TOKEN_PLACEHOLDER,
    Recorder,
    collect_secrets,
    mask,
    redact,
)
from probe_steps import HELP, RED, STEPS, pack_datagrams

LOG_DIR = Path("~/.leafstream-probe").expanduser()
FIXTURES = {"/": "get_root.json", "/length": "get_length.json"}


def _steps(value: str) -> list[str]:
    names = [name.strip() for name in value.split(",") if name.strip()]
    unknown = [name for name in names if name not in STEPS]
    if unknown or not names:
        raise argparse.ArgumentTypeError(f"unknown steps {unknown}; choose from {', '.join(STEPS)}")
    return names


def _bounded(minimum: int, maximum: int | None = None) -> Callable[[str], int]:
    def parse(value: str) -> int:
        number = int(value)
        if number < minimum:
            raise argparse.ArgumentTypeError(f"must be >= {minimum}")
        if maximum is not None and number > maximum:
            raise argparse.ArgumentTypeError(f"must be <= {maximum}")
        return number

    return parse


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Record a Nanoleaf controller's answers, redacted.")
    parser.add_argument("--host", default=os.environ.get("LEAFSTREAM_HOST"), help="controller address")
    parser.add_argument("--token-env", default="LEAFSTREAM_TOKEN", help="environment variable holding the token")
    parser.add_argument("--token", help="token (prefer --token-env, which keeps it out of shell history)")
    parser.add_argument("--steps", type=_steps, default=["info"], help=f"comma list of: {', '.join(STEPS)}")
    parser.add_argument("--chunk", type=_bounded(1), default=150, help="LEDs per UDP datagram")
    parser.add_argument("--led", type=_bounded(0), help="light only this LED index red, the rest black")
    parser.add_argument("--out", type=Path, default=LOG_DIR / "capture.json", help="redacted capture path")
    parser.add_argument("--fixtures-dir", type=Path, help="write the redacted GET / and GET /length bodies here")
    parser.add_argument("--selftest", action="store_true", help="check the redactor and frame packer, then exit")
    return parser.parse_args(argv)


def _write_private(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as handle:
        handle.write(json.dumps(data, indent=2) + "\n")
    path.chmod(0o600)


def _write_outputs(rec: Recorder, args: argparse.Namespace) -> int:
    LOG_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    LOG_DIR.chmod(0o700)
    secrets = collect_secrets(rec.host, rec.token, rec.records)
    _write_private(LOG_DIR / f"raw-{int(time.time())}.json", mask(rec.records, {rec.token: TOKEN_PLACEHOLDER}))
    redacted = redact(rec.records, secrets)
    _write_private(args.out, redacted)
    if args.fixtures_dir is None:
        return 0
    found = {
        FIXTURES[r["path"]]: r["body"]
        for r in redacted
        if r["step"] == "info" and r["path"] in FIXTURES and r["status"] == 200 and isinstance(r["body"], dict)
    }
    if len(found) != len(FIXTURES):
        print("fixtures not written: the info step got no 200 JSON object for both GET / and GET /length", file=sys.stderr)
        return 1
    args.fixtures_dir.mkdir(parents=True, exist_ok=True)
    for name, body in found.items():
        (args.fixtures_dir / name).write_text(json.dumps(body, indent=2) + "\n")
    return 0


def _selftest() -> int:
    secrets = {
        "TOKEN123": TOKEN_PLACEHOLDER,
        "10.1.2.3": IPV4_PLACEHOLDER,
        "SN99": SERIAL_PLACEHOLDER,
        "My Lights": NAME_PLACEHOLDER,
    }
    url = redact("http://10.1.2.3:16021/api/v1/TOKEN123/effects", secrets)
    nested = redact(
        {"a": [{"serialNo": "SN99", "model": "X", "note": "My Lights at 10.9.8.7 mac aa:bb:cc:dd:ee:ff"}]},
        secrets,
    )
    entry = nested["a"][0]
    checks = {
        "url token": "TOKEN123" not in url and "10.1.2.3" not in url,
        "nested serial": entry["serialNo"] == SERIAL_PLACEHOLDER,
        "nested name and addresses": entry["note"] == f"{NAME_PLACEHOLDER} at {IPV4_PLACEHOLDER} mac 00:00:5E:00:53:00",
        "plain value kept": entry["model"] == "X",
        "one red led": pack_datagrams(1, RED, 150) == [bytes.fromhex("00010000ff0000000000")],
        "chunked frame": [d[:2] for d in pack_datagrams(3, RED, 2)] == [b"\x00\x02", b"\x00\x01"],
        "one led only": pack_datagrams(2, RED, 150, only=1) == [bytes.fromhex("000200000000000000000001ff0000000000")],
    }
    failed = [name for name, ok in checks.items() if not ok]
    if failed:
        print(f"selftest: FAILED ({', '.join(failed)})", file=sys.stderr)
        return 1
    print("selftest: ok")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    if args.token:
        print("warning: --token leaves the token in shell history and the process list; use --token-env instead", file=sys.stderr)
    if args.selftest:
        return _selftest()
    token = args.token or os.environ.get(args.token_env)
    if not args.host or not token:
        print(f"need --host (or LEAFSTREAM_HOST) and a token in ${args.token_env} (or --token)", file=sys.stderr)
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
