# PyInstaller spec for both OS. Build with packaging/build_win.ps1 or packaging/build_mac.sh.
import re
import subprocess
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules, copy_metadata

ROOT = Path(SPECPATH).parent
sys.path.insert(0, str(ROOT / "packaging"))
from bundled import optional_ffmpeg, without_unused  # noqa: E402

MAC = sys.platform == "darwin"
FF = ROOT / "packaging" / "ffmpeg" / ("macos" if MAC else "windows")
EXT = "" if MAC else ".exe"
VERSION = re.search(r'^__version__ = "([^"]+)"', (ROOT / "underprint" / "__init__.py").read_text(encoding="utf-8"),
                    re.M).group(1)   # the one version

# The commit this build is made from, for the self-test's report (selftest.build_identity).
_git = lambda *a: subprocess.run(["git", "-C", str(ROOT), *a], capture_output=True, text=True, check=True).stdout.strip()
BUILD = ROOT / "packaging" / "build-assets" / "BUILD"
BUILD.parent.mkdir(parents=True, exist_ok=True)
BUILD.write_text(_git("rev-parse", "HEAD") + (" with uncommitted changes" if _git("status", "--porcelain",
                                                                                    "--untracked-files=no") else ""),
                 encoding="utf-8")

datas = [
    (str(ROOT / "underprint_app" / "assets"), "underprint_app/assets"),
    (str(ROOT / "underprint" / "fonts"), "underprint/fonts"),
    (str(BUILD), "."),
    (str(ROOT / "LICENSE"), "."),
    (str(ROOT / "ADDITIONAL-PERMISSION.md"), "."),
    (str(ROOT / "THIRD-PARTY-NOTICES.md"), "."),
    (str(ROOT / "CHANGELOG.md"), "."),   # Help > What's New (underprint_app/changelog.py)
    (str(ROOT / "packaging" / "licenses"), "licenses"),   # the GPL and LGPL in full, and what the libraries leave out
]
# Python itself is in the app: its licence, as the Python this build runs on carries it.
PYTHON_LICENCE = next(p for p in (Path(sys.base_prefix) / "LICENSE.txt",
                                  Path(sys.base_prefix) / "lib" / f"python3.{sys.version_info.minor}" / "LICENSE.txt")
                      if p.is_file())   # no licence, no build
datas += [(str(PYTHON_LICENCE), "licenses/python")]
# Each bundled library's licence files travel with it (its metadata folder holds them).
LIBRARIES = ("numpy", "scipy", "opencv-python", "pillow", "pyside6-essentials", "shiboken6", "cryptography", "cffi",
             "pycparser", "pyinstaller")
datas += [d for dist in LIBRARIES for d in copy_metadata(dist)]
binaries = [(str(FF / f"ffmpeg{EXT}"), "."), (str(FF / f"ffprobe{EXT}"), ".")]
hidden = collect_submodules("underprint_app") + collect_submodules("underprint")
icon_ico = ROOT / "packaging" / "build-assets" / "underprint.ico"
icon_icns = ROOT / "packaging" / "build-assets" / "underprint.icns"

a = Analysis(
    [str(ROOT / "packaging" / "launcher.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hidden,
    excludes=["tkinter", "matplotlib", "IPython", "pytest", "PySide6.QtWebEngineCore", "PySide6.QtQml",
              "PySide6.QtQuick", "PySide6.Qt3DCore", "PySide6.QtNetwork",
              "yaml", "_yaml", "setuptools", "pkg_resources", "_distutils_hack", "typing_extensions"],
    # ^ from yaml on: the tests' and the build's own
    noarchive=False,
)
a.binaries, a.datas = without_unused(a.binaries, a.datas)
if MAC:   # OpenCV links the FFmpeg that was left out: the same library, with those links made optional
    built = next(b for b in a.binaries if b[0] == "cv2/cv2.abi3.so")
    ours = ROOT / "packaging" / "build-assets" / "cv2.abi3.so"
    ours.write_bytes(optional_ffmpeg(Path(built[1]).read_bytes()))
    a.binaries = [(b[0], str(ours), b[2]) if b == built else b for b in a.binaries]
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="underprint",
    console=False,
    icon=str(icon_icns if MAC else icon_ico) if (icon_icns if MAC else icon_ico).exists() else None,
    version=str(ROOT / "packaging" / "build-assets" / "version_info.txt") if not MAC else None,
)
coll = COLLECT(exe, a.binaries, a.datas, name="underprint")
if MAC:
    app = BUNDLE(
        coll,
        name="Underprint.app",       # the name Finder, the Dock and Launchpad show
        icon=str(icon_icns) if icon_icns.exists() else None,
        bundle_identifier="com.moandthemonkeys.underprint",
        version=VERSION,
        info_plist={
            "CFBundleDisplayName": "Underprint",
            "CFBundleName": "Underprint",
            "CFBundleShortVersionString": VERSION,
            "CFBundleVersion": VERSION,
            "NSHighResolutionCapable": True,
            "LSMinimumSystemVersion": "15.0",   # the locked OpenCV wheel is macosx_15_0 (tests/test_release.py)
            "NSHumanReadableCopyright": "Mo Hilaly",
        },
    )
