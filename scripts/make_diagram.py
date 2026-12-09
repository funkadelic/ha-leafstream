"""Generates the Leafstream README diagram (docs/images/architecture-*.svg) from the repo's brand icon."""

import base64
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ICON = ROOT / "custom_components/leafstream/brand/icon.png"
OUT_DIR = ROOT / "docs/images"

FONT = "-apple-system, 'Segoe UI', Helvetica, Arial, sans-serif"
BRAND = ["#19E3D6", "#1E9BFF", "#5B5BF5", "#B23CF0", "#FF2E88", "#FF7A1A", "#FFC61A"]

THEMES = {
    "light": {
        "card": "#FFFFFF",
        "stroke": "#D0D7DE",
        "text": "#1F2328",
        "muted": "#59636E",
        "pill": "#F2F4F7",
        "pill_text": "#3D444D",
        "dash": "#8C959F",
        "tile": "#F2F4F7",
    },
    "dark": {
        "card": "#161B22",
        "stroke": "#30363D",
        "text": "#E6EDF3",
        "muted": "#9198A1",
        "pill": "#21262D",
        "pill_text": "#C9D1D9",
        "dash": "#6E7681",
        "tile": "#21262D",
    },
}

CARD_W, CARD_H = 250, 250
# Triangle: Leafstream on top, WLED lower left, Nanoleaf lower right.
TOP_Y, BOT_Y = 36, 336
POS = [(30, BOT_Y), (215, TOP_Y), (400, BOT_Y)]
W, H = POS[2][0] + CARD_W + 30, BOT_Y + CARD_H + 36


def text(x: float, y: float, s: str, size: float, color: str, weight: int = 400, anchor: str = "start") -> str:
    return (
        f'<text x="{x}" y="{y}" font-family="{FONT}" font-size="{size}" '
        f'font-weight="{weight}" fill="{color}" text-anchor="{anchor}">{s}</text>'
    )


def card(x: float, y: float, t: dict[str, str], grad: str) -> str:
    return (
        f'<rect x="{x}" y="{y}" width="{CARD_W}" height="{CARD_H}" rx="16" '
        f'fill="{t["card"]}" stroke="{t["stroke"]}"/>'
        f'<rect x="{x + 20}" y="{y}" width="{CARD_W - 40}" height="4" rx="2" fill="url(#{grad})"/>'
    )


def pill(x: float, y: float, label: str, t: dict[str, str]) -> tuple[str, float]:
    w = 14 + len(label) * 7.2
    return (
        f'<rect x="{x}" y="{y}" width="{w:.0f}" height="26" rx="13" fill="{t["pill"]}"/>'
        + text(x + w / 2, y + 17.5, label, 12.5, t["pill_text"], 500, "middle")
    ), w


def elbow(x1: float, y1: float, x2: float, y2: float, color: str, dashed: bool = False, down: bool = False) -> str:
    """Right-angle arrow from (x1, y1) to (x2, y2): vertical then right, or right then down."""
    dash = ' stroke-dasharray="7 6"' if dashed else ""
    if down:
        line = f"M{x1} {y1} H{x2} V{y2 - 10}"
        head = f"M{x2 - 7} {y2 - 12} L{x2} {y2} L{x2 + 7} {y2 - 12} Z"
    else:
        line = f"M{x1} {y1} V{y2} H{x2 - 10}"
        head = f"M{x2 - 12} {y2 - 7} L{x2} {y2} L{x2 - 12} {y2 + 7} Z"
    return (
        f'<path d="{line}" fill="none" stroke="{color}" stroke-width="3" '
        f'stroke-linecap="round" stroke-linejoin="round"{dash}/>'
        f'<path d="{head}" fill="{color}" stroke="{color}" stroke-linejoin="round" stroke-width="1.5"/>'
    )


def grad(gid: str, a: str, b: str, span: str = 'x1="0" x2="1"') -> str:
    return (
        f'<linearGradient id="{gid}" {span}><stop offset="0" stop-color="{a}"/>'
        f'<stop offset="1" stop-color="{b}"/></linearGradient>'
    )


def build(theme: str, icon_b64: str) -> str:
    t = THEMES[theme]
    (c1, y1), (c2, y2), (c3, y3) = POS
    lx, ly = c1 + 60, y2 + 165  # WLED top up, then right into Leafstream's left side
    sx, sy = c3 + 215, y2 + 140  # solid: Leafstream's right side, then down into Nanoleaf
    dx, dy = c3 + 170, y2 + 210  # dashed, nested inside the solid one
    stops = "".join(f'<stop offset="{i / (len(BRAND) - 1):.2f}" stop-color="{c}"/>' for i, c in enumerate(BRAND))
    defs = (
        f'<defs><linearGradient id="g-all" x1="0" x2="1">{stops}</linearGradient>'
        + grad("g1", BRAND[0], BRAND[1])
        + grad("g2", BRAND[2], BRAND[3])
        + grad("g3", BRAND[4], BRAND[6])
        + grad("ga1", BRAND[1], BRAND[2], f'gradientUnits="userSpaceOnUse" x1="{lx}" y1="{y1}" x2="{c2}" y2="{ly}"')
        + grad(
            "ga2",
            BRAND[3],
            BRAND[4],
            f'gradientUnits="userSpaceOnUse" x1="{c2 + CARD_W}" y1="{sy}" x2="{sx}" y2="{y3}"',
        )
        + "</defs>"
    )
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" '
        f'role="img" aria-label="WLED on an ESP32 sends DDP frames to Home Assistant running Leafstream, '
        f'which streams them to the Nanoleaf controller">',
        defs,
    ]

    # Card 1: WLED on an ESP32
    out.append(card(c1, y1, t, "g1"))
    out.append(f'<rect x="{c1 + 24}" y="{y1 + 26}" width="44" height="44" rx="10" fill="{t["tile"]}"/>')
    cx, cy = c1 + 46, y1 + 48
    out.append(
        f'<rect x="{cx - 11}" y="{cy - 11}" width="22" height="22" rx="4" fill="none" stroke="{BRAND[1]}" stroke-width="2.5"/>'
    )
    for d in (-6, 0, 6):
        out.append(
            f'<path d="M{cx - 16} {cy + d} h4 M{cx + 12} {cy + d} h4 M{cx + d} {cy - 16} v4 M{cx + d} {cy + 12} v4" '
            f'stroke="{BRAND[1]}" stroke-width="2" stroke-linecap="round"/>'
        )
    out.extend([text(c1 + 82, y1 + 46, "WLED", 21, t["text"], 600), text(c1 + 82, y1 + 67, "on an ESP32", 14, t["muted"])])
    px, py = c1 + 24, y1 + 112
    for row in (["Effects", "Segments"], ["Presets"]):
        x: float = px
        for label in row:
            s, w = pill(x, py, label, t)
            out.append(s)
            x += w + 8
        py += 34
    out.append(text(c1 + 24, y1 + 222, "No LEDs wired to the board", 13, t["muted"]))

    # Card 2: Leafstream in Home Assistant
    out.extend(
        [
            card(c2, y2, t, "g2"),
            f'<image x="{c2 + 22}" y="{y2 + 24}" width="48" height="48" href="data:image/png;base64,{icon_b64}"/>',
        ]
    )
    out.extend(
        [
            text(c2 + 82, y2 + 46, "Leafstream", 21, t["text"], 600),
            text(c2 + 82, y2 + 67, "in Home Assistant", 14, t["muted"]),
        ]
    )
    lines = ["Receives WLED frames", "Converts them to Nanoleaf", "frames, one color per puck", "Streams while WLED sends"]
    y = y2 + 118
    for i, s in enumerate(lines):
        bullet = i in (0, 1, 3)
        if bullet:
            out.append(f'<circle cx="{c2 + 30}" cy="{y - 4.5}" r="3" fill="url(#g-all)"/>')
        out.append(text(c2 + 42, y, s, 13.5, t["text"]))
        y += 26 if i != 1 else 22
    # Card 3: Nanoleaf controller and pucks
    out.extend([card(c3, y3, t, "g3"), f'<rect x="{c3 + 24}" y="{y3 + 26}" width="44" height="44" rx="10" fill="{t["tile"]}"/>'])
    for i, col in enumerate(("#1E9BFF", "#B23CF0", "#FF7A1A")):
        out.append(f'<circle cx="{c3 + 34 + i * 12}" cy="{y3 + 48}" r="4.5" fill="{col}"/>')
    out.extend(
        [
            text(c3 + 82, y3 + 46, "Nanoleaf", 21, t["text"], 600),
            text(c3 + 82, y3 + 67, "controller and pucks", 14, t["muted"]),
        ]
    )
    puck_cols = [*BRAND, "#19E3D6"]
    for i, col in enumerate(puck_cols):
        x = c3 + 34 + i * 26
        out.append(f'<circle cx="{x}" cy="{y3 + 140}" r="10" fill="{col}" opacity="0.22"/>')
    out.append(f'<line x1="{c3 + 24}" y1="{y3 + 140}" x2="{c3 + 226}" y2="{y3 + 140}" stroke="{t["stroke"]}" stroke-width="2"/>')
    # redraw pucks above the wire
    for i, col in enumerate(puck_cols):
        x = c3 + 34 + i * 26
        out.append(f'<circle cx="{x}" cy="{y3 + 140}" r="6" fill="{col}"/>')
    out.extend(
        [
            text(c3 + 24, y3 + 190, "Each puck shows its own", 13.5, t["text"]),
            text(c3 + 24, y3 + 210, "color from WLED", 13.5, t["text"]),
        ]
    )

    # Arrows and labels
    out.extend(
        [
            elbow(lx, y1 - 14, c2 - 14, ly, "url(#ga1)"),
            text((lx + c2) / 2, ly - 30, "DDP over UDP", 13.5, t["text"], 600, "middle"),
            text((lx + c2) / 2, ly - 12, "port 4048", 13, t["muted"], 400, "middle"),
            elbow(c2 + CARD_W + 14, sy, sx, y3 - 14, "url(#ga2)", down=True),
            text((c2 + CARD_W + sx) / 2, sy - 30, "Streaming frames", 13.5, t["text"], 600, "middle"),
            text((c2 + CARD_W + sx) / 2, sy - 12, "UDP port 60222", 13, t["muted"], 400, "middle"),
            elbow(c2 + CARD_W + 14, dy, dx, y3 - 14, t["dash"], dashed=True, down=True),
            text((c2 + CARD_W + sx) / 2, dy - 30, "Setup and status", 13.5, t["text"], 600, "middle"),
            text((c2 + CARD_W + sx) / 2, dy - 12, "HTTP port 16021", 13, t["muted"], 400, "middle"),
            "</svg>",
        ]
    )
    return "\n".join(out)


if __name__ == "__main__":
    b64 = base64.b64encode(ICON.read_bytes()).decode()
    for theme in THEMES:
        (OUT_DIR / f"architecture-{theme}.svg").write_text(build(theme, b64) + "\n", encoding="utf-8", newline="\n")
