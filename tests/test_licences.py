"""The licences that travel with the app: the full GPL v3 (ffmpeg) and LGPL v3 (Qt) texts are files
in this repository, shipped inside both installers and checked by the frozen self-test; the
exact source of each bundled ffmpeg build is attached to every release and named in the notices."""

import hashlib
import importlib.util
import re
import sys
from pathlib import Path

import pytest

from underprint_app import selftest

ROOT = Path(__file__).parents[1]
spec = importlib.util.spec_from_file_location("fetch_ffmpeg", ROOT / "packaging" / "fetch_ffmpeg.py")
fetch_ffmpeg = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = fetch_ffmpeg  # its dataclass looks itself up there
spec.loader.exec_module(fetch_ffmpeg)

GNU = {  # SHA-256 of https://www.gnu.org/licenses/gpl-3.0.txt and lgpl-3.0.txt
    "GPL-3.0.txt": "3972dc9744f6499f0f9b2dbf76696f2ae7ad8af9b23dde66d6af86c9dfb36986",
    "LGPL-3.0.txt": "e3a994d82e644b03a792a930f574002658412f62407f5fee083f2555c5f23118",
}


def test_the_full_gpl_and_lgpl_texts_are_in_the_repository_as_gnu_publishes_them():
    for name, sha in GNU.items():
        data = (ROOT / "packaging" / "licenses" / name).read_bytes()
        assert hashlib.sha256(data).hexdigest() == sha, f"{name} is not the FSF's text, byte for byte"
    attrs = (ROOT / ".gitattributes").read_text(encoding="utf-8")
    assert re.search(r"^packaging/licenses/\*\.txt .*eol=lf", attrs, re.M), (
        "a Windows checkout must not change them"
    )


def test_both_packages_carry_the_licence_folder_and_no_short_ffmpeg_note():
    spec_text = (ROOT / "packaging" / "underprint.spec").read_text(encoding="utf-8")
    assert '(str(ROOT / "packaging" / "licenses"), "licenses")' in spec_text
    assert "FFMPEG-LICENSE" not in spec_text, "the two-line macOS note is not a licence"
    assert "FFMPEG-LICENSE" not in (ROOT / "packaging" / "fetch_ffmpeg.py").read_text(encoding="utf-8")


def bundle(tmp_path: Path, truncate: str | None = None) -> Path:
    base = tmp_path / "bundle"
    (base / "licenses").mkdir(parents=True)
    for f in ("LICENSE", "ADDITIONAL-PERMISSION.md", "THIRD-PARTY-NOTICES.md"):
        (base / f).write_bytes((ROOT / f).read_bytes())
    for name in GNU:
        data = (ROOT / "packaging" / "licenses" / name).read_bytes()
        (base / "licenses" / name).write_bytes(data[:200] if name == truncate else data)
    if truncate != "ffmpeg-libraries.txt":
        (base / "licenses" / "ffmpeg-libraries.txt").write_bytes(fetch_ffmpeg.LIBRARY_NOTICES.read_bytes())
    if truncate != "python-libraries.txt":
        (base / "licenses" / "python-libraries.txt").write_text("OpenSSL", encoding="utf-8")
    for name in ("library-notices.txt", "intel-ipp.txt"):
        if truncate != name:
            (base / "licenses" / name).write_bytes((ROOT / "packaging" / "licenses" / name).read_bytes())
    if truncate != "python":
        (base / "licenses" / "python").mkdir()
        (base / "licenses" / "python" / "LICENSE.txt").write_text("PSF", encoding="utf-8")
    for lib in selftest.LIBRARIES:
        (base / f"{lib}-1.0.dist-info").mkdir()
    return base


def test_the_frozen_self_test_passes_with_the_full_texts(tmp_path):
    name, ok, detail = selftest.licence_files(bundle(tmp_path))
    assert ok, detail


@pytest.mark.parametrize("short", list(GNU))
def test_the_frozen_self_test_fails_on_a_shortened_licence(tmp_path, short):
    name, ok, detail = selftest.licence_files(bundle(tmp_path, truncate=short))
    assert not ok and short in detail


@pytest.mark.parametrize(
    "notices", ["ffmpeg-libraries.txt", "python-libraries.txt", "library-notices.txt", "intel-ipp.txt"]
)
def test_the_frozen_self_test_fails_without_the_notices_of_libraries(tmp_path, notices):
    name, ok, detail = selftest.licence_files(bundle(tmp_path, truncate=notices))
    assert not ok and notices in detail


def test_the_notices_of_what_python_contains_are_whole():
    """On macOS, Python's own licence file holds only Python's: the rest is packed from here."""
    text = (ROOT / "packaging" / "licenses" / "python-libraries.txt").read_text(encoding="utf-8")
    for owner in (
        "OpenSSL",
        "Thai Open Source Software Center Ltd",
        "Red Hat, Inc and others",
        "Jean-loup Gailly and Mark Adler",
        "Stefan Krah",
        "Julian R Seward",
    ):
        assert owner in text, owner


def test_the_frozen_self_test_fails_without_pythons_own_licence(tmp_path):
    name, ok, detail = selftest.licence_files(bundle(tmp_path, truncate="python"))
    assert not ok and "licenses/python/LICENSE.txt" in detail


def test_the_notices_of_ffmpegs_libraries_carry_each_ones_own_licence():
    """Some of the libraries compiled into ffmpeg ask for their notices in every binary copy (mingw-w64's
    runtime, dav1d, nv-codec-headers): each linked library other than the GPL ones has its section,
    and both packages carry the file (packaging/licenses is shipped whole)."""
    text = fetch_ffmpeg.LIBRARY_NOTICES.read_text(encoding="utf-8")
    linked = set(fetch_ffmpeg.LINKED["windows"]) | set(fetch_ffmpeg.LINKED["macos"])
    assert set(fetch_ffmpeg.LICENCE_FILES) == linked - {"ffmpeg", "x264"}
    for key, files in fetch_ffmpeg.LICENCE_FILES.items():
        s = fetch_ffmpeg.SOURCES[key]
        for f in files:
            assert f"{s.url}, {s.commit or s.sha256}: {f}" in text, (key, f)
    for words in (
        "Zope Public License",
        "Redistribution and use in source and binary forms",
        "Permission is hereby granted",
        "Apache License",
        "LLVM Exceptions",
        "Jean-loup Gailly",
    ):
        assert words in text, words
    assert "licenses/GPL-3.0.txt" in text
    attrs = (ROOT / ".gitattributes").read_text(encoding="utf-8")
    assert re.search(r"^packaging/licenses/\*\.txt .*eol=lf", attrs, re.M)


def test_the_notices_name_every_source_of_both_builds_and_its_archive_on_the_release():
    """THIRD-PARTY-NOTICES.md lists, for this version, every archive the release attaches (the
    release gate checks each is there and in SHA256SUMS.txt), with its commit or SHA-256 and its
    licence, and the toolchain each build was made with."""
    notes = (ROOT / "THIRD-PARTY-NOTICES.md").read_text(encoding="utf-8")
    import underprint

    listed = fetch_ffmpeg.release_assets(notes, underprint.__version__)
    assert sorted(listed) == sorted(fetch_ffmpeg.assets())
    for s in fetch_ffmpeg.SOURCES.values():
        assert (s.commit or s.sha256) in notes, s.key
        assert s.licence in notes, (s.key, s.licence)
    for url, sha in fetch_ffmpeg.TOOLS.values():
        assert url in notes and sha in notes, url
    assert "Xcode 16.4" in notes and f"macOS {fetch_ffmpeg.MACOS_MIN}" in notes
    for configure in fetch_ffmpeg.CONFIGURE.values():
        assert " ".join(configure) in notes, (
            "the configure line of each build, as ffmpeg -buildconf prints it"
        )
    assert "licenses/GPL-3.0.txt" in notes and "licenses/LGPL-3.0.txt" in notes
    assert "FFMPEG-LICENSE" not in notes and "BtbN" not in notes and "Riedl" not in notes


def test_the_release_attaches_the_sources_it_fetched_and_checks_them():
    flow = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    assert "python3 packaging/fetch_ffmpeg.py --sources ffmpeg-source" in flow
    checksums = flow[flow.index("  checksums:") : flow.index("  publish:")]
    assert "python3 packaging/fetch_ffmpeg.py --assets" in checksums
    assert "python3 packaging/fetch_ffmpeg.py --check-release out" in checksums
    publish = flow[flow.index("  publish:") :]
    assert "SHA256SUMS.txt" in publish and "sha256sum --check --strict" in publish


def test_sources_are_fetched_by_commit_and_checked(tmp_path, monkeypatch):
    """A file source is kept only with its SHA-256; a git source only when the fetched commit is the
    pinned one."""
    monkeypatch.setattr(fetch_ffmpeg, "_get", lambda url: b"not the tarball")
    s = fetch_ffmpeg.Source(
        key="x",
        asset="x.tar.bz2",
        what="x",
        licence="x",
        url="https://example.invalid/x.tar.bz2",
        sha256="0" * 64,
    )
    with pytest.raises(SystemExit, match="SHA-256"):
        fetch_ffmpeg.fetch_source(s, tmp_path)
    assert not (tmp_path / "x.tar.bz2").exists()


def locked(name: str) -> str:
    lock = (ROOT / "uv.lock").read_text(encoding="utf-8")
    m = re.search(r'\[\[package\]\]\nname = "' + re.escape(name) + r'"\nversion = "([^"]+)"', lock)
    assert m, name
    return m.group(1)


def test_the_notices_name_the_locked_versions():
    notes = (ROOT / "THIRD-PARTY-NOTICES.md").read_text(encoding="utf-8")
    for name in (
        "pyside6-essentials",
        "shiboken6",
        "numpy",
        "scipy",
        "opencv-python",
        "pillow",
        "pyinstaller",
        "cryptography",
        "cffi",
        "pycparser",
    ):
        assert locked(name) in notes, f"{name} {locked(name)}"


def test_every_bundled_library_carries_its_licence_into_the_app_and_is_checked_there():
    """The saved reference is encrypted with the cryptography package, which brings cffi and pycparser
    (and OpenSSL inside its own wheel): each travels with its licence files, and the self-test checks
    each is there."""
    spec_text = (ROOT / "packaging" / "underprint.spec").read_text(encoding="utf-8")
    m = re.search(r"^LIBRARIES = \(([^)]*)\)", spec_text, re.M)
    packaged = {n.strip().strip('"') for n in m.group(1).split(",") if n.strip()}
    assert {n.replace("-", "_") for n in packaged} == set(selftest.LIBRARIES)
    assert {"cryptography", "cffi", "pycparser"} <= packaged
    notes = (ROOT / "THIRD-PARTY-NOTICES.md").read_text(encoding="utf-8")
    assert "Apache License 2.0 or BSD 3-Clause" in notes and "OpenSSL" in notes


def test_the_lgpl_libraries_can_be_replaced_and_the_notices_say_how():
    """LGPL v3: the user may replace Qt, PySide6 and Shiboken6 with their own builds. The notices
    give the exact versions and their source, and a written procedure for each package."""
    notes = (ROOT / "THIRD-PARTY-NOTICES.md").read_text(encoding="utf-8")
    qt = locked("pyside6-essentials")
    assert locked("shiboken6") == qt
    for text in (
        f"https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-{qt}-src/",
        f"https://download.qt.io/official_releases/qt/{qt.rsplit('.', 1)[0]}/{qt}/single/",
        "Qt6Core.dll",
        r"_internal\PySide6",
        r"_internal\shiboken6",
        "Contents/Frameworks/PySide6/Qt/lib",
        "codesign --force --deep --sign -",
        "opencv_videoio_ffmpeg",
        "LGPL",
    ):
        assert text in notes, text
    assert re.search(r"replace", notes, re.I) and re.search(r"reverse engineering", notes, re.I)


AGPL = "0d96a4ff68ad6d4b6f1f30f713b18d5184912ba8dd389f86aa7710db079abcb0"  # of https://www.gnu.org/licenses/agpl-3.0.txt


def test_underprints_own_licence_is_the_agpl_as_gnu_publishes_it():
    assert hashlib.sha256((ROOT / "LICENSE").read_bytes()).hexdigest() == AGPL
    attrs = (ROOT / ".gitattributes").read_text(encoding="utf-8")
    assert re.search(r"^LICENSE .*eol=lf", attrs, re.M), "a Windows checkout must not change it"


def test_every_place_that_names_the_licence_says_the_agpl():
    def text(name: str) -> str:
        return (ROOT / name).read_text(encoding="utf-8")

    assert "Copyright (c) 2026 Mo Hilaly" in text("README.md")
    assert re.search(r'^license = "AGPL-3.0-only"', text("pyproject.toml"), re.M)
    for name in ("README.md", "docs/DETAILS.md", "CONTRIBUTING.md", "THIRD-PARTY-NOTICES.md"):
        assert "GNU Affero General Public License, version 3" in text(name), name


def test_the_permission_for_intel_ipp_is_in_gnus_words_and_named_wherever_the_licence_is(tmp_path):
    """https://www.gnu.org/licenses/gpl-faq.html#GPLIncompatibleLibs, with the names filled in."""
    text = (ROOT / "ADDITIONAL-PERMISSION.md").read_text(encoding="utf-8")
    assert "Additional permission under GNU AGPL version 3 section 7" in text
    assert (
        "If you modify this Program, or any covered work, by linking or combining it with Intel(R) Integrated "
        "Performance Primitives (or a modified version of that library), containing parts covered by the terms "
        "of the Intel Simplified Software License, the licensors of this Program grant you additional "
        "permission to convey the resulting work."
    ) in text
    for name in ("README.md", "docs/DETAILS.md", "CONTRIBUTING.md", "THIRD-PARTY-NOTICES.md"):
        assert "ADDITIONAL-PERMISSION.md" in (ROOT / name).read_text(encoding="utf-8"), name
    spec_text = (ROOT / "packaging" / "underprint.spec").read_text(encoding="utf-8")
    assert '(str(ROOT / "ADDITIONAL-PERMISSION.md"), ".")' in spec_text
    base = bundle(tmp_path)
    (base / "ADDITIONAL-PERMISSION.md").unlink()
    name, ok, detail = selftest.licence_files(base)
    assert not ok and "ADDITIONAL-PERMISSION.md" in detail


def test_the_frozen_self_test_fails_on_another_licence_of_its_own(tmp_path):
    base = bundle(tmp_path)
    (base / "LICENSE").write_text("All rights reserved.", encoding="utf-8")
    name, ok, detail = selftest.licence_files(base)
    assert not ok and "LICENSE" in detail


def upstream(tmp_path) -> tuple[Path, str]:
    import subprocess

    repo = tmp_path / "upstream"
    repo.mkdir()
    git = lambda *a: subprocess.run(
        ["git", "-C", str(repo), *a], check=True, capture_output=True, text=True
    ).stdout.strip()
    git("init", "-q")
    (repo / "configure").write_bytes(b"the source\n")
    (repo / "big").mkdir()
    (repo / "big" / "other.c").write_bytes(b"not built\n")
    git("add", ".")
    git(
        "-c",
        "user.name=t",
        "-c",
        "user.email=t@example.com",
        "-c",
        "commit.gpgsign=false",
        "commit",
        "-q",
        "-m",
        "one",
    )
    return repo, git("rev-parse", "HEAD")


def test_a_git_source_is_packed_at_its_commit_into_a_folder_given_relative(tmp_path, monkeypatch):
    """The release job passes a relative folder (ffmpeg-source); git archive ran in its own scratch
    repository, so a relative output path pointed there and the job failed."""
    import tarfile

    repo, commit = upstream(tmp_path)
    work = tmp_path / "job"
    work.mkdir()
    monkeypatch.chdir(work)
    s = fetch_ffmpeg.Source(
        key="t", asset="thing-source.tar.gz", what="x", licence="x", url=str(repo), commit=commit
    )
    out = fetch_ffmpeg.fetch_source(s, Path("ffmpeg-source"))
    assert out.resolve() == (work / "ffmpeg-source" / "thing-source.tar.gz").resolve()
    with tarfile.open(out) as t:
        assert t.extractfile("thing-source/configure").read() == b"the source\n"


def test_a_git_source_can_be_limited_to_the_parts_that_are_built(tmp_path):
    """LLVM is one large repository: the release carries the parts of it in the Windows toolchain's
    runtime, at the pinned commit."""
    import tarfile

    repo, commit = upstream(tmp_path)
    s = fetch_ffmpeg.Source(
        key="t",
        asset="part.tar.gz",
        what="x",
        licence="x",
        url=str(repo),
        commit=commit,
        paths=("configure",),
    )
    with tarfile.open(fetch_ffmpeg.fetch_source(s, tmp_path / "out")) as t:
        assert sorted(m.name for m in t.getmembers() if m.isfile()) == ["part/configure"]


def test_the_tools_of_the_tests_and_the_build_stay_out_of_the_app():
    """They came along because a library names them; the notices list only what the app needs."""
    text = (ROOT / "packaging" / "underprint.spec").read_text(encoding="utf-8")
    excluded = text.split("excludes=[", 1)[1].split("]", 1)[0]
    for name in ("yaml", "setuptools", "pkg_resources", "pytest"):
        assert f'"{name}"' in excluded, name
