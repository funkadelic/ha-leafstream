"""Frame-path probe steps. Each takes the recorder and the parsed arguments and records what the controller does."""

import argparse
from collections.abc import Callable

from probe_frames import LEVELS, ask, check_length, stream, walking
from probe_http import Recorder

DISPLAY_BODY = {"write": {"command": "display", "animType": "extControl", "extControlVersion": "v2"}}


def fps(rec: Recorder, args: argparse.Namespace) -> None:
    """Stream at each level, ask about stutter, and set the default rate from the highest clean level."""
    answers = []
    for level in LEVELS:
        if not check_length(rec, args.leds):
            return
        rec.request("PUT", "/effects", DISPLAY_BODY)
        stats = stream(rec.host, walking(args.leds, level), level, args.seconds)
        answer = ask(rec, f"Stutter or missing pucks at {level} fps? [y/n]")
        rec.note("fps_level", {"fps": level, "answer": answer, **stats})
        answers.append(answer.lower())
    clean = 0
    for level, answer in zip(LEVELS, answers, strict=True):
        if answer != "n":
            break
        clean = level
    if clean and args.fps is None:
        args.fps = clean * 3 // 4
    rec.note("fps_choice", {"highest_clean": clean or None, "default": args.fps})


HELP = {
    "fps": "Streams a walking puck at 10, 20, 30, 40 and 60 fps for --seconds each. Say whether it stutters or pucks go missing.",
}

STEPS: dict[str, Callable[[Recorder, argparse.Namespace], None]] = {
    "fps": fps,
}
