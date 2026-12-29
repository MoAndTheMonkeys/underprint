"""Draw the app's mark and render it to the PNGs and the Windows .ico.

uv run python tools/make_app_icon.py

A fingerprint of ivory lines on a dark tile, with one yellow eye at its centre. Up to 24 px a plainer
drawing is used, with two broader lines: the full set blurs into grey there.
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
DOCS = ICONS.parents[2] / "docs" / "images" / "icon.png"
SIZES = (16, 24, 32, 48, 64, 128, 256)
SMALL = 24  # px: up to here the plainer drawing; theme.SMALL_MARK is the same line in the app
TILE, EDGE, IVORY, YELLOW = "#11131B", "#3f3f46", "#FFF9EC", "#FFD070"
LINES = (
    (
        "M79.20 278.88C79.20 376.52 158.36 455.68 256.00 455.68"
        "C353.64 455.68 432.80 376.52 432.80 278.88L432.77 229.89"
        "C431.42 154.83 382.80 88.80 311.51 65.24C240.22 41.68 161.83 65.72 116.01 125.20"
        "C112.66 130.55 114.26 137.61 119.59 140.99C124.93 144.37 131.99 142.79 135.39 137.47"
        "C176.09 86.15 244.80 66.20 306.65 87.75C368.50 109.30 409.93 167.63 409.92 233.13"
        "L409.89 281.67C408.36 366.13 339.06 433.56 254.60 432.79"
        "C170.14 432.02 102.07 363.33 102.08 278.87L102.05 215.67"
        "C101.62 209.53 96.39 204.83 90.24 205.05C84.08 205.26 79.20 210.32 79.20 216.48"
        "L79.20 278.88ZM124.96 278.88C124.96 351.25 183.63 409.92 256.00 409.92"
        "C328.37 409.92 387.04 351.25 387.04 278.88L387.01 242.71"
        "C386.58 236.57 381.35 231.87 375.20 232.09C369.04 232.30 364.16 237.36 364.16 243.52"
        "L364.14 281.05C362.95 340.35 314.22 387.63 254.91 387.03"
        "C195.60 386.44 147.83 338.18 147.84 278.87L147.86 230.95"
        "C148.72 189.12 173.61 151.53 211.79 134.42C249.97 117.31 294.59 123.74 326.39 150.93"
        "C331.53 154.45 338.55 153.21 342.18 148.13C345.80 143.05 344.69 136.01 339.68 132.29"
        "C300.59 99.85 246.28 92.93 200.30 114.52C154.32 136.11 124.97 182.33 124.96 233.12"
        "L124.96 278.88ZM341.28 278.88C341.28 325.98 303.10 364.16 256.00 364.16"
        "C208.90 364.16 170.72 325.98 170.72 278.88C170.72 231.78 208.90 193.60 256.00 193.60"
        "C303.10 193.60 341.28 231.78 341.28 278.88ZM318.40 278.88"
        "C318.40 313.34 290.46 341.28 256.00 341.28C221.54 341.28 193.60 313.34 193.60 278.88"
        "C193.60 244.42 221.54 216.48 256.00 216.48C290.46 216.48 318.40 244.42 318.40 278.88Z"
        "M266.87 148.24C244.48 146.35 221.99 150.30 201.58 159.69"
        "C196.14 162.86 194.29 169.82 197.41 175.29C200.54 180.75 207.49 182.67 212.98 179.59"
        "C241.13 167.41 273.13 167.71 301.05 180.43C306.97 182.40 313.37 179.27 315.46 173.39"
        "C317.54 167.51 314.54 161.05 308.70 158.85C295.44 153.02 281.30 149.44 266.87 148.24Z"
    ),
)
EYE = (
    (
        "M300.72 267.44C300.72 282.95 288.15 295.52 272.64 295.52"
        "C257.13 295.52 244.56 282.95 244.56 267.44C244.56 251.93 257.13 239.36 272.64 239.36"
        "C288.15 239.36 300.72 251.93 300.72 267.44Z"
    ),
)
SMALL_LINES = (
    (
        "M449.00 236.00C449.01 153.32 396.35 79.82 318.05 53.25"
        "C239.76 26.68 153.24 52.94 102.93 118.55C96.77 127.90 99.03 140.44 108.06 147.06"
        "C117.10 153.67 129.74 152.02 136.78 143.32C176.40 92.36 244.03 72.22 305.07 93.20"
        "C366.12 114.18 407.08 171.64 407.00 236.18L407.00 275.82"
        "C407.06 329.81 378.30 379.72 331.55 406.74C284.81 433.75 227.19 433.75 180.45 406.74"
        "C133.70 379.72 104.94 329.81 105.00 275.82L104.97 234.97"
        "C104.42 223.59 94.88 214.73 83.48 215.01C72.09 215.29 63.00 224.60 63.00 236.00L63.00 276.37"
        "C63.21 382.88 149.67 469.10 256.18 469.00C362.70 468.90 449.00 382.52 449.00 276.00"
        "L449.00 236.00ZM368.00 256.00C368.00 317.86 317.86 368.00 256.00 368.00"
        "C194.14 368.00 144.00 317.86 144.00 256.00C144.00 194.14 194.14 144.00 256.00 144.00"
        "C317.86 144.00 368.00 194.14 368.00 256.00ZM328.00 256.00"
        "C328.00 295.76 295.76 328.00 256.00 328.00C216.24 328.00 184.00 295.76 184.00 256.00"
        "C184.00 216.24 216.24 184.00 256.00 184.00C295.76 184.00 328.00 216.24 328.00 256.00Z"
    ),
)
SMALL_EYE = (
    (
        "M313.35 241.94C313.35 262.37 296.78 278.94 276.35 278.94"
        "C255.92 278.94 239.35 262.37 239.35 241.94C239.35 221.51 255.92 204.94 276.35 204.94"
        "C296.78 204.94 313.35 221.51 313.35 241.94Z"
    ),
)


def svg(lines: tuple, eye: tuple, edge: int) -> str:
    """`edge`: the line that keeps the dark tile a square on a dark page."""
    inset, side = edge / 2, 512 - edge
    shapes = "".join(
        f'<path fill="{colour}" fill-rule="evenodd" d="{d}"/>\n'
        for colour, ds in ((IVORY, lines), (YELLOW, eye))
        for d in ds
    )
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256" viewBox="0 0 512 512">\n'
        f'<rect x="{inset}" y="{inset}" width="{side}" height="{side}" rx="{112 - inset}" fill="{TILE}" '
        f'stroke="{EDGE}" stroke-width="{edge}"/>\n{shapes}</svg>\n'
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
        ("app", 1024, svg(LINES, EYE, 8)),
        ("app-small", 256, svg(SMALL_LINES, SMALL_EYE, 16)),
    ):
        (ICONS / f"{name}.svg").write_text(text, encoding="utf-8", newline="\n")
        render(text, size, ICONS / f"{name}-{size}.png")
        images[name] = Image.open(ICONS / f"{name}-{size}.png").convert("RGBA")
    layers = [
        images["app-small" if s <= SMALL else "app"].resize((s, s), Image.Resampling.LANCZOS) for s in SIZES
    ]
    layers[-1].save(ICONS / "app.ico", sizes=[(s, s) for s in SIZES], append_images=layers[:-1])
    images["app"].resize((192, 192), Image.Resampling.LANCZOS).save(DOCS)
    del app
    print(ICONS)
    return 0


if __name__ == "__main__":
    sys.exit(main())
