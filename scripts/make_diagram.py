"""Generates the leafstream README architecture diagram in light and dark themes."""

import base64
import sys
from pathlib import Path

W, H = 1200, 322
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

CARD_W, CARD_H, CARD_Y = 250, 250, 36
CARD_X = [30, 475, 920]


def text(x: float, y: float, s: str, size: float, color: str, weight: int = 400, anchor: str = "start") -> str:
    return (
        f'<text x="{x}" y="{y}" font-family="{FONT}" font-size="{size}" '
        f'font-weight="{weight}" fill="{color}" text-anchor="{anchor}">{s}</text>'
    )


def card(x: float, t: dict[str, str], grad: str) -> str:
    return (
        f'<rect x="{x}" y="{CARD_Y}" width="{CARD_W}" height="{CARD_H}" rx="16" '
        f'fill="{t["card"]}" stroke="{t["stroke"]}"/>'
        f'<rect x="{x + 20}" y="{CARD_Y}" width="{CARD_W - 40}" height="4" rx="2" fill="url(#{grad})"/>'
    )


def pill(x: float, y: float, label: str, t: dict[str, str]) -> tuple[str, float]:
    w = 14 + len(label) * 7.2
    return (
        f'<rect x="{x}" y="{y}" width="{w:.0f}" height="26" rx="13" fill="{t["pill"]}"/>'
        + text(x + w / 2, y + 17.5, label, 12.5, t["pill_text"], 500, "middle")
    ), w


def arrow(x1: float, x2: float, y: float, color: str, dashed: bool = False) -> str:
    dash = ' stroke-dasharray="7 6"' if dashed else ""
    return (
        f'<line x1="{x1}" y1="{y}" x2="{x2 - 10}" y2="{y}" stroke="{color}" '
        f'stroke-width="3" stroke-linecap="round"{dash}/>'
        f'<path d="M{x2 - 12} {y - 7} L{x2} {y} L{x2 - 12} {y + 7} Z" fill="{color}" '
        f'stroke="{color}" stroke-linejoin="round" stroke-width="1.5"/>'
    )


def build(theme: str, icon_b64: str) -> str:
    t = THEMES[theme]
    c1, c2, c3 = CARD_X
    stops = "".join(f'<stop offset="{i / (len(BRAND) - 1):.2f}" stop-color="{c}"/>' for i, c in enumerate(BRAND))
    defs = (
        f'<defs><linearGradient id="g-all" x1="0" x2="1">{stops}</linearGradient>'
        '<linearGradient id="g1" x1="0" x2="1"><stop offset="0" stop-color="#19E3D6"/>'
        '<stop offset="1" stop-color="#1E9BFF"/></linearGradient>'
        '<linearGradient id="g2" x1="0" x2="1"><stop offset="0" stop-color="#5B5BF5"/>'
        '<stop offset="1" stop-color="#B23CF0"/></linearGradient>'
        '<linearGradient id="g3" x1="0" x2="1"><stop offset="0" stop-color="#FF2E88"/>'
        '<stop offset="1" stop-color="#FFC61A"/></linearGradient>'
        '<linearGradient id="ga1" gradientUnits="userSpaceOnUse" x1="280" x2="475">'
        '<stop offset="0" stop-color="#1E9BFF"/><stop offset="1" stop-color="#5B5BF5"/></linearGradient>'
        '<linearGradient id="ga2" gradientUnits="userSpaceOnUse" x1="725" x2="920">'
        '<stop offset="0" stop-color="#B23CF0"/><stop offset="1" stop-color="#FF2E88"/></linearGradient>'
        "</defs>"
    )
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" '
        f'role="img" aria-label="WLED on an ESP32 sends DDP frames to Home Assistant running leafstream, '
        f'which streams them to the Nanoleaf controller">',
        defs,
    ]

    # Card 1: WLED on an ESP32
    out.append(card(c1, t, "g1"))
    out.append(f'<rect x="{c1 + 24}" y="{CARD_Y + 26}" width="44" height="44" rx="10" fill="{t["tile"]}"/>')
    cx, cy = c1 + 46, CARD_Y + 48
    out.append(
        f'<rect x="{cx - 11}" y="{cy - 11}" width="22" height="22" rx="4" fill="none" stroke="#1E9BFF" stroke-width="2.5"/>'
    )
    for d in (-6, 0, 6):
        out.append(
            f'<path d="M{cx - 16} {cy + d} h4 M{cx + 12} {cy + d} h4 M{cx + d} {cy - 16} v4 M{cx + d} {cy + 12} v4" '
            'stroke="#1E9BFF" stroke-width="2" stroke-linecap="round"/>'
        )
    out.append(text(c1 + 82, CARD_Y + 46, "WLED", 21, t["text"], 600))
    out.append(text(c1 + 82, CARD_Y + 67, "on an ESP32", 14, t["muted"]))
    px, py = c1 + 24, CARD_Y + 112
    for row in (["Effects", "Segments"], ["Presets"]):
        x: float = px
        for label in row:
            s, w = pill(x, py, label, t)
            out.append(s)
            x += w + 8
        py += 34
    out.append(text(c1 + 24, CARD_Y + 222, "No LEDs wired to the board", 13, t["muted"]))

    # Card 2: leafstream in Home Assistant
    out.append(card(c2, t, "g2"))
    out.append(f'<image x="{c2 + 22}" y="{CARD_Y + 24}" width="48" height="48" href="data:image/png;base64,{icon_b64}"/>')
    out.append(text(c2 + 82, CARD_Y + 46, "leafstream", 21, t["text"], 600))
    out.append(text(c2 + 82, CARD_Y + 67, "in Home Assistant", 14, t["muted"]))
    lines = ["Receives WLED frames", "Converts them to Nanoleaf", "frames, one color per puck", "Keeps streaming mode on"]
    y = CARD_Y + 118
    for i, s in enumerate(lines):
        bullet = i in (0, 1, 3)
        if bullet:
            out.append(f'<circle cx="{c2 + 30}" cy="{y - 4.5}" r="3" fill="url(#g-all)"/>')
        out.append(text(c2 + 42, y, s, 13.5, t["text"]))
        y += 26 if i != 1 else 22
    # Card 3: Nanoleaf controller and pucks
    out.append(card(c3, t, "g3"))
    out.append(f'<rect x="{c3 + 24}" y="{CARD_Y + 26}" width="44" height="44" rx="10" fill="{t["tile"]}"/>')
    for i, col in enumerate(("#1E9BFF", "#B23CF0", "#FF7A1A")):
        out.append(f'<circle cx="{c3 + 34 + i * 12}" cy="{CARD_Y + 48}" r="4.5" fill="{col}"/>')
    out.append(text(c3 + 82, CARD_Y + 46, "Nanoleaf", 21, t["text"], 600))
    out.append(text(c3 + 82, CARD_Y + 67, "controller and pucks", 14, t["muted"]))
    puck_cols = [*BRAND, "#19E3D6"]
    for i, col in enumerate(puck_cols):
        x = c3 + 34 + i * 26
        out.append(f'<circle cx="{x}" cy="{CARD_Y + 140}" r="10" fill="{col}" opacity="0.22"/>')
        out.append(f'<circle cx="{x}" cy="{CARD_Y + 140}" r="6" fill="{col}"/>')
    out.append(
        f'<line x1="{c3 + 24}" y1="{CARD_Y + 140}" x2="{c3 + 226}" y2="{CARD_Y + 140}" stroke="{t["stroke"]}" stroke-width="2"/>'
    )
    # redraw pucks above the wire
    for i, col in enumerate(puck_cols):
        x = c3 + 34 + i * 26
        out.append(f'<circle cx="{x}" cy="{CARD_Y + 140}" r="6" fill="{col}"/>')
    out.append(text(c3 + 24, CARD_Y + 190, "Each puck shows its own", 13.5, t["text"]))
    out.append(text(c3 + 24, CARD_Y + 210, "color from WLED", 13.5, t["text"]))

    # Arrows and labels
    mid = CARD_Y + CARD_H / 2
    out.append(arrow(c1 + CARD_W + 14, c2 - 14, mid, "url(#ga1)"))
    out.append(text((c1 + CARD_W + c2) / 2, mid - 16, "DDP over UDP", 13.5, t["text"], 600, "middle"))
    out.append(text((c1 + CARD_W + c2) / 2, mid + 28, "port 4048", 13, t["muted"], 400, "middle"))
    ax = (c2 + CARD_W + c3) / 2
    out.append(arrow(c2 + CARD_W + 14, c3 - 14, mid - 30, "url(#ga2)"))
    out.append(text(ax, mid - 46, "Streaming frames", 13.5, t["text"], 600, "middle"))
    out.append(text(ax, mid - 6, "UDP port 60222", 13, t["muted"], 400, "middle"))
    out.append(arrow(c2 + CARD_W + 14, c3 - 14, mid + 36, t["dash"], dashed=True))
    out.append(text(ax, mid + 62, "Setup and status", 13.5, t["text"], 600, "middle"))
    out.append(text(ax, mid + 80, "HTTP port 16021", 13, t["muted"], 400, "middle"))
    out.append("</svg>")
    return "\n".join(out)


if __name__ == "__main__":
    icon = Path(sys.argv[1]).read_bytes()
    out_dir = Path(sys.argv[2])
    b64 = base64.b64encode(icon).decode()
    for theme in THEMES:
        (out_dir / f"architecture-{theme}.svg").write_text(build(theme, b64))
