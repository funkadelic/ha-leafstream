"""Frame-path probe steps. Each takes the recorder and the parsed arguments and records what the controller does."""

import argparse
import time
from collections.abc import Callable

from probe_frames import LEVELS, Datagrams, Poller, ask, blind_scores, check_length, pack, padded, pattern, stream, walking
from probe_http import EFFECT_SELECT, EFFECTS, STATE_ON, Recorder

DISPLAY_BODY = {"write": {"command": "display", "animType": "extControl", "extControlVersion": "v2"}}


def fps(rec: Recorder, args: argparse.Namespace) -> None:
    """Stream at each level, ask about stutter, and set the default rate from the highest clean level."""
    answers = []
    for level in LEVELS:
        if not check_length(rec, args.leds):
            return
        rec.request("PUT", EFFECTS, DISPLAY_BODY)
        stats = stream(rec.host, walking(args.leds, level), level, args.seconds)
        answer = ask(rec, f"At {level} fps, did the walker jerk, pause, skip, or did a puck drop out? [y/n]")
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
    if args.fps is None:
        raise RuntimeError("no level ran clean; pass --fps for the later steps")


def _padded_frames(leds: int, rate: int, size: int) -> Datagrams:
    return lambda n: [pack(padded(pattern(leds, n * 10 // rate), size))]


def chunk(rec: Recorder, args: argparse.Namespace) -> None:
    """Stream datagrams padded to several record counts and ask which sizes the controller shows cleanly."""
    rate = args.fps or 10
    for size in (150, 183, 184, 300):
        if size < args.leds:  # padding to fewer records than LEDs would drop real ones
            rec.note("chunk_skipped", {"size": size, "reason": f"smaller than --leds {args.leds}"})
            continue
        if not check_length(rec, args.leds):
            return
        rec.request("PUT", EFFECTS, DISPLAY_BODY)
        stream(rec.host, _padded_frames(args.leds, rate, size), rate, args.seconds)
        answer = ask(rec, "Did the walker stutter, freeze, or did the lights not change at all? [y/n]")
        rec.note("chunk_size", {"size": size, "bytes": 2 + 8 * size, "answer": answer})


def delta_hold(rec: Recorder, args: argparse.Namespace) -> None:
    """Send full red, then a frame that only sets LED 0 blue, and ask whether the omitted LEDs stayed red."""
    if not check_length(rec, args.leds):
        return
    rec.request("PUT", EFFECTS, DISPLAY_BODY)
    red = pack([(i, (255, 0, 0)) for i in range(args.leds)])
    stream(rec.host, lambda n: [red], 5, 1)
    stream(rec.host, lambda n: [pack([(0, (0, 0, 255))])], 10, 0.5)
    time.sleep(3)
    rec.note("delta_hold", ask(rec, f"Is the first puck blue and are the other {args.leds - 1} still red? [y/n]"))


def _silence(rec: Recorder, args: argparse.Namespace, gap: int, arm: str) -> bool:
    if not check_length(rec, args.leds):
        return False
    rate = args.fps or 10
    rec.request("PUT", EFFECTS, DISPLAY_BODY)
    stream(rec.host, walking(args.leds, rate), rate, 2)
    green = pack([(i, (0, 255, 0)) for i in range(args.leds)])
    stream(rec.host, lambda n: [green], rate, 0.5)
    poller = Poller(rec, [EFFECT_SELECT, "/"], 0.5)
    if arm == "polled":
        poller.start()
    time.sleep(gap)
    if arm == "polled":
        poller.finish()
    for _ in range(3):
        rec.request("GET", EFFECT_SELECT)
        rec.request("GET", "/")
    held = ask(rec, "Did the pucks stay solid green for the whole pause? [y/n]")
    red = pack([(i, (255, 0, 0)) for i in range(args.leds)])
    stream(rec.host, lambda n: [red], rate, 1)
    applied = ask(rec, "Did the pucks then turn red? [y/n]")
    rec.note("silence_gap", {"gap": gap, "arm": arm, "held": held, "frames_apply": applied})
    return True


def silence(rec: Recorder, args: argparse.Namespace) -> None:
    """Stop frames for 1 to 30 s, once with controller polls through the gap and once with none."""
    for gap in (1, 2, 5, 10, 30):
        for arm in ("polled", "unpolled"):
            if not _silence(rec, args, gap, arm):
                return


def poll_disturb(rec: Recorder, args: argparse.Namespace) -> None:
    """Blind A/B of 20 s streams with and without a 5 s poll; score stutter, then see which was which."""
    rate = args.fps or 10

    def run(arm: str) -> bool:
        if not check_length(rec, args.leds):
            return False
        rec.request("PUT", EFFECTS, DISPLAY_BODY)
        poller = Poller(rec, [EFFECT_SELECT, STATE_ON], 5)
        if arm == "polled":
            poller.start()
        stream(rec.host, walking(args.leds, rate), rate, 20)
        if arm == "polled":
            poller.finish()
        return True

    blind_scores(rec, ["unpolled", "polled"], run, "poll_disturb")


HELP = {
    "fps": (
        "A bright puck walks over dim ones, one puck every 0.3 s, at 10, 20, 30, 40 and 60 fps for --seconds each (default 10).\n"
        "When each run ends the last frame holds, so it stops on whatever puck it reached. That is expected.\n"
        "After each run, answer about the motion while it ran."
    ),
    "chunk": (
        "The same walker four times. Each frame is stuffed with repeated copies of the real puck entries (150, 183, 184, 300)\n"
        "to test oversized network packets. The duplicates are invisible. Answer y if it stuttered, froze, or stayed dark."
    ),
    "delta_hold": "All pucks go red, then a frame changes only the first puck to blue. Check that the others stay red.",
    "silence": (
        "Ten rounds: the walker runs 2 s, all pucks go solid green, then nothing is sent for 1, 2, 5, 10 or 30 s.\n"
        "Then all pucks should turn red. Two questions per round, 20 in all. Each pause runs twice; the halves look the same."
    ),
    "poll_disturb": (
        "The walker runs four times for 20 s. In two runs (you are not told which) the probe asks the controller for its\n"
        "status every 5 s, as the integration does. Score each run for stutter; the end reveals which runs were checked."
    ),
}

STEPS: dict[str, Callable[[Recorder, argparse.Namespace], None]] = {
    "fps": fps,
    "chunk": chunk,
    "delta_hold": delta_hold,
    "silence": silence,
    "poll_disturb": poll_disturb,
}
