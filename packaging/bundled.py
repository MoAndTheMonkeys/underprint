"""What the packages carry besides Underprint: the parts of the libraries it never uses, left out
(packaging/underprint.spec), and the check of each finished app that every library in it has its licence
beside it (packaging/build_win.ps1, packaging/build_mac.sh).

    uv run python packaging/bundled.py dist/underprint        (macOS: dist/Underprint.app)
"""

from __future__ import annotations

import json
import re
import struct
import sys
from importlib import metadata
from pathlib import Path
from typing import NamedTuple

# Never loaded by the app: no process of the installed self-test loads them, and what they serve is not in
# it. Video goes through the bundled ffmpeg, so OpenCV's own FFmpeg is not needed (on macOS OpenCV links it:
# optional_ffmpeg); the update check uses Python's ssl; the window is drawn without OpenGL; Pillow only
# turns pixels into an image, and Qt reads JPEG, SVG and PNG.
UNUSED = re.compile(
    r"""opencv_videoio_ffmpeg | cv2/\.dylibs/
      | PySide6/opengl32sw\.dll
      | (Qt6?|/)Network(\.|$) | QtNetwork | plugins/(tls|networkinformation|generic)/
      | plugins/platforms/(lib)?q(minimal|direct2d)\.
      | plugins/imageformats/(lib)?q(gif|icns|ico|macheif|macjp2|tga|tiff|wbmp|webp)\.
      | PIL/_(avif|webp|imagingcms|imagingtk)\.
      | PIL/\.dylibs/lib(avif|webp\w*|sharpyuv|lcms2)\.
    """,
    re.X,
)


def kept(name: str, source: str) -> bool:
    """Whether a file goes into the package, by its place there and, for a link, by what it points to."""
    return not any(UNUSED.search(p.replace("\\", "/")) for p in (name, source))


def without_unused(*lists: list[tuple[str, str, str]]) -> list[list[tuple[str, str, str]]]:
    """PyInstaller's lists of files (place, source, kind) without the unused ones. A link to one that goes
    is pointed at the file of the same name that stays, if there is one: OpenCV and Pillow both bring a
    liblzma, and only one of them has the link other libraries find it by."""
    places = {
        f[0].rsplit("/", 1)[-1]: f[0]
        for files in lists
        for f in files
        if f[2] != "SYMLINK" and kept(f[0], "")
    }
    out = []
    for files in lists:
        stay = []
        for name, source, kind in files:
            link = kind == "SYMLINK"
            if kept(name, source if link else ""):
                stay.append((name, source, kind))
            elif link and "/" not in name and name in places:
                stay.append((name, places[name], kind))
        out.append(stay)
    return out


LOAD, LOAD_WEAK, DYLD_INFO = 0xC, 0x80000018, 0x22  # <mach-o/loader.h>


def optional_ffmpeg(library: bytes) -> bytes:
    """OpenCV's macOS library with its links to FFmpeg made weak, Apple's way to say that a library may be
    missing: the five load commands, and the flag of each symbol bound from them. No instruction and no
    number of OpenCV changes. A call into FFmpeg would then crash; only OpenCV's video files make one, and
    Underprint opens none with it."""
    b = bytearray(library)
    if struct.unpack_from("<I", b)[0] != 0xFEEDFACF:
        raise SystemExit("OpenCV's library is not a 64-bit Mach-O file")
    at, number, weak, info = 32, 0, set(), None
    for _ in range(struct.unpack_from("<I", b, 16)[0]):
        command, size = struct.unpack_from("<II", b, at)
        if command & 0xFF in (LOAD, 0x18, 0x1F, 0x23):  # each kind of link has the next number
            number += 1
            name = bytes(b[at + struct.unpack_from("<I", b, at + 8)[0] : at + size]).split(b"\0")[0]
            if re.search(rb"/lib(av|sw)[a-z]+\.", name):
                struct.pack_into("<I", b, at, LOAD_WEAK)
                weak.add(number)
        elif command & 0xFF == DYLD_INFO:
            info = struct.unpack_from("<10I", b, at + 8)
        at += size
    if not weak or info is None:
        raise SystemExit("OpenCV's library does not link FFmpeg as it did: look again (packaging/bundled.py)")
    for start, length in (info[2:4], info[6:8]):  # what is bound at once, and what at its first call
        _bind_weakly(b, start, start + length, weak)
    return bytes(b)


def _bind_weakly(b: bytearray, at: int, end: int, libraries: set[int]) -> None:
    """Walk dyld's bind opcodes, setting BIND_SYMBOL_FLAGS_WEAK_IMPORT on each symbol of `libraries`."""

    def skip(i: int) -> int:  # past one ULEB128 number
        while b[i] & 0x80:
            i += 1
        return i + 1

    library = 0
    while at < end:
        op, low = b[at] & 0xF0, b[at] & 0x0F
        if op == 0x10:  # the library, by its number
            library, at = low, at + 1
        elif op == 0x20:  # the same, a larger number
            after = skip(at + 1)
            library = sum((b[k] & 0x7F) << 7 * (k - at - 1) for k in range(at + 1, after))
            at = after
        elif op == 0x30:  # the program itself, or any library
            library, at = 0, at + 1
        elif op == 0x40:  # a symbol's flags, then its name
            if library in libraries:
                b[at] |= 1
            at = b.index(0, at + 1) + 1
        elif op in (0x60, 0x70, 0x80, 0xA0):  # one number follows
            at = skip(at + 1)
        elif op == 0xC0:  # two numbers follow
            at = skip(skip(at + 1))
        elif op in (0x00, 0x50, 0x90, 0xB0):
            at += 1
        else:
            raise SystemExit(f"OpenCV's library has a bind opcode this script does not know: {b[at]:#x}")


class Rule(NamedTuple):
    files: str  # a pattern of whole paths in the app
    licence: str  # the file there that holds the licence
    words: tuple[str, ...]  # and what it must say


NOTICES = "licenses/library-notices.txt"
PYTHON = "licenses/python/LICENSE.txt"
IN_PYTHON = "licenses/python-libraries.txt"
EXT = r"(\.cp\d+-win_amd64|\.cpython-\d+-darwin|\.abi3)?\.(pyd|so)"
MSVC = r"(?i:msvcp140|vcruntime140)[\w-]*\.dll"
RULES = (
    Rule(r"underprint(\.exe)?", "pyinstaller-*.dist-info/licenses/COPYING.txt", ("Bootloader Exception",)),
    Rule(r"(ffmpeg|ffprobe)(\.exe)?", "licenses/GPL-3.0.txt", ("GNU GENERAL PUBLIC LICENSE",)),
    Rule(r"(ffmpeg|ffprobe)(\.exe)?", "licenses/ffmpeg-libraries.txt", ("dav1d",)),
    Rule(rf"((PySide6|shiboken6)/)?{MSVC}", NOTICES, ("Microsoft Distributable Code",)),
    Rule(r"ucrtbase\.dll|api-ms-win-[\w-]+\.dll", NOTICES, ("Microsoft Distributable Code",)),
    Rule(rf"numpy\.libs/{MSVC}", NOTICES, ("Microsoft Distributable Code",)),
    Rule(
        r"libpython3\.\d+\.dylib|python\d*\.dll|Python\.framework/Versions/[\d.]+/Python",
        PYTHON,
        ("PYTHON SOFTWARE FOUNDATION",),
    ),
    Rule(
        rf"(python3\.\d+/lib-dynload/)?[a-z_][a-z0-9_]*(?<!_cffi_backend){EXT}", IN_PYTHON, ("bzip2", "expat")
    ),
    Rule(rf"python\d*\.dll|(python3\.\d+/lib-dynload/)?_(blake2|md5|sha\d){EXT}", NOTICES, ("HACL*",)),
    Rule(r"lib(crypto|ssl)[-.]3(-x64)?\.(dll|dylib)|libffi-8\.dll", IN_PYTHON, ("OpenSSL", "libffi")),
    Rule(
        r"PySide6/(Qt6(Core|Gui|Svg|Widgets)\.dll|plugins/\w+/q\w+\.dll|pyside6\.abi3\.dll"
        r"|Qt/lib/Qt(Core|DBus|Gui|Svg|Widgets)\.framework/Versions/A/\w+|Qt/plugins/\w+/libq\w+\.dylib"
        rf"|libpyside6\.abi3[\d.]+dylib|Qt(Core|DBus|Gui|Svg|Widgets){EXT})",
        "licenses/LGPL-3.0.txt",
        ("GNU LESSER GENERAL PUBLIC LICENSE",),
    ),
    Rule(
        r"PySide6/(Qt6|plugins|Qt/).*", NOTICES, ("PCRE2", "HarfBuzz", "LibPNG", "LibJPEG", "Unicode", "XSVG")
    ),
    Rule(
        rf"shiboken6/(Shiboken{EXT}|(lib)?shiboken6\.abi3[\d.]*(dll|dylib))",
        "licenses/LGPL-3.0.txt",
        ("GNU LESSER GENERAL PUBLIC LICENSE",),
    ),
    Rule(rf"cv2/cv2{EXT}", "opencv_python-*.dist-info/LICENSE.txt", ("Olli-Pekka Heinisuo",)),
    Rule(rf"cv2/cv2{EXT}", "opencv_python-*.dist-info/LICENSE-3RD-PARTY.txt", ("Apache License", "AKAZE")),
    Rule(
        rf"cv2/cv2{EXT}",
        NOTICES,
        ("3rdparty/harfbuzz", "KleidiCV", "carotene", "flann", "SoftFloat", "Rubik"),
    ),
    Rule(r"cv2/cv2\.pyd", "licenses/intel-ipp.txt", ("Intel Simplified Software License",)),
    Rule(
        rf"PIL/_imaging(math|morph|ft)?{EXT}",
        "pillow-*.dist-info/licenses/LICENSE",
        ("MIT-CMU", "Secret Labs"),
    ),
    Rule(
        r"PIL/\.dylibs/lib(Xau|jpeg|lzma|openjp2|tiff|xcb|z)\.[\w.-]*dylib",
        "pillow-*.dist-info/licenses/LICENSE",
        ("OPENJPEG", "LIBTIFF", "LIBJPEG", "LIBLZMA", "XAU", "XCB", "zlib"),
    ),
    Rule(rf"numpy/[\w/]+{EXT}", "numpy-*.dist-info/licenses/LICENSE.txt", ("NumPy Developers",)),
    Rule(
        r"numpy\.libs/libscipy_openblas[\w-]*\.dll", "numpy-*.dist-info/licenses/LICENSE.txt", ("OpenBLAS",)
    ),
    Rule(rf"scipy/[\w/]+{EXT}", "scipy-*.dist-info/LICENSE.txt", ("SciPy Developers",)),
    Rule(
        rf"scipy/[\w/]+{EXT}", NOTICES, ("subprojects/highs/LICENSE.txt", "SuperLU", "Boost", "qhull", "xsf")
    ),
    Rule(r"scipy\.libs/libscipy_openblas[\w-]*\.dll", "scipy-*.dist-info/LICENSE.txt", ("OpenBLAS",)),
    Rule(
        rf"cryptography/hazmat/bindings/_rust{EXT}",
        "cryptography-*.dist-info/licenses/LICENSE.APACHE",
        ("Apache License",),
    ),
    Rule(rf"cryptography/hazmat/bindings/_rust{EXT}", NOTICES, ("Rust crate", "Rust's own library")),
    Rule(rf"_cffi_backend{EXT}", "cffi-*.dist-info/licenses/LICENSE", ("Permission is hereby granted",)),
    Rule(rf"_cffi_backend{EXT}", IN_PYTHON, ("libffi",)),
)
# The Python packages in the app that are not Python's own: each brings its .dist-info folder
# (LIBRARIES in packaging/underprint.spec); _pyi_rth_utils is PyInstaller's.
PACKAGES = {"PIL", "PySide6", "_pyi_rth_utils", "cffi", "cryptography", "cv2", "numpy", "pycparser"}
PACKAGES |= {"scipy", "shiboken6", "underprint", "underprint_app"}
PLACES = ("_internal", "Contents/Frameworks", "Contents/Resources", "Contents/MacOS")
PROGRAMS = (b"MZ", b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe", b"\x7fELF")  # how a program or library starts


def libraries(app: Path) -> list[str]:
    """Every program and library in a finished app, by what the file is, at its place inside the app."""
    found = set()
    for f in app.rglob("*"):
        if f.is_symlink() or not f.is_file():
            continue
        with f.open("rb") as head:
            if not head.read(4).startswith(PROGRAMS):
                continue
        rel = f.relative_to(app).as_posix().replace("__dot__", ".")
        for place in PLACES:
            rel = rel.removeprefix(place + "/")
        found.add(rel)
    return sorted(found)


def problems(app: Path, packages: set[str]) -> list[str]:
    """What in a finished app has no licence beside it: a library no rule knows, a licence file that is
    missing or does not name it, a Python package nobody listed."""
    out, needed = [], []
    for lib in libraries(app):
        rules = [r for r in RULES if re.fullmatch(r.files, lib)]
        needed += [r for r in rules if r not in needed]
        if not rules:
            out.append(f"{lib}: no licence entry (RULES in packaging/bundled.py)")
    for r in needed:
        files = [f for place in ("", *PLACES) for f in (app / place).glob(r.licence)]
        text = (
            " ".join(files[0].read_text("utf-8", "replace").split()) if files else None
        )  # a line may break it
        lost = [w for w in r.words if text is None or w not in text]
        if lost:
            out.append(f"{r.licence}: {'missing' if text is None else f'does not say {lost}'} ({r.files})")
    out += [
        f"{p}: a Python package with no entry (PACKAGES in packaging/bundled.py)"
        for p in sorted(packages - PACKAGES)
    ]
    return out


def stale(notices: str) -> list[str]:
    """The installed libraries whose own parts licenses/library-notices.txt does not hold, by version."""
    out = []
    for dist, title in (
        ("pyside6-essentials", "Qt {}:"),
        ("opencv-python", "OpenCV {}:"),
        ("scipy", "SciPy {}:"),
        ("cryptography", "cryptography {}:"),
    ):
        version = ".".join(metadata.version(dist).split(".")[:3])  # opencv-python adds its own number
        if title.format(version) not in notices:
            out.append(f"{dist} {version}")
    files = metadata.files("cryptography") or []
    bom = next(f for f in files if f.name == "cryptography-rust.cyclonedx.json")
    for c in json.loads(bom.read_text("utf-8"))["components"]:
        crate = f"{c['name']} {c['version']}"
        own = c.get("scope") == "excluded" or crate.startswith("cryptography-")  # not packed, or its own code
        if not own and f"\nRust crate {crate}\n" not in notices:
            out.append(f"the Rust crate {crate}")
    library = next(f for f in files if f.name.startswith("_rust.") and f.suffix in (".pyd", ".so"))
    for commit in set(re.findall(rb"rustc[/\\]([0-9a-f]{40})", library.read_binary())):
        if commit.decode() not in notices:
            out.append(f"Rust's own library at {commit.decode()}")
    return [f"{x}: not in licenses/library-notices.txt (packaging/licence_texts.py)" for x in out]


def packed_modules(app: Path) -> set[str]:
    """The Python packages inside the app's program that are not Python's own."""
    from PyInstaller.archive.readers import CArchiveReader

    program = next(p for p in (app / "underprint.exe", app / "Contents/MacOS/underprint") if p.is_file())
    names = CArchiveReader(str(program)).open_embedded_archive("PYZ.pyz").toc
    ours = {n.partition(".")[0] for n in names} - set(sys.stdlib_module_names)
    return {n for n in ours if not n.startswith("_sysconfigdata_")}  # Python's own, named by its build


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    finished = Path(sys.argv[1])
    notices = Path(__file__).parent / "licenses" / "library-notices.txt"
    wrong = problems(finished, packed_modules(finished)) + stale(notices.read_text("utf-8"))
    if wrong:
        sys.exit("The app carries software without its licence:\n  " + "\n  ".join(wrong))
    print(f"{len(libraries(finished))} programs and libraries, each with its licence in the app")
