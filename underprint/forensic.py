"""The evidence a job keeps: the numbers a trace needs, measured from the film once, so that neither the
film nor any copy of it, small or large, has to be kept.

A trace asks how a leaked frame differs from the film's own frame, along the job's secret patterns. The
patterns are drawn from the key, so all it needs of the film are these numbers, measured while the
film is still at hand (as its copies are made):

    track    two numbers a frame (how much the picture moved, how its brightness moved): places a leak in time
    points   for two frames a second, up to POINTS landmarks: where each is and a coarse description of
             its surroundings (a SIFT descriptor at 4 bits a value): places a leaked frame in the picture
    host     for four frames a second, in each of 64 or so cells of the picture: how the film's own frame goes
             with the segment's pattern and with N_DECOYS patterns never used: what is taken off the leak
    room     per cell of those frames: how much mark the picture there was given

No picture and no sound is in it. It is still about the film: with the job's key, a blurred grey
outline of a measured frame can be worked back from its numbers, so the file is as secret as the key,
and is sealed under it (`sealed`). It is opened in memory only."""

from __future__ import annotations

import contextlib
import enum
import errno
import hashlib
import io
import os
import re
import tempfile
import time
import zipfile
from collections import deque
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from fractions import Fraction
from functools import cached_property
from pathlib import Path

import cv2
import numpy as np

from . import pattern as pt
from .errors import DiskFull, EngineError, EvidenceDamaged, EvidenceNotMade, OriginalDiffers
from .progress import CancelToken, Meter, check
from .sealed import Damaged, Kind, opens, seal, unseal
from .video import check_chain, check_filters, probe, read_luma, source_chain, working_size

KIND = Kind(b"UNDERPRINT-E\x00\x00\x00\x01", b"underprint evidence v1", "evidence file")
WORK_W = 640  # pictures are read this wide, the film's and a leak's
TRACK = (64, 36)
N_DECOYS = 8
FITTED = (
    4  # of the decoys: what a leaked frame's brightness is fitted on. The others test the mark's presence
)
PER_SECOND = 4  # frames a second the patterns are measured in; every other one also gets its landmarks
POINTS = 60
POINTS_AT = (1.0, 0.5)  # found on the picture whole, then on the next one halved, and so on: fine ones place
#                         a leak exactly, broad ones outlive noise and a hard re-encode
CELLS = 8  # cells across and down, at least; a job's tiles are each a whole number of cells
HOST_UNIT = 32  # `host` is kept in 32s: the hardest black and white in a big cell passes what float16 holds
FILM_CHANGED = "the film was changed or replaced while it was read"

FIELDS = {"file": str, "sha256": str, "size": int}


# ---------- the picture, cell by cell ----------


class Cells:
    """A job's grid cut into cells, and how a picture goes with patterns in each of them."""

    def __init__(self, m):
        self.gw, self.gh = pt.grid_size(m.width, m.height)
        self.key = m.key
        tx, ty = int(m.settings.get("tiles_x", 1)), int(m.settings.get("tiles_y", 1))
        fx, fy = -(-CELLS // tx), -(-CELLS // ty)
        self.nx, self.ny, self.tiles = tx * fx, ty * fy, tx * ty
        self.keep = pt.keep_mask(self.gw, self.gh, m.exclude)
        windows = pt.tile_windows(self.gw, self.gh, self.nx, self.ny)
        cols, rows, _ = pt.split_tiles(windows)
        self.across = np.zeros((self.gw, self.nx), np.float32)
        self.down = np.zeros((self.ny, self.gh), np.float32)
        for i, (a, b, prof) in enumerate(cols):
            self.across[a:b, i] = prof
        for i, (a, b, prof) in enumerate(rows):
            self.down[i, a:b] = prof
        # A pattern is measured without its flat part in the cell (its level and slope there), which is
        # where the picture's own light and shade is strongest.
        y, x = np.mgrid[0 : self.gh, 0 : self.gw].astype(np.float32)
        self.flat = np.stack([np.ones_like(x), x / self.gw * 2 - 1, y / self.gh * 2 - 1])
        self.weight = self.sums(self.keep)  # (cells,)
        gram = self.sums(self.keep * self.flat[:, None] * self.flat[None]).transpose(2, 0, 1)
        self.unflat = np.linalg.inv(gram + np.eye(3, dtype=np.float32) * 1e-3)  # (cells, 3, 3)
        self.used = self.weight > 0.25 * np.median(self.weight)
        cx, cy = (np.arange(self.nx) + 0.5) / self.nx * 2 - 1, (np.arange(self.ny) + 0.5) / self.ny * 2 - 1
        cx, cy = np.tile(cx, self.ny), np.repeat(cy, self.nx)
        self.terms = np.stack(
            [np.ones_like(cx), cx, cy, cx * cx, cx * cy, cy * cy], 1
        )  # what a gain is made of
        across, down = np.arange(self.nx) // fx, np.arange(self.ny) // fy
        self.tile = (down[:, None] * tx + across[None]).ravel()  # the job's tile each cell is in

    def __len__(self) -> int:
        return self.nx * self.ny

    def sums(self, a: np.ndarray) -> np.ndarray:
        """Each cell's sum of the grid(s) `a` (..., gh, gw) -> (..., cells)."""
        s = self.down @ (a @ self.across)
        return s.reshape(*a.shape[:-2], -1)

    def spread(self, a: np.ndarray) -> np.ndarray:
        """One number a cell, laid over the grid with the cells' soft edges: (gh, gw)."""
        return self.down.T @ (np.asarray(a, np.float32).reshape(self.ny, self.nx) @ self.across.T)

    def patterns(self, seg: int) -> Patterns:
        """A segment's real pattern, then its decoys, ready to be measured with."""
        p = np.stack(
            [pt.segment_pattern(self.key, seg, self.gw, self.gh)]
            + [pt.decoy_pattern(self.key, i, seg, self.gw, self.gh) for i in range(N_DECOYS)]
        )
        kept = p * self.keep
        return Patterns(self, kept, self.sums(kept[:, None] * self.flat[None]))

    def folded(self, a: np.ndarray) -> np.ndarray:
        """Per-cell sums (..., cells) added up to the job's tiles (..., tiles)."""
        out = np.zeros((*a.shape[:-1], self.tiles))
        for t in range(self.tiles):
            out[..., t] = a[..., self.tile == t].sum(-1)
        return out


@dataclass
class Patterns:
    cells: Cells
    kept: np.ndarray  # (patterns, gh, gw)
    on_flat: np.ndarray  # (patterns, 3, cells)

    def measure(self, grid: np.ndarray) -> np.ndarray:
        """How a picture on the grid goes with each pattern in each cell: (patterns, cells)."""
        c = self.cells
        level = np.einsum("kab,bk->ak", c.unflat, c.sums(c.keep * grid * c.flat))  # (3, cells)
        return c.sums(self.kept * grid) - np.einsum("pak,ak->pk", self.on_flat, level)


# ---------- landmarks ----------


def landmarks(img: np.ndarray, sift, at: float = 1.0) -> tuple[np.ndarray, np.ndarray]:
    """Up to POINTS landmarks of a picture, found on it at `at` times its size, spread over it (so a crop
    keeps some): (x and y (n, 2), descriptors (n, 128) uint8)."""
    small = img if at == 1 else cv2.resize(img, None, fx=at, fy=at, interpolation=cv2.INTER_AREA)
    kps, des = sift.detectAndCompute(small, None)
    if des is None or not len(kps):
        return np.zeros((0, 2), np.float32), np.zeros((0, 128), np.uint8)
    xy = (np.float32([k.pt for k in kps]) + 0.5) / at - 0.5
    order = np.argsort([-k.response for k in kps], kind="stable")
    h, w = img.shape
    part = (xy[:, 1] * 4 // h).astype(int) * 6 + (xy[:, 0] * 6 // w).astype(int)
    rank = np.zeros(len(kps), int)  # each one's place among those of its part of the picture
    seen: dict[int, int] = {}
    for i in order:
        rank[i] = seen[part[i]] = seen.get(part[i], -1) + 1
    place = np.empty(len(kps), int)
    place[order] = np.arange(len(kps))
    pick = np.lexsort((place, rank))[:POINTS]
    return xy[pick], np.clip(des[pick], 0, 255).astype(np.uint8)


def _pack(des: np.ndarray) -> np.ndarray:
    q = des >> 4
    return (q[:, ::2] << 4) | q[:, 1::2]


def _unpack(p: np.ndarray) -> np.ndarray:
    out = np.empty((len(p), 128), np.float32)
    out[:, ::2], out[:, 1::2] = p >> 4, p & 15
    return out * 16 + 8


# ---------- the evidence ----------


def positions(seg_frames: int, ramp_frames: int, fps: float) -> list[int]:
    """Where in each segment the film is measured: spread over the frames whose mark is at full strength."""
    a, b = ramp_frames, seg_frames - ramp_frames - 1
    if b < a:
        return [seg_frames // 2]
    n = max(2, round(PER_SECOND * seg_frames / fps))
    return np.unique(np.linspace(a, b, n).round().astype(int)).tolist()


@dataclass
class Film:
    """A film's evidence, in memory."""

    width: int  # the size its pictures were read at
    height: int
    sound_at: float  # where the film's first moment is in its sound, in seconds
    track: np.ndarray  # (2, the film's frames)
    frames: np.ndarray  # (n,) the film's frames measured, in order
    host: np.ndarray  # (n, 1 + N_DECOYS, cells), in HOST_UNITs (`host_at`)
    room: np.ndarray  # (n, cells), in hundredths
    marked: np.ndarray  # (k,) the frames with landmarks, in order
    first: np.ndarray  # (k + 1,) where each one's landmarks begin
    xy: np.ndarray  # (landmarks, 2)
    des: np.ndarray  # (landmarks, 64)
    row: dict[int, int] = field(init=False, repr=False)

    def __post_init__(self):
        self.row = {int(f): i for i, f in enumerate(self.frames)}

    def host_at(self, row: int) -> np.ndarray:
        """How one measured frame goes with each pattern in each cell: (patterns, cells)."""
        return self.host[row].astype(np.float32) * HOST_UNIT

    @cached_property
    def _points(self) -> dict[int, int]:
        return {int(f): i for i, f in enumerate(self.marked)}

    def points(self, frame: int) -> tuple[np.ndarray, np.ndarray] | None:
        """A frame's landmarks, or None when it has none measured."""
        i = self._points.get(frame)
        if i is None:
            return None
        s = slice(int(self.first[i]), int(self.first[i + 1]))
        return self.xy[s], _unpack(self.des[s])

    def near(self, frame: int) -> int:
        """The frame with landmarks nearest to `frame`."""
        i = int(np.searchsorted(self.marked, frame))
        around = self.marked[max(0, i - 1) : i + 1]
        return int(around[np.argmin(np.abs(around - frame))])

    ARRAYS = ("track", "frames", "host", "room", "marked", "first", "xy", "des")

    def packed(self) -> bytes:
        out = io.BytesIO()
        np.savez_compressed(
            out,
            size=np.int32([self.width, self.height]),
            sound_at=np.float64(self.sound_at),
            **{k: getattr(self, k) for k in self.ARRAYS},
        )
        return out.getvalue()

    @staticmethod
    def unpacked(data: bytes, m) -> Film:
        """The evidence `packed` made. `Damaged` when it is not evidence of job `m`'s film."""
        try:
            with np.load(io.BytesIO(data), allow_pickle=False) as z:
                w, h = (int(v) for v in z["size"])
                f = Film(w, h, float(z["sound_at"]), **{k: z[k] for k in Film.ARRAYS})
        except (ValueError, KeyError, TypeError, OSError, EOFError, zipfile.BadZipFile) as e:
            raise Damaged("its numbers can't be read") from e
        n, k, cells = len(f.frames), len(f.marked), len(Cells(m))
        if not (
            f.track.ndim == 2
            and f.track.shape[0] == 2
            and f.host.shape == (n, 1 + N_DECOYS, cells)
            and f.room.shape == (n, cells)
            and k > 0
            and f.first.shape == (k + 1,)
            and f.xy.shape == (int(f.first[-1]), 2)
            and f.des.shape == (len(f.xy), 64)
        ):
            raise Damaged("its numbers are not this job's")
        return f


# ---------- measuring a film ----------


def read_workers() -> int:
    """Threads for a read: all but two cores (the decoders), at most 12. UNDERPRINT_READ_WORKERS sets it."""
    try:
        return max(1, int(os.environ["UNDERPRINT_READ_WORKERS"]))
    except (KeyError, ValueError):
        return max(1, min(12, (os.cpu_count() or 2) - 2))


def measure(
    m,
    film: Path,
    chain: str,
    tick: Callable[[float], None] = lambda n: None,
    cancel: CancelToken | None = None,
) -> Film:
    """Read the film once, through `chain` (the frames every copy was made from), and measure it. `tick`
    hears the frames done."""
    from .errors import TooShort

    check_chain(chain)
    info = probe(film)
    size = working_size(info, WORK_W)
    cells = Cells(m)
    sf, n_segs = m.seg_frames, m.n_bits // cells.tiles
    at = positions(sf, int(m.settings.get("ramp_frames", 3)), float(Fraction(m.fps)))
    with_points = at[::2]
    scale = {}  # (segment, place in it) -> the size its landmarks are found at, taking turns
    for i, (seg, pos) in enumerate((s, p) for s in range(n_segs) for p in with_points):
        scale[seg, pos] = POINTS_AT[i % len(POINTS_AT)]
    level, moved, prev = [], [], None

    def one(seg: int, frames: list[tuple[int, np.ndarray]]):
        pats, sift, out = cells.patterns(seg), cv2.SIFT_create(nfeatures=600), []
        for pos, img in frames:
            grid = pt.to_grid(img, cells.gw, cells.gh)
            room = cells.sums(pt.visibility_mask(grid) * cells.keep) / np.maximum(cells.weight, 1e-6)
            out.append(
                (
                    seg * sf + pos,
                    (pats.measure(grid) / HOST_UNIT).astype(np.float16),
                    np.clip(room * 100, 0, 255).round().astype(np.uint8),
                    landmarks(img, sift, scale[seg, pos]) if pos in with_points else None,
                )
            )
        return out

    rows: list = []
    held: list[tuple[int, np.ndarray]] = []
    pending: deque = deque()
    reader = read_luma(film, chain, size)
    workers = read_workers()
    with one_picture_thread(), ThreadPoolExecutor(workers, thread_name_prefix="underprint-measure") as pool:
        try:
            i = -1
            for i, img in enumerate(reader):
                check(cancel)
                tick(1)
                # As `detect.activity_track` reads a file, from the picture at hand.
                c = cv2.resize(img, TRACK, interpolation=cv2.INTER_AREA)[6:30, 10:54].astype(np.float32)
                level.append(float(c.mean()))
                moved.append(0.0 if prev is None else float(np.abs(c - prev).mean()))
                prev = c
                seg, pos = divmod(i, sf)
                if seg < n_segs and pos in at:
                    held.append((pos, img.copy()))
                    if pos == at[-1]:
                        pending.append(pool.submit(one, seg, held))
                        held = []
                        while len(pending) > 3 * workers:
                            rows += pending.popleft().result()
            if held:  # the film ends inside this segment
                pending.append(pool.submit(one, i // sf, held))
            while pending:
                check(cancel)
                rows += pending.popleft().result()
        finally:
            reader.close()
            for f in pending:
                f.cancel()
    if len(level) < 2 or not rows:
        raise TooShort(film)
    points = [(f, *p) for f, _, _, p in rows if p is not None]
    return Film(
        *size,
        float(info.av_delay),
        np.stack([np.array(moved), np.r_[0.0, np.diff(level)]]).astype(np.float32),
        np.int32([r[0] for r in rows]),
        np.stack([r[1] for r in rows]),
        np.stack([r[2] for r in rows]),
        np.int32([p[0] for p in points]),
        np.r_[0, np.cumsum([len(p[1]) for p in points])].astype(np.int32),
        np.concatenate([p[1] for p in points]),
        _pack(np.concatenate([p[2] for p in points])),
    )


@contextlib.contextmanager
def one_picture_thread() -> Iterator[None]:
    """OpenCV on one thread for each caller: the frames are what is worked on side by side, and its
    numbers do not then depend on how many cores the machine has."""
    was = cv2.getNumThreads()
    cv2.setNumThreads(1)
    try:
        yield
    finally:
        cv2.setNumThreads(was)


# ---------- the file beside the key ----------


def check_field(d) -> list[str]:
    """What is wrong with a key file's `evidence` field (empty: nothing)."""
    from .reference import field_bad

    return field_bad(d, FIELDS, "evidence")


def file_name(manifest_path: Path) -> str:
    """The evidence's name beside its key file: `<job>.evidence` for `<job>.manifest.json`."""
    name = Path(manifest_path).name
    return (
        name[: -len(".manifest.json")] if name.endswith(".manifest.json") else Path(name).stem
    ) + ".evidence"


class Status(enum.Enum):
    NONE = "none"  # the job has none: it is measured from the film, or from an older version's small copy
    SAVED = "saved"  # there, of the size it was saved at (proven only when opened)
    MISSING = "missing"  # the key file names one that is not beside it
    DAMAGED = "damaged"  # there, but not of the size it was saved at


def status(manifest_path: Path) -> Status:
    """Whether a job's evidence is there, at a glance (a trace proves it)."""
    from .embed import Manifest

    m = Manifest.load(manifest_path)
    if m.evidence is None:
        return Status.NONE
    try:
        size = (Path(manifest_path).parent / m.evidence["file"]).stat().st_size
    except FileNotFoundError:
        return Status.MISSING
    return Status.SAVED if size == m.evidence["size"] else Status.DAMAGED


def write(film: Film, path: Path, key: bytes, run_id: str | None = None) -> dict:
    """Seal the evidence at `path`; return the key file's field for it. It is written under a temporary
    name beside it and takes its name only when whole."""
    path = Path(path)
    run = run_id if run_id and re.fullmatch(r"[0-9a-f]{8}", run_id) else os.urandom(4).hex()
    tmp = path.with_name(f"{path.name}.{run}.tmp")
    out = io.BytesIO()
    seal(KIND, [film.packed()], out, key)
    data = out.getvalue()
    try:
        with open(tmp, "xb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except OSError as e:
        tmp.unlink(missing_ok=True)
        if e.errno in (errno.ENOSPC, getattr(errno, "EDQUOT", errno.ENOSPC)):
            from .embed import free_space

            raise DiskFull(path.parent, free_space(path.parent) or 0) from e
        raise
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return {"file": path.name, "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}


def load(manifest_path: Path, m=None) -> Film:
    """The job's evidence. `EvidenceDamaged` when it does not open as this job's (changed, cut short,
    another job's), FileNotFoundError when it is not there, ValueError when the job has none."""
    from .embed import Manifest

    m = m or Manifest.load(manifest_path)
    if m.evidence is None:
        raise ValueError(f"job {m.job} has no evidence saved")
    path = Path(manifest_path).parent / m.evidence["file"]
    return read(path.read_bytes(), m, path)


def read(data: bytes, m, path: Path) -> Film:
    """`load`, of the bytes of the file at `path`."""
    try:
        if hashlib.sha256(data).hexdigest() != m.evidence["sha256"]:
            raise Damaged("it is not the file this job saved")
        return Film.unpacked(b"".join(unseal(KIND, io.BytesIO(data), m.key)), m)
    except Damaged as e:
        raise EvidenceDamaged(str(e), path) from None


def from_film(
    manifest_path: Path,
    m,
    original: Path | None,
    force: bool = False,
    hashed: Callable[[float], None] = lambda n: None,
    tick: Callable[[float], None] = lambda n: None,
    cancel: CancelToken | None = None,
) -> Film:
    """A job's film measured: its original (given, or where the key file says; checked by its SHA-256,
    `OriginalDiffers` otherwise), or the small copy an older version saved when that is not at hand."""
    from . import reference
    from .embed import identity, sha256

    given, original = original is not None, Path(original or m.source)
    small = m.reference is not None and (Path(manifest_path).parent / m.reference["file"]).exists()
    if original.exists() or given or not small:
        seen = identity(original)
        same = sha256(original, hashed) == m.source_sha256
        if same or force:
            chain = m.chain or source_chain(probe(original), m.settings.get("pre_filter"))
            check_filters(chain)  # one this ffmpeg lacks is named, and is no fault of the film
            film = measure(m, original, chain, tick, cancel)
            if identity(original) != seen:
                raise EvidenceNotMade(FILM_CHANGED)
            return film
        if given or not small:
            raise OriginalDiffers()
    with reference.opened(manifest_path) as copy:
        return measure(m, copy, m.reference["chain"], tick, cancel)


def find(manifest_path: Path, m, original: Path | None, force: bool, log, cancel: CancelToken | None) -> Film:
    """The job's evidence: as saved, or measured now when there is none that opens and its film is at
    hand. Without the film either, why the saved one could not be read."""
    if m.evidence is not None:
        try:
            film = load(manifest_path, m)
            drop_small_copy(manifest_path)
            return film
        except (EvidenceDamaged, FileNotFoundError):
            if not Path(original or m.source).exists():
                raise
    log("This job has no evidence saved: measuring its film first...")
    return measured(manifest_path, original, force, log=log, cancel=cancel)[0]


def measured(
    manifest_path: Path,
    original: Path | None = None,
    force: bool = False,
    progress=None,
    log: Callable[[str], None] = lambda s: None,
    cancel: CancelToken | None = None,
) -> tuple[Film, bool]:
    """The evidence of a job that has none, from its film, and whether that film is the job's own. It is
    saved (`make`), so that this happens once. It serves this one trace only when it can't be saved (a
    read-only folder, a full disk), or with `force` when the film is not the one its copies were made from."""
    from .embed import Manifest

    try:
        return _made(manifest_path, original, progress, cancel, log), True
    except OriginalDiffers:
        if not force:
            raise
    m = Manifest.load(manifest_path)
    meter = Meter({"evidence": 100}, progress, cancel)
    meter.at("evidence")
    tick = meter.counter("evidence", max(1, m.n_frames))
    return from_film(manifest_path, m, original, force, tick=tick, cancel=cancel), False


def make(
    manifest_path: Path,
    original: Path | None = None,
    progress=None,
    cancel: CancelToken | None = None,
) -> dict:
    """Measure a job's film once and save its evidence beside its key file (`from_film` says which film);
    evidence that is there and opens is left as it is.
    Once that opens, the key file names it, and the small copy an older version saved is removed: nothing
    needs it any more. The key file is replaced in one step, and stays as it is when anything fails; one
    that changed meanwhile is left alone (`RuntimeError`). Returns the field. `progress` hears the stages
    "hash" and "evidence"."""
    from .embed import Manifest

    _made(manifest_path, original, progress, cancel)
    return Manifest.load(manifest_path).evidence


def _made(
    manifest_path: Path,
    original: Path | None,
    progress,
    cancel: CancelToken | None,
    log: Callable[[str], None] | None = None,
) -> Film:
    """`make`; with `log`, evidence that can't be saved is said there and used all the same."""
    from .embed import Manifest, identity

    manifest_path = Path(manifest_path)
    m, before = Manifest.load(manifest_path), identity(manifest_path)
    with contextlib.suppress(FileNotFoundError, ValueError):
        film = load(manifest_path, m)
        drop_small_copy(manifest_path)
        return film
    meter = Meter({"hash": 15, "evidence": 85}, progress, cancel)
    meter.at("hash")
    path = Path(original or m.source)
    hashed = meter.counter("hash", max(1, path.stat().st_size if path.exists() else 1))
    tick = meter.counter("evidence", max(1, m.n_frames))
    try:
        film = from_film(manifest_path, m, original, False, hashed, tick, cancel)
    except (OSError, ValueError, OriginalDiffers):
        with contextlib.suppress(OSError, ValueError):  # another process made it, and removed the small copy
            return load(manifest_path)
        raise
    try:
        film = keep(manifest_path, film, before)
    except (OSError, KeyFileChanged) as e:
        if log is None:
            raise
        log(f"The evidence could not be saved beside the key file: {e}")
    meter.finish()
    return film


class KeyFileChanged(EvidenceNotMade):
    """The key file is no longer the one a film was measured for."""


def keep(manifest_path: Path, film: Film, before: tuple, run_id: str | None = None) -> Film:
    """Save a job's evidence and name it in its key file, which was `before` (`embed.identity`) when the
    film was measured. When another process saved the job's evidence meanwhile, that one is the job's."""
    from .embed import Manifest, identity

    with alone(manifest_path):
        _clear_left(manifest_path)
        m = Manifest.load(manifest_path)
        with contextlib.suppress(FileNotFoundError, ValueError):
            return load(manifest_path, m)
        if identity(manifest_path) != before:
            raise KeyFileChanged("the key file changed while its evidence was made; nothing was changed")
        old = m.reference and manifest_path.parent / m.reference["file"]
        file = free_place(manifest_path)
        m.evidence, m.reference = write(film, file, m.key, run_id), None
        try:
            film = load(manifest_path, m)  # proven to open before anything depends on it
            m.save(manifest_path)  # a new file, then replace: the old one is whole until then
        except BaseException:
            file.unlink(missing_ok=True)  # no key file names it
            raise
        if old:
            give_up_small_copy(old, m.key)
    return film


def give_up_small_copy(path: Path, key: bytes) -> None:
    """Remove the small copy of the film an older version saved, once the evidence of the job with this key
    opens. It stays while another copy of the job's key file beside it still has only that to be measured
    from, or can't be looked at just now; the last one that needs it removes it. In use: it goes the next
    time (`drop_small_copy`)."""
    if not is_small_copy(path, key):
        return
    with contextlib.suppress(OSError):
        for m in key_files(path.parent, key):
            if m.evidence is None and m.reference and m.reference["file"] == path.name:
                return
        path.unlink(missing_ok=True)


def give_up_evidence(folder: Path, field: dict, key: bytes) -> None:
    """Remove evidence a key file in `folder` named by `field` until it took newer. It stays while another
    copy of that key file names it, or can't be looked at just now, and while another program holds it."""
    path = folder / field["file"]
    if not is_evidence(path, key):
        return
    with contextlib.suppress(OSError):
        if all(m.evidence != field for m in key_files(folder, key)):
            path.unlink(missing_ok=True)


def key_files(folder: Path, key: bytes) -> Iterator:
    """The key files in a folder that are of the job with this key: a person may keep copies of one.
    OSError when one can't be read just now."""
    from .embed import Manifest

    for path in folder.glob("*.json"):
        try:
            m = Manifest.load(path)
        except (FileNotFoundError, EngineError, ValueError):  # gone, or no key file a trace could use
            continue
        if m.key == key:
            yield m


def is_small_copy(path: Path, key: bytes) -> bool:
    """Whether a file is the small copy of its film an older version saved for the job with this key."""
    from .reference import KIND as SMALL

    return opens(SMALL, path, key)


def is_evidence(path: Path, key: bytes) -> bool:
    """Whether a file is evidence of the job with this key."""
    return opens(KIND, path, key)


def free_place(manifest_path: Path, name: str | None = None) -> Path:
    """Where a job's evidence is saved: at `name` (else `<job>.evidence`) beside its key file, or beside
    whatever is there. No file is ever written over: it may be another job's, or another copy of this key
    file may name it."""
    file = manifest_path.parent / (name or file_name(manifest_path))
    while file.exists():
        file = file.with_name(f"{Path(file_name(manifest_path)).stem}.{os.urandom(4).hex()}.evidence")
    return file


@contextlib.contextmanager
def alone(manifest_path: Path) -> Iterator[None]:
    """One process at a time puts evidence beside a job's key file: a sync, a trace and Make Evidence may
    each have measured the same older job. The system drops the lock of a process that dies. Its empty
    file is in the temporary folder, as the keys folder may be read-only."""
    place = os.path.normcase(Path(manifest_path).resolve())
    name = f"underprint-key-{hashlib.sha256(place.encode()).hexdigest()[:32]}.lock"
    with open(Path(tempfile.gettempdir()) / name, "ab") as f:
        _lock(f)
        try:
            yield
        finally:
            _unlock(f)


if os.name == "nt":
    import msvcrt

    def _lock(f) -> None:
        while True:
            f.seek(0)
            try:
                return msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as e:
                if e.errno not in (errno.EACCES, errno.EDEADLK):
                    raise
                time.sleep(0.05)  # held

    def _unlock(f) -> None:
        f.seek(0)
        msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)

else:
    import fcntl

    def _lock(f) -> None:
        fcntl.flock(f, fcntl.LOCK_EX)

    def _unlock(f) -> None:
        fcntl.flock(f, fcntl.LOCK_UN)


def drop_small_copy(manifest_path: Path) -> None:
    """Remove the small copy of the film an older version saved, left beside the key file of a job whose
    evidence opens because another program held it. Only a file of that name that is this job's."""
    from .embed import Manifest

    path = Path(manifest_path).parent / (Path(file_name(manifest_path)).stem + ".reference")
    if path.exists():
        give_up_small_copy(path, Manifest.load(manifest_path).key)


def _clear_left(manifest_path: Path) -> None:
    """Remove a half-written file a killed maker left beside the key file (`<name>.<8 hex digits>.tmp`)."""
    left = re.compile(re.escape(file_name(manifest_path)) + "[.][0-9a-f]{8}[.]tmp")
    with contextlib.suppress(OSError):
        for q in Path(manifest_path).parent.iterdir():
            if left.fullmatch(q.name):
                q.unlink(missing_ok=True)
