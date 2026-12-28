"""Draw the app's mark and render it to the PNGs and the Windows .ico.

uv run python tools/make_app_icon.py

A U built of fingerprint lines on a dark tile; the innermost, in amber, is the hidden one. Up to 24 px
a plainer drawing is used, with two broader lines: three blur into grey there.
"""

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PIL import Image
from PySide6.QtCore import QByteArray, Qt
from PySide6.QtGui import QGuiApplication, QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

ICONS = Path(__file__).resolve().parent.parent / "underprint_app" / "assets" / "icons"
SIZES = (16, 24, 32, 48, 64, 128, 256)
SMALL = 24  # px: up to here the plainer drawing; theme.SMALL_MARK is the same line in the app
TILE, EDGE, IVORY, AMBER = "#17171a", "#3f3f46", "#f1ede4", "#e8a33d"
# Each line of the U: its half width, where its left and right ends begin, its colour.
LINES = ((156, 118, 150, IVORY), (104, 150, 104, IVORY), (52, 112, 140, AMBER))
SMALL_LINES = ((146, 104, 104, IVORY), (52, 104, 104, AMBER))


def svg(lines: tuple, width: int, edge: int) -> str:
    """`edge`: the line that keeps the dark tile a square on a dark page."""
    inset, side = edge / 2, 512 - edge
    us = "".join(
        f'<path stroke="{colour}" d="M{256 - r} {left}V262A{r} {r} 0 0 0 {256 + r} 262V{right}"/>\n'
        for r, left, right, colour in lines
    )
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256" viewBox="0 0 512 512">\n'
        f'<rect x="{inset}" y="{inset}" width="{side}" height="{side}" rx="{112 - inset}" fill="{TILE}" '
        f'stroke="{EDGE}" stroke-width="{edge}"/>\n'
        f'<g fill="none" stroke-width="{width}" stroke-linecap="round">\n{us}</g>\n</svg>\n'
    )


def render(text: str, size: int, to: Path) -> None:
    im = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    im.fill(Qt.GlobalColor.transparent)
    p = QPainter(im)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    QSvgRenderer(QByteArray(text.encode())).render(p)
    p.end()
    im.save(str(to))


def main() -> int:
    app = QGuiApplication(sys.argv)
    images = {}
    for name, size, text in (
        ("app", 1024, svg(LINES, 30, 8)),
        ("app-small", 256, svg(SMALL_LINES, 50, 16)),
    ):
        (ICONS / f"{name}.svg").write_text(text, encoding="utf-8", newline="\n")
        render(text, size, ICONS / f"{name}-{size}.png")
        images[name] = Image.open(ICONS / f"{name}-{size}.png").convert("RGBA")
    layers = [
        images["app-small" if s <= SMALL else "app"].resize((s, s), Image.Resampling.LANCZOS) for s in SIZES
    ]
    layers[-1].save(ICONS / "app.ico", sizes=[(s, s) for s in SIZES], append_images=layers[:-1])
    del app
    print(ICONS)
    return 0


if __name__ == "__main__":
    sys.exit(main())
