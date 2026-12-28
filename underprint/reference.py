"""The small copy of a film that versions 0.14 and 0.15 saved with a job, sealed beside its key file.

No version makes one any more: a job keeps its evidence instead (`forensic`), which holds no picture.
An older job's copy is only opened to measure that evidence from it, when the film itself is not at
hand, and is then removed."""

from __future__ import annotations

import contextlib
import hashlib
import os
import re
import shutil
import tempfile
import time
from collections.abc import Iterator
from pathlib import Path

from . import former
from .errors import ReferenceDamaged
from .sealed import Damaged, Kind, unseal

KIND = Kind(former.REFERENCE_MAGIC, former.REFERENCE_INFO, "saved copy of a film")
PREFIX = "underprint-reference-"  # the private folders an open copy lives in
OWNER = "owner.pid"  # in each: the process that opened it

FIELDS = {
    "file": str,
    "sha256": str,
    "size": int,
    "plain_sha256": str,
    "chain": str,
    "width": int,
    "height": int,
}


def field_bad(d, fields: dict[str, type], name: str) -> list[str]:
    """What is wrong with a key file's description of a file beside it (empty: nothing)."""
    if not isinstance(d, dict):
        return [name]
    bad = [k for k, t in fields.items() if not isinstance(d.get(k), t) or isinstance(d.get(k), bool)]
    from .embed import usable_path

    file = d.get("file")
    if isinstance(file, str) and (
        not file
        or file in (".", "..")
        or any(c in file for c in "/\\:\0")
        or Path(file).name != file
        or not usable_path(file)
    ):
        bad.append("file")
    for k, t in fields.items():
        v = d.get(k)
        if k.endswith("sha256") and isinstance(v, str) and not re.fullmatch(r"[0-9a-f]{64}", v):
            bad.append(k)
        if t is int and isinstance(v, int) and not isinstance(v, bool) and v <= 0:
            bad.append(k)
    return [f"{name} {k}" for k in dict.fromkeys(bad)]


def check_field(d) -> list[str]:
    """What is wrong with a key file's `reference` field (empty: nothing)."""
    return field_bad(d, FIELDS, "reference")


def pid_alive(pid: int) -> bool:
    """Whether a process with this id is running. Asks without touching it: on Windows,
    os.kill(pid, 0) would end it."""
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenProcess.restype = wintypes.HANDLE
        k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        k32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        k32.CloseHandle.argtypes = [wintypes.HANDLE]
        h = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return ctypes.get_last_error() != 87  # ERROR_INVALID_PARAMETER: no such process
        try:
            code = wintypes.DWORD()
            return not k32.GetExitCodeProcess(h, ctypes.byref(code)) or code.value == 259  # STILL_ACTIVE
        finally:
            k32.CloseHandle(h)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _remove(folder: Path) -> bool:
    """Remove an open reference's folder; a reader that has just been stopped may hold its file for a
    moment on Windows, so it is tried for up to two seconds. False if it could not be (`sweep` will)."""
    for _ in range(20):
        shutil.rmtree(folder, ignore_errors=True)
        if not folder.exists():
            return True
        time.sleep(0.1)
    return False


@contextlib.contextmanager
def opened(manifest_path: Path) -> Iterator[Path]:
    """The job's reference, unencrypted, for the length of one trace: a Matroska file in a private
    temporary folder that is removed when the block ends, whether it ends well, with an error or with
    a cancel. `ReferenceDamaged` when it does not open as this job's reference (changed, cut short,
    another job's), FileNotFoundError when it is not there, ValueError when the job has none."""
    from .embed import Manifest

    m = Manifest.load(manifest_path)
    if m.reference is None:
        raise ValueError(f"job {m.job} has no saved reference")
    sealed = Path(manifest_path).parent / m.reference["file"]
    if sealed.stat().st_size != m.reference["size"]:
        raise ReferenceDamaged("it is not the size it was saved at", sealed)
    folder = Path(tempfile.mkdtemp(prefix=PREFIX))  # private: only this user may enter it
    try:
        (folder / OWNER).write_text(str(os.getpid()), encoding="ascii")
        path = folder / "reference.mkv"
        enc, plain = hashlib.sha256(), hashlib.sha256()

        class Hashed:
            def __init__(self, f):
                self.f = f

            def read(self, n: int) -> bytes:
                b = self.f.read(n)
                enc.update(b)
                return b

        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_BINARY", 0), 0o600)
        with open(sealed, "rb") as src, os.fdopen(fd, "wb") as out:
            try:
                for data in unseal(KIND, Hashed(src), m.key):
                    plain.update(data)
                    out.write(data)
            except Damaged as e:
                raise ReferenceDamaged(str(e), sealed) from None
        if enc.hexdigest() != m.reference["sha256"] or plain.hexdigest() != m.reference["plain_sha256"]:
            raise ReferenceDamaged("it is not the file this job saved", sealed)
        yield path
    finally:
        _remove(folder)


def sweep(root: Path | None = None) -> list[Path]:
    """Remove what a crashed or killed run left of an opened reference (its folder in the temporary
    folder, if the process that opened it is gone); return the folders removed. Call it as the app starts."""
    root = Path(root or tempfile.gettempdir())
    removed = []
    try:
        found = [p for p in root.iterdir() if p.name.startswith(PREFIX) and p.is_dir()]
    except OSError:
        return removed
    for folder in found:
        try:
            pid = int((folder / OWNER).read_text(encoding="ascii").strip())
        except (OSError, ValueError):
            pid = None
            with contextlib.suppress(OSError):  # one being opened this moment has no owner yet
                if time.time() - folder.stat().st_mtime < 60:
                    continue
        if pid is not None and (pid == os.getpid() or pid_alive(pid)):
            continue
        if _remove(folder):
            removed.append(folder)
    return removed
