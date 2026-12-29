"""Films are read and written with the bundled ffmpeg only, never with OpenCV: the Mac app leaves out the
libraries OpenCV would do it with (THIRD-PARTY-NOTICES.md), so a call that works from source fails there.

In the app's and the engine's code `cv2` is written only as `import cv2` and `cv2.<name>`, so that every use
can be read off the source, and no name used is one of OpenCV's for video files and cameras."""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
VIDEO = re.compile(r"video|^CAP_", re.IGNORECASE)  # VideoCapture, VideoWriter, videoio_registry, CAP_PROP_FPS


def video_uses(source: str) -> list[str]:
    """Each place `source` uses OpenCV for video, or names it in a way that could hide that it does."""
    tree, bad = ast.parse(source), []
    plain = {id(n.value) for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    for n in ast.walk(tree):
        why = None
        if isinstance(n, ast.Import):
            if any(a.name.split(".")[0] == "cv2" and (a.asname or a.name != "cv2") for a in n.names):
                why = "write `import cv2`, under no other name"
        elif isinstance(n, ast.ImportFrom):
            if (n.module or "").split(".")[0] == "cv2":
                why = "write `import cv2`, and take nothing from it by name"
        elif isinstance(n, ast.Attribute):
            if isinstance(n.value, ast.Name) and n.value.id == "cv2" and VIDEO.search(n.attr):
                why = f"cv2.{n.attr} is OpenCV's video: use underprint/video.py (ffmpeg)"
        elif isinstance(n, ast.Name):
            if n.id == "cv2" and id(n) not in plain:
                why = "cv2 itself is handed on: write cv2.<name>"
        elif isinstance(n, ast.Constant) and n.value == "cv2":
            why = "cv2 is looked up by its name: write `import cv2`"
        if why:
            bad.append(f"line {n.lineno}: {why}")
    return bad


def test_no_app_or_engine_code_reads_or_writes_video_with_opencv():
    files = [p for d in ("underprint", "underprint_app") for p in sorted((ROOT / d).rglob("*.py"))]
    sources = {p: p.read_text(encoding="utf-8") for p in files}
    assert sum("import cv2" in s for s in sources.values()) >= 3, "the engine's own files are looked at"
    assert not [f"{p.relative_to(ROOT)}, {bad}" for p, s in sources.items() for bad in video_uses(s)]


@pytest.mark.parametrize(
    "source",
    [
        "import cv2\ncv2.VideoCapture('film.mov')",
        "import cv2\ncv2.VideoWriter('copy.mp4', 0, 24, (64, 36))",
        "import cv2\ncv2.VideoWriter_fourcc(*'mp4v')",
        "import cv2\nn = cv2.CAP_PROP_FRAME_COUNT",
        "import cv2 as cv\ncv.VideoCapture('film.mov')",
        "from cv2 import VideoWriter as Out\nOut('copy.mp4', 0, 24, (64, 36))",
        "from cv2 import *\nVideoCapture(0)",
        "import cv2\nreader = cv2.VideoCapture\nreader('film.mov')",
        "import cv2\ncv = cv2\ncv.VideoWriter('copy.mp4', 0, 24, (64, 36))",
        "import cv2\ngetattr(cv2, 'Video' + 'Capture')(0)",
        "import importlib\nimportlib.import_module('cv2').VideoCapture(0)",
        "import sys\nsys.modules['cv2'].VideoWriter()",
    ],
)
def test_a_call_that_reads_or_writes_video_is_caught(source):
    assert video_uses(source)


def test_image_processing_is_allowed():
    assert not video_uses(
        "import cv2\n"
        "def f(img):\n"
        "    try:\n"
        "        return cv2.resize(img, (8, 8), interpolation=cv2.INTER_AREA), cv2.SIFT_create(nfeatures=9)\n"
        "    except cv2.error:\n"
        "        return None\n"
    )
