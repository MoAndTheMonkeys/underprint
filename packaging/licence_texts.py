"""Write packaging/licenses/library-notices.txt: the licences of the software compiled into the bundled
libraries that those libraries' own packages leave out (Qt's parts, OpenCV's, SciPy's, the Rust crates
inside cryptography, HACL* inside Python), each text taken from its own pinned source. Intel's, inside
OpenCV on Windows, is in intel-ipp.txt beside it.

    uv run python packaging/licence_texts.py FOLDER    (keeps the downloads in FOLDER)

Run it again, with new pins, when uv.lock takes another version of one of these: packaging/bundled.py
stops the build until the notices are for the versions it packs.
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
import tarfile
import tomllib
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path, PurePosixPath

OUT = Path(__file__).parent / "licenses" / "library-notices.txt"
QT, OPENCV, SCIPY, CRYPTOGRAPHY, PYTHON = "6.12.1", "5.1.0", "1.18.1", "51.0.1", "3.14.7"
KLEIDICV = "26.09"  # the version OpenCV pins (hal/kleidicv/kleidicv.cmake)
RUST = "20ddd01716a87c0fcf06ae4752d85a4abc15bcdf"  # 1.100.1: the commit cryptography's library names
_QT = f"https://download.qt.io/official_releases/qt/{QT.rsplit('.', 1)[0]}/{QT}/submodules"
_RUST = f"https://raw.githubusercontent.com/rust-lang/rust/{RUST}"
_PYPI = "https://files.pythonhosted.org/packages"
SOURCES = {  # url -> SHA-256
    "qtbase": (
        f"{_QT}/qtbase-everywhere-src-{QT}.tar.xz",
        "cd837bb9fd631e20439a04eaa0c2f252f19ad92fdf5adf10229d0fbc2fab2d53",
    ),
    "qtsvg": (
        f"{_QT}/qtsvg-everywhere-src-{QT}.tar.xz",
        "6a7157a9a0556a129ae6582c7fbe57a0d6c0b83083cfcbd38d5d4a93b30c46e1",
    ),
    "opencv": (
        f"https://github.com/opencv/opencv/archive/refs/tags/{OPENCV}.tar.gz",
        "638c1dae7e37e45afea21aa217dc667ad7cf57acc66cdf652c074f1e0e5ad6d2",
    ),
    "kleidicv": (
        f"https://gitlab.arm.com/kleidi/kleidicv/-/archive/{KLEIDICV}/kleidicv-{KLEIDICV}.tar.gz",
        "9b18ee6c4ce17ea936c4c4aaea2638e8cd6b072a10eb801011a7aa93e14f877d",
    ),
    "scipy": (
        f"{_PYPI}/7e/74/66de6258867beb2ef08f35f9f2ac017a52cacd5081714d239ff1a442d458/scipy-{SCIPY}.tar.gz",
        "52c4b7422442aba924d03ad4019852b08a92e64ea187b933135687bfe2747307",
    ),
    "cryptography": (
        f"{_PYPI}/e5/a7/3c9b78fd33e9c264b88fb9233dba784eb3516c892386b404f93e4cb5c68b/"
        f"cryptography-{CRYPTOGRAPHY}.tar.gz",
        "1f763c5bcb70bd3edcf94ba085ea576de3e1f8ca77703b7c06838a67762d7483",
    ),
    "rust-lock": (
        f"{_RUST}/library/Cargo.lock",
        "45e36114b9fbeb1a778c470ea4e3a6e31b9ac2029de0d9a7077abac757ec0b29",
    ),
    "rust-mit": (
        f"{_RUST}/LICENSE-MIT",
        "b71bd43a069ca0641a9ecfe585ca7b3c53b5cc1608f8b68321168698e28b5ea1",
    ),
    "hacl": (
        f"https://raw.githubusercontent.com/python/cpython/v{PYTHON}/Modules/_hacl/Hacl_Hash_SHA2.c",
        "f8af382de7e29a73c726f9c70770498ddd99e2c4702489ed6e634f0b68597c95",
    ),
}
QT_MODULES = {"qtcore", "qtgui", "qtwidgets", "qtdbus", "qtsvg"}  # the Qt libraries in the app
# The crates of Rust's own library that reach a program on Windows or macOS; the rest of its lock file
# is for other systems and for its tests.
RUST_STD = {"addr2line", "adler2", "cfg-if", "foldhash", "gimli", "hashbrown", "libc", "memchr"}
RUST_STD |= {"miniz_oxide", "object", "rustc-demangle"}
# What OpenCV's build report lists as compiled in, on Windows or macOS, and what its modules carry.
OPENCV_PARTS = re.compile(
    r"COPYRIGHT$|3rdparty/(clapack|dlpack|flatbuffers|harfbuzz|libjpeg-turbo|libpng|libtiff|libwebp|mlas"
    r"|openjpeg|protobuf|zlib|include/opencl)/|modules/(core|features)/3rdparty/|modules/imgproc/fonts/"
)
OPENCV_HEADERS = (  # no licence file: the licence is in the source's own header
    "hal/carotene/src/common.hpp",
    "modules/flann/include/opencv2/flann/flann_base.hpp",
    "modules/features/3rdparty/annoy/mman.h",
    "3rdparty/ittnotify/include/ittnotify.h",
)
# SciPy's list points at these files' own headers for the licence.
SCIPY_HEADERS = (
    "scipy/io/_fast_matrix_market/src/pystreambuf.h",
    "scipy/optimize/_lbfgsb_py.py",
    "scipy/stats/libnpyrandom/logfactorial.c",
    "scipy/interpolate/_bary_rational.py",
    "scipy/integrate/_lebedev.py",
)
LICENCE_NAME = re.compile(r"(licen[cs]e|copying|copyright|notice|unlicense)", re.I)
CC0 = "CC0 1.0 Universal (public domain): https://creativecommons.org/publicdomain/zero/1.0/legalcode"
CC0_TEXT = (
    r"\s*(Creative Commons Legal Code|CC0 1\.0 Universal|CREATIVE COMMONS CORPORATION IS NOT A LAW FIRM)"
)
MICROSOFT = """\
On Windows the app carries Microsoft's C and C++ runtime: ucrtbase.dll, the api-ms-win-*.dll files,
vcruntime140*.dll and msvcp140*.dll, as Python, Qt, Shiboken and NumPy bring them. They are Microsoft
Distributable Code, copyrighted by Microsoft Corporation, unmodified. The conditions of passing them on
are in Python's own licence, licenses/python/LICENSE.txt ("Additional Conditions for this Windows binary
build"); Microsoft's terms: https://visualstudio.microsoft.com/license-terms/
"""


def fetch(url: str, sha: str, folder: Path) -> Path:
    to = folder / f"{sha[:12]}-{url.rsplit('/', 1)[1]}"
    if not to.is_file():
        req = urllib.request.Request(url, headers={"User-Agent": "licence-texts"})
        with urllib.request.urlopen(req, timeout=120) as r:
            to.write_bytes(r.read())
    got = hashlib.sha256(to.read_bytes()).hexdigest()
    if got != sha:
        raise SystemExit(f"{url}: SHA-256 {got}, not the pinned {sha}")
    return to


def texts(archive: Path, wanted) -> dict[str, str]:
    """The files of a source archive whose path, without its first folder, `wanted` takes."""
    found = {}
    with tarfile.open(archive) as t:
        for m in t:
            name = m.name.partition("/")[2]
            if m.isfile() and wanted(name):
                found[name] = t.extractfile(m).read().decode("utf-8-sig", "replace").replace("\r\n", "\n")
    return found


def section(title: str, *bodies: str) -> str:
    # CC0 gives the work to the public domain and asks for no notice: its address says enough.
    bodies = tuple(CC0 if re.match(CC0_TEXT, b) else b for b in bodies)
    return "\n\n".join([f"{'=' * 78}\n{title}\n{'=' * 78}", *(b.strip("\n") for b in bodies)]) + "\n\n"


def leading_comment(source: str) -> str:
    """The comments a source file starts with: its licence header."""
    m = re.match(r'((?:\s*(?:/\*.*?\*/|""".*?"""|(?://|#(?=[# \n]))[^\n]*\n))+)', source, re.S)
    if not m:
        raise SystemExit("no header comment: " + source[:80])
    return m.group(1)


def qt(archives: dict[str, Path]) -> str:
    out = []
    for module in ("qtbase", "qtsvg"):
        files = texts(
            archives[module], lambda n: n.startswith(("src/", "LICENSES/")) and not n.endswith((".cpp", ".h"))
        )
        for name in sorted(n for n in files if n.endswith("/qt_attribution.json")):
            data = json.loads(files[name], strict=False)
            for e in data if isinstance(data, list) else [data]:
                if e.get("QDocModule") not in QT_MODULES or "libs" not in e.get("QtParts", ["libs"]):
                    continue
                here = PurePosixPath(name).parent
                paths = e.get("LicenseFiles") or ([e["LicenseFile"]] if e.get("LicenseFile") else [])
                full = [_normal(here / p) for p in paths]
                if not full:  # no text of its own in Qt's tree: the licence's standard text
                    full = [f"LICENSES/{i}.txt" for i in re.findall(r"[\w.-]+", e["LicenseId"]) if i != "OR"]
                missing = [f for f in full if f not in files]
                if missing:
                    raise SystemExit(f"{name}: {e['Id']}: {missing}")
                who = e.get("Copyright") or (
                    e.get("CopyrightFile") and files[_normal(here / e["CopyrightFile"])]
                )
                who = "\n".join(who) if isinstance(who, list) else who
                head = f"{e.get('QtUsage', '')}\nLicence: {e['LicenseId']}\n{who or ''}"
                out.append(
                    section(
                        f"Qt {QT}: {e['Name']} {e.get('Version', '')}".rstrip(),
                        head,
                        *(files[f] for f in full),
                    )
                )
    return "".join(out)


def _normal(p: PurePosixPath) -> str:
    parts: list[str] = []
    for x in p.parts:
        if x == "..":
            parts.pop()
        else:
            parts.append(x)
    return "/".join(parts)


def scipy(archive: Path) -> str:
    files = texts(
        archive,
        lambda n: (
            n in SCIPY_HEADERS
            or (
                LICENCE_NAME.search(n.rsplit("/", 1)[-1])
                and n.startswith(("scipy/", "subprojects/", "LICENSES_bundled"))
                and not re.search(r"\.(py|yml|rst|cmake|inc)$|/doc/|/\.github/", n)
            )
        ),
    )
    lost = set(SCIPY_HEADERS) - set(files)
    if lost or "LICENSES_bundled.txt" not in files or "subprojects/highs/LICENSE.txt" not in files:
        raise SystemExit(f"SciPy's source has no {lost or 'licence of HiGHS'}")
    out = section(
        f"SciPy {SCIPY}: the software inside it, SciPy's own list", files.pop("LICENSES_bundled.txt")
    )
    for name, text in sorted(files.items()):
        out += section(f"SciPy {SCIPY}: {name}", leading_comment(text) if name in SCIPY_HEADERS else text)
    return out


def opencv(archive: Path, kleidicv: Path, bsd: str) -> str:
    files = texts(
        archive,
        lambda n: (
            n in OPENCV_HEADERS
            or (OPENCV_PARTS.match(n) and re.search(r"(licen[cs]e|copying|copyright|ofl)[^/]*$", n, re.I))
        ),
    )
    lost = [n for n in (*OPENCV_HEADERS, "3rdparty/harfbuzz/COPYING") if n not in files]
    if lost:
        raise SystemExit(f"OpenCV's source has no {lost}")
    out = ""
    for name, text in sorted(files.items()):
        out += section(f"OpenCV {OPENCV}: {name}", leading_comment(text) if name in OPENCV_HEADERS else text)
    out += section(f"OpenCV {OPENCV}: the BSD 3-Clause text the ITT header above names", bsd)
    (apache,) = texts(kleidicv, lambda n: n == "LICENSES/Apache-2.0.txt").values()
    return out + section(f"OpenCV {OPENCV}: KleidiCV {KLEIDICV} (Arm Limited; macOS)", apache)


def crates(lock: str, only: set[str] | None, folder: Path) -> str:
    """Each crate of a Cargo.lock with the licence files it was published with (crates.io's file, by the
    SHA-256 in the lock)."""
    todo = [
        p for p in tomllib.loads(lock)["package"] if "checksum" in p and (only is None or p["name"] in only)
    ]
    if only and {p["name"] for p in todo} != only:
        raise SystemExit(f"not in the lock file: {only - {p['name'] for p in todo}}")

    def one(p: dict) -> str:
        url = f"https://static.crates.io/crates/{p['name']}/{p['name']}-{p['version']}.crate"
        files = texts(fetch(url, p["checksum"], folder), lambda n: "/" not in n)
        kind = tomllib.loads(files["Cargo.toml"])["package"].get("license", "")
        found = [files[n] for n in sorted(files) if LICENCE_NAME.search(n) and not n.endswith(".rs")]
        if not found:
            raise SystemExit(f"{p['name']} {p['version']} was published without a licence file ({kind})")
        return section(f"Rust crate {p['name']} {p['version']}", f"Licence: {kind}", *found)

    with ThreadPoolExecutor(8) as pool:
        return "".join(pool.map(one, todo))


def build(folder: Path) -> str:
    folder.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(4) as pool:
        a = dict(zip(SOURCES, pool.map(lambda s: fetch(*s, folder), SOURCES.values()), strict=True))
    lock = texts(a["cryptography"], lambda n: n == "Cargo.lock")["Cargo.lock"]
    bsd = texts(a["qtbase"], lambda n: n == "LICENSES/BSD-3-Clause.txt")
    head = (
        "The licences of the software compiled into the libraries that Underprint carries, where the library's\n"
        "own package leaves them out. Written by packaging/licence_texts.py from each part's own source.\n"
        "The other licences are beside this file and in each library's .dist-info folder.\n\n"
    )
    return (
        head
        + section("Microsoft's C and C++ runtime (Windows)", MICROSOFT)
        + section("HACL*: the hash functions inside Python", leading_comment(a["hacl"].read_text("utf-8")))
        + qt(a)
        + opencv(a["opencv"], a["kleidicv"], next(iter(bsd.values())))
        + scipy(a["scipy"])
        + section(
            f"cryptography {CRYPTOGRAPHY}: the Rust crates it is built from",
            "One section for each. OpenSSL, inside the same library, is under the Apache License 2.0\n"
            f"(cryptography-{CRYPTOGRAPHY}.dist-info/licenses/LICENSE.APACHE).",
        )
        + crates(lock, None, folder)
        + section(
            f"Rust's own library, at commit {RUST}",
            "Licence: MIT OR Apache-2.0",
            a["rust-mit"].read_text("utf-8"),
        )
        + crates(a["rust-lock"].read_text("utf-8"), RUST_STD, folder)
    )


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    text = "\n".join(line.rstrip() for line in build(Path(sys.argv[1])).splitlines()) + "\n"
    OUT.write_text(text, encoding="utf-8", newline="\n")
    print(f"{OUT}: {len(text):,} characters, {text.count('=' * 78) // 2} parts")
