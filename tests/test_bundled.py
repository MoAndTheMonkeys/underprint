"""What the packages carry (packaging/bundled.py): nothing the app never uses, and a licence for each
library, checked on the finished app of every build."""

import importlib.util
import re
import struct
from importlib import metadata
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
spec = importlib.util.spec_from_file_location("bundled", ROOT / "packaging" / "bundled.py")
bundled = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bundled)
NOTICES = ROOT / "packaging" / "licenses" / "library-notices.txt"


def app(tmp_path: Path, *libraries: str) -> Path:
    """A finished app's folder: `libraries`, and every licence file the rules name."""
    for rel in libraries:
        f = tmp_path / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"MZ" + bytes(8))
    for r in bundled.RULES:
        f = tmp_path / r.licence.replace("*", "1.0")
        f.parent.mkdir(parents=True, exist_ok=True)
        with f.open("a", encoding="utf-8") as out:
            out.write("\n".join(r.words) + "\n")
    return tmp_path


def test_a_library_with_a_licence_passes(tmp_path):
    base = app(tmp_path, "PySide6/Qt6Core.dll", "scipy/optimize/_highspy/_core.cp314-win_amd64.pyd")
    assert bundled.problems(base, {"numpy", "PySide6"}) == []


@pytest.mark.parametrize(
    "stranger",
    [
        "PySide6/opengl32sw.dll",
        "cv2/__dot__dylibs/libavcodec.63.1.102.dylib",
        "cv2/__dot__dylibs/libX11.6.dylib",
        "newlib/_native.pyd",
    ],
)
def test_a_library_nobody_wrote_a_licence_entry_for_stops_the_build(tmp_path, stranger):
    (found,) = bundled.problems(app(tmp_path, stranger), set())
    assert stranger.replace("__dot__", ".") in found, "as PyInstaller names a folder that starts with a dot"


def test_a_file_is_known_as_a_library_by_what_it_is_not_by_its_name(tmp_path):
    (found,) = bundled.problems(app(tmp_path, "data/blob"), set())
    assert "data/blob" in found


def test_a_licence_text_that_is_missing_or_not_whole_stops_the_build(tmp_path):
    base = app(tmp_path, "scipy/optimize/_highspy/_core.pyd")
    (base / "licenses" / "library-notices.txt").write_text("nothing about it", encoding="utf-8")
    assert any("subprojects/highs" in p for p in bundled.problems(base, set()))
    (base / "licenses" / "library-notices.txt").unlink()
    assert any("library-notices.txt" in p for p in bundled.problems(base, set()))


def test_a_python_package_without_an_entry_stops_the_build(tmp_path):
    (found,) = bundled.problems(app(tmp_path), {"numpy", "typing_extensions"})
    assert "typing_extensions" in found


def test_the_notices_are_for_the_versions_this_build_packs():
    text = NOTICES.read_text(encoding="utf-8")
    assert bundled.stale(text) == []
    old = text.replace(f"Qt {metadata.version('pyside6-essentials')}", "Qt 6.0.0")
    assert any("pyside6" in p for p in bundled.stale(old))
    assert any("pem 4" in p for p in bundled.stale(re.sub(r"Rust crate pem \S+", "", text)))


def test_parts_whose_licence_was_once_missing_are_in_the_notices():
    text = " ".join(NOTICES.read_text(encoding="utf-8").split())
    for owner in (
        "subprojects/highs/LICENSE.txt",
        "Rust crate asn1 ",
        "Rust crate openssl-sys ",
        "Rust crate pem ",
    ):
        assert owner in text, owner
    for owner in (
        "HiGHS",
        "INRIA, CMU and Microsoft Corporation",
        "PCRE2",
        "HarfBuzz",
        "KleidiCV",
        "Microsoft Distributable Code",
    ):
        assert owner in text, owner


def macho(libraries: list[str], bind: bytes, lazy: bytes) -> bytes:
    """A small 64-bit Mach-O library: its load commands and its two lists of symbols to bind."""
    commands = b""
    for name in libraries:
        body = name.encode() + b"\0"
        body += bytes(-len(body) % 8)
        commands += struct.pack("<6I", 0xC, 24 + len(body), 24, 0, 0, 0) + body
    at = 32 + len(commands) + 48
    commands += struct.pack(
        "<12I", 0x80000022, 48, 0, 0, at, len(bind), 0, 0, at + len(bind), len(lazy), 0, 0
    )
    head = struct.pack("<8I", 0xFEEDFACF, 0x0100000C, 0, 6, len(libraries) + 1, len(commands), 0, 0)
    return head + commands + bind + lazy


def test_opencvs_ffmpeg_becomes_optional_and_nothing_else_changes():
    def symbol(library: int, name: bytes) -> bytes:
        return bytes([0x10 | library, 0x40]) + name + b"\0" + bytes([0x51, 0x72, 0x80, 0x01, 0x90])

    before = macho(
        ["@rpath/libavutil.61.dylib", "/usr/lib/libc++.1.dylib"],
        symbol(1, b"_av_free") + symbol(2, b"_exp") + b"\0",
        symbol(2, b"_puts") + symbol(1, b"_av_log") + b"\0",
    )
    after = bundled.optional_ffmpeg(before)
    changed = {i: (a, b) for i, (a, b) in enumerate(zip(before, after, strict=True)) if a != b}
    load, first, last = 32, before.index(b"_av_free") - 1, before.index(b"_av_log") - 1
    assert changed == {load: (0x0C, 0x18), load + 3: (0, 0x80), first: (0x40, 0x41), last: (0x40, 0x41)}


def test_an_opencv_built_in_another_way_stops_the_build():
    with pytest.raises(SystemExit, match="FFmpeg"):
        bundled.optional_ffmpeg(macho(["/usr/lib/libc++.1.dylib"], b"\0", b"\0"))
    with pytest.raises(SystemExit, match="Mach-O"):
        bundled.optional_ffmpeg(b"MZ" + bytes(100))


def test_what_the_app_never_uses_is_left_out():
    keep = bundled.kept
    for name in (
        "PySide6/opengl32sw.dll",
        "PySide6/Qt6Network.dll",
        "PySide6/Qt/lib/QtNetwork.framework/Versions/A/QtNetwork",
        "PySide6/plugins/generic/qtuiotouchplugin.dll",
        "PySide6/Qt/plugins/imageformats/libqtiff.dylib",
        "cv2/opencv_videoio_ffmpeg510_64.dll",
        "cv2/.dylibs/libX11.6.dylib",
        "PIL/_webp.cp314-win_amd64.pyd",
    ):
        assert not keep(name, name), name
        assert not keep(name.replace("/", "\\"), name), name
    assert not keep("libavcodec.63.1.102.dylib", "cv2/.dylibs/libavcodec.63.1.102.dylib"), "its link too"
    for name in (
        "PySide6/Qt6Gui.dll",
        "PySide6/plugins/imageformats/qjpeg.dll",
        "PySide6/plugins/imageformats/qsvg.dll",
        "PySide6/Qt/plugins/platforms/libqoffscreen.dylib",
        "PIL/_imaging.cp314-win_amd64.pyd",
        "PIL/.dylibs/liblzma.5.dylib",
        "cv2/cv2.abi3.so",
    ):
        assert keep(name, name), name


def test_a_link_to_a_file_left_out_points_at_the_one_that_stays():
    """OpenCV and Pillow both bring a liblzma; PyInstaller's one link by that name was to OpenCV's."""
    ours = ("PIL/.dylibs/liblzma.5.dylib", "/venv/PIL/.dylibs/liblzma.5.dylib", "BINARY")
    binaries = [("cv2/.dylibs/liblzma.5.dylib", "/venv/cv2/.dylibs/liblzma.5.dylib", "BINARY"), ours]
    datas = [  # PyInstaller lists the links apart from the files
        ("liblzma.5.dylib", "cv2/.dylibs/liblzma.5.dylib", "SYMLINK"),
        ("libavcodec.63.dylib", "cv2/.dylibs/libavcodec.63.dylib", "SYMLINK"),
    ]
    assert bundled.without_unused(binaries, datas) == [
        [ours],
        [("liblzma.5.dylib", "PIL/.dylibs/liblzma.5.dylib", "SYMLINK")],
    ]


def test_both_builds_check_the_finished_app():
    for script, folder in (("build_win.ps1", r"dist\underprint"), ("build_mac.sh", "dist/Underprint.app")):
        text = (ROOT / "packaging" / script).read_text(encoding="utf-8")
        check = text.index("bundled.py")
        assert folder in text[check : check + 80]
        assert (
            text.index("pyinstaller") < check < text.index("installer.ps1" if "ps1" in script else "hdiutil")
        )
