"""The Windows .ico and the macOS .iconset (iconutil turns it into .icns) from the app's own
drawings (tools/make_app_icon.py): the plainer one up to 24 px."""

import shutil
import sys
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
ICONS = ROOT / "underprint_app" / "assets" / "icons"
OUT = ROOT / "packaging" / "build-assets"


def main() -> None:
    OUT.mkdir(exist_ok=True)
    shutil.copyfile(ICONS / "app.ico", OUT / "underprint.ico")
    if sys.platform == "darwin":
        large = Image.open(ICONS / "app-1024.png").convert("RGBA")
        small = Image.open(ICONS / "app-small-256.png").convert("RGBA")
        iconset = OUT / "underprint.iconset"
        iconset.mkdir(exist_ok=True)
        for s in (16, 32, 128, 256, 512):
            for px, name in ((s, f"icon_{s}x{s}.png"), (2 * s, f"icon_{s}x{s}@2x.png")):
                source = small if px <= 24 else large
                source.resize((px, px), Image.Resampling.LANCZOS).save(iconset / name)
    print(OUT)


if __name__ == "__main__":
    main()
