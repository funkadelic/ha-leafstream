"""Frame-path probe steps. Each takes the recorder and the parsed arguments and records what the controller does."""

import argparse
import time
from collections.abc import Callable

from probe_frames import LEVELS, Datagrams, Poller, ask, blind_scores, check_length, pack, padded, pattern, stream, walking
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


def _padded_frames(leds: int, rate: int, size: int) -> Datagrams:
    return lambda n: [pack(padded(pattern(leds, n * 10 // rate), size))]


def chunk(rec: Recorder, args: argparse.Namespace) -> None:
    """Stream datagrams padded to several record counts and ask which sizes the controller shows cleanly."""
    rate = args.fps or 10
    for size in (150, 183, 184, 300):
        if not check_length(rec, args.leds):
            return
        rec.request("PUT", "/effects", DISPLAY_BODY)
        stream(rec.host, _padded_frames(args.leds, rate, size), rate, args.seconds)
        answer = ask(rec, "Stutter or missing pucks? [y/n]")
        rec.note("chunk_size", {"size": size, "bytes": 2 + 8 * size, "answer": answer})


def delta_hold(rec: Recorder, args: argparse.Namespace) -> None:
    """Send full red, then a frame that only sets LED 0 blue, and ask whether the omitted LEDs stayed red."""
    if not check_length(rec, args.leds):
        return
    rec.request("PUT", "/effects", DISPLAY_BODY)
    red = pack([(i, (255, 0, 0)) for i in range(args.leds)])
    stream(rec.host, lambda n: [red], 5, 1)
    stream(rec.host, lambda n: [pack([(0, (0, 0, 255))])], 10, 0.5)
    time.sleep(3)
    rec.note("delta_hold", ask(rec, "Is LED 0 blue and are the other pucks still red? [y/n]"))


def _silence(rec: Recorder, args: argparse.Namespace, gap: int, arm: str) -> bool:
    if not check_length(rec, args.leds):
        return False
    rate = args.fps or 10
    rec.request("PUT", "/effects", DISPLAY_BODY)
    stream(rec.host, walking(args.leds, rate), rate, 2)
    green = pack([(i, (0, 255, 0)) for i in range(args.leds)])
    stream(rec.host, lambda n: [green], rate, 0.5)
    poller = Poller(rec, ["/effects/select", "/"], 0.5)
    if arm == "polled":
        poller.start()
    time.sleep(gap)
    if arm == "polled":
        poller.finish()
    for _ in range(3):
        rec.request("GET", "/effects/select")
        rec.request("GET", "/")
    held = ask(rec, "Did the lights keep the green frame? [y/n]")
    red = pack([(i, (255, 0, 0)) for i in range(args.leds)])
    stream(rec.host, lambda n: [red], rate, 1)
    applied = ask(rec, "Did the lights turn red? [y/n]")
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
        rec.request("PUT", "/effects", DISPLAY_BODY)
        poller = Poller(rec, ["/effects/select", "/state/on"], 5)
        if arm == "polled":
            poller.start()
        stream(rec.host, walking(args.leds, rate), rate, 20)
        if arm == "polled":
            poller.finish()
        return True

    blind_scores(rec, ["unpolled", "polled"], run, "poll_disturb")


HELP = {
    "fps": "Streams a walking puck at 10, 20, 30, 40 and 60 fps for --seconds each. Say whether it stutters or pucks go missing.",
    "chunk": "Streams datagrams padded to 150, 183, 184 and 300 records. 183 records (1466 bytes) is the max for a 1500 MTU.",
    "delta_hold": "Sends full red, then a frame that sets only LED 0 blue. Check whether the other pucks stay red.",
    "silence": "Stops frames for 1, 2, 5, 10 and 30 s, each polled then unpolled. Does the last frame hold, do new ones apply?",
    "poll_disturb": "Four 20 s streams in blind order, two with polling. Score stutter 0 to 3 after each.",
}

STEPS: dict[str, Callable[[Recorder, argparse.Namespace], None]] = {
    "fps": fps,
    "chunk": chunk,
    "delta_hold": delta_hold,
    "silence": silence,
    "poll_disturb": poll_disturb,
}
