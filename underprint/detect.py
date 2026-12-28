"""Find whose copy a suspect video is, from the job's key file and its evidence (`forensic`): the
numbers measured from the film as its copies were made. No film is read, and none has to be kept.

0. Exact file: if the suspect is byte-for-byte an issued copy, say so.
1. Time: line the suspect up with the film on a per-frame activity track (survives crop,
   scaling, camcording and frame-rate changes; handles trims, re-cut pieces and small speed
   changes). A still with no motion is placed by the job's own patterns instead.
2. Space: for the frames measured, register the suspect onto the film's kept landmarks with SIFT +
   homography (crop, scale, rotation, perspective, mirror).
3. Signal: how the suspect frame goes with each segment's pattern, cell by cell, less how the film's
   own frame goes with it (kept): a soft bit per tile per segment.
4. Identity: Tardos score per recipient, with a Chernoff bound on the chance that a recipient
   whose copy was not used scores that high. Verdicts:
   - exact copy: byte-for-byte an issued copy;
   - match: an issued copy met the threshold;
   - not enough evidence: even a perfect fit could not have met it (too short, too damaged);
   - mark not found: no codeword fits and the job's mark is not detectably there (decoy test);
   - no match: the job's mark is there but fits no issued copy (e.g. many copies mixed).
"""

from __future__ import annotations

import hashlib
import math
import threading
from collections import deque
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path
from typing import Protocol

import cv2
import numpy as np

from . import audio, forensic
from . import pattern as pt
from .embed import SOUND_VERSION, Manifest, Recipient, sha256
from .errors import DamagedKeyFile, TooShort
from .forensic import FITTED, N_DECOYS, TRACK, WORK_W, Cells, Film, Patterns, one_picture_thread, read_workers
from .keys import biases, codeword, log10_false_alarm_bound, score, score_parts
from .progress import CancelToken, Meter, Reporter, check
from .video import (
    SOUND_RATE,
    probe,
    probe_sound,
    read_luma,
    read_sound,
    working_size,
)

SPEEDS = (1.0, 1.04, 1 / 1.04, 1.1, 1 / 1.1)
MIN_INLIERS = 10
PLACE_PEAKS = 6  # moments a clip's motion fits alike that are looked at as pictures
PLACE_CLEAR = 0.7  # the picture settles a place only if no other fits this share as well
PLACE_TRIES = 48  # pictures compared at most, to place one suspect
PRESENT = 5.0  # presence t above which the mark counts as found
FOUND_LOG10 = -3.0  # ... or one recipient's score this unlikely by chance, over all recipients
STILL_MARGIN = 2.0  # a still excerpt is moved only if the real patterns beat every decoy set by this
STAGES = {"hash": 4, "align": 30, "read": 64, "score": 2}  # rough share of the time each takes
READ_COST = 30  # a frame read for the mark costs about this many frames merely decoded
TRACKS = 8  # recipients, strongest first, whose agreement per second is kept
SAMPLES = 6  # frames kept as examples of the mark, one per sixth of the suspect
LEAST_ROOM = 5  # hundredths of the mark a cell of a film frame was given: with less it says nothing
SOUND_PIECE_S = 60.0  # the suspect's sound is read this much at a time
SOUND_MIN_S = 3.0  # a stretch of the suspect shorter than this is not read for its sound
SOUND_MAX_S = 600.0  # at most this much of the suspect's sound is read, spread over it
SOUND_PRESENT = 3.0  # the sound's bits are scored only if its presence test (no codeword) passes this
SOUND_SHARE = 0.2  # of the read stage, the share the sound takes when it is read


# ---------- 1. time ----------


def activity_track(
    path: Path,
    chain: str,
    tick: Callable[[float], None],
    start: float | None = None,
    frames: int | None = None,
    threads: int | None = None,
) -> np.ndarray:
    """Per frame: how much the centre of the picture changed, and how its brightness moved; from
    `start` seconds, at most `frames` frames (default: the whole file). `threads` caps the decoder
    for a track made beside a render (the same track)."""
    mean, diff, prev = [], [], None
    reader = read_luma(path, chain, TRACK, start=start, threads=threads)  # streamed: ~170k frames a feature
    try:
        for f in reader:
            tick(1)
            c = f[6:30, 10:54].astype(np.float32)  # centre, away from borders and bars
            mean.append(float(c.mean()))
            diff.append(0.0 if prev is None else float(np.abs(c - prev).mean()))
            prev = c
            if frames is not None and len(mean) >= frames:
                break
    finally:
        reader.close()
    if len(mean) < 2:
        raise TooShort(path)
    return np.stack([np.array(diff), np.r_[0.0, np.diff(mean)]])  # (2, n), raw


def suspect_chain(fps: Fraction) -> str:
    """How a suspect is read: on the original's clock, nothing else assumed about it."""
    return f"fps={fps.numerator}/{fps.denominator}"


class Memo(Protocol):
    """Where detect gets a file's SHA-256 and activity track. A caller that keeps them between
    checks (a search over many jobs) passes its own; each must be what the plain functions give.
    One with `alignments` and `registrations` dicts also keeps the time map and each frame's
    registration there, for the next job of the same film read in the same search."""

    def sha256(self, path: Path, tick: Callable[[float], None]) -> str: ...

    def track(self, path: Path, chain: str, tick: Callable[[float], None]) -> np.ndarray: ...


class Plain:
    """Compute every time."""

    def sha256(self, path: Path, tick: Callable[[float], None]) -> str:
        return sha256(path, tick)

    def track(self, path: Path, chain: str, tick: Callable[[float], None]) -> np.ndarray:
        return activity_track(path, chain, tick)


def _normalise(track: np.ndarray) -> np.ndarray:
    out = []
    # In 64 bits: over a feature's frames, running sums made in 32 lose more than a quiet stretch holds.
    for f in np.asarray(track, np.float64):
        f = f - np.median(f)
        out.append(f / (np.std(f) + 1e-6))
    return np.stack(out)


def _resample(track: np.ndarray, speed: float) -> np.ndarray:
    """The suspect's track on the original's clock, if the suspect plays `speed` times faster."""
    n = track.shape[1]
    if speed == 1.0:
        return track
    t = np.arange(int(n * speed)) / speed
    return np.stack([np.interp(t, np.arange(n), ch) for ch in track])


def _ncc(signal: np.ndarray, window: np.ndarray) -> np.ndarray:
    """Normalised cross-correlation of window over signal, averaged over channels."""
    from scipy.signal import correlate  # imported on first use: SciPy takes a second to load

    n = window.shape[1]
    out = 0
    for s, w in zip(signal, window):
        w = w - w.mean()
        wn = np.linalg.norm(w) + 1e-9
        num = correlate(s, w, mode="valid", method="fft")
        cs, cs2 = np.cumsum(np.r_[0, s]), np.cumsum(np.r_[0, s * s])
        sums, sums2 = cs[n:] - cs[:-n], cs2[n:] - cs2[:-n]
        den = np.sqrt(np.maximum(sums2 - sums * sums / n, 1e-9)) * wn
        out = out + num / den
    return out / len(signal)


def _peaks(r: np.ndarray, guard: int, floor: float, limit: int) -> list[int]:
    """The best offsets of one window, each at least `guard` from the others and no worse than
    `floor`, best first, `limit` at most."""
    r, out = r.copy(), []
    while len(out) < limit:
        j = int(np.argmax(r))
        if r[j] < floor:
            break
        out.append(j)
        r[max(0, j - guard) : j + guard + 1] = -np.inf
    return out


def time_map(
    orig_track: np.ndarray,
    susp_track: np.ndarray,
    fps: float,
    tick: Callable[[float], None],
    strict: bool = False,
    ambiguous: list | None = None,
    confirm: Callable[[int, int], float] | None = None,
) -> tuple[np.ndarray, float]:
    """Original frame index for every suspect frame (-1 where unknown), and a match quality.

    Long windows (20 s) find the offset reliably; short ones (6 s) follow cuts in a re-edit.
    A window counts only if its best offset clearly beats every other offset. `strict`: a window
    that leaves no other offset to beat (as wide as the original, give or take 2 s) does not count
    either. `tick` hears the share of the windows done. `ambiguous`, if given, hears (start, end)
    of each window that fits well enough but at more than one moment (an original that repeats);
    the mapping is the same either way. `confirm`, if given, settles such a window by its picture:
    asked (suspect frame, original frame) for the window's middle at each moment it fits, it says
    how well the two pictures fit (0: not at all). The window counts where the picture fits, if
    it fits one moment clearly better than every other. Nothing here looks at a codeword.
    """
    n_s, n_o = susp_track.shape[1], orig_track.shape[1]
    votes: list[tuple[int, int, int, float]] = []  # (start, end, offset, ncc)
    plans = []
    for window_s, min_ncc in ((20.0, 0.45), (6.0, 0.6)):
        win = min(n_s, n_o, max(int(window_s * fps), 48))
        step = max(win // 2, 1)
        starts = list(range(0, max(n_s - win, 0) + 1, step))
        if starts[-1] != n_s - win and n_s > win:
            starts.append(n_s - win)
        plans.append((win, min_ncc, starts))
    n_windows = sum(len(starts) for _, _, starts in plans)
    guard = int(2 * fps)
    for win, min_ncc, starts in plans:
        for k in starts:
            tick(1 / n_windows)
            r = _ncc(orig_track, susp_track[:, k : k + win])
            j = int(np.argmax(r))
            rest = np.r_[r[: max(0, j - guard)], r[j + guard + 1 :]]
            if strict and not rest.size:
                continue
            second = float(rest.max()) if rest.size else -1.0
            if r[j] >= min_ncc and r[j] - second >= 0.08:
                votes.append((k, k + win, j - k, float(r[j])))
            elif r[j] >= min_ncc:
                if ambiguous is not None:
                    ambiguous.append((k, k + win))
                if confirm is not None:
                    mid = k + win // 2
                    fits = sorted(
                        ((confirm(mid, c + win // 2), c) for c in _peaks(r, guard, r[j] - 0.08, PLACE_PEAKS)),
                        reverse=True,
                    )
                    if fits and fits[0][0] > 0 and all(f < PLACE_CLEAR * fits[0][0] for f, _ in fits[1:]):
                        votes.append((k, k + win, fits[0][1] - k, float(r[fits[0][1]])))
    mapping = np.full(n_s, -1, dtype=np.int64)
    best = np.full(n_s, -np.inf)
    for a, b, off, q in votes:
        idx = np.arange(a, b)
        better = q > best[a:b]
        mapping[idx[better]] = idx[better] + off
        best[idx[better]] = q
    mapping[(mapping < 0) | (mapping >= n_o)] = -1
    quality = float(np.sum(np.where(mapping >= 0, best, 0.0)))
    return mapping, quality


def align(
    orig_track: np.ndarray,
    susp_track: np.ndarray,
    fps: float,
    tick: Callable[[float], None] = lambda f: None,
    strict: bool = False,
    ambiguous: list | None = None,
    confirm: Callable[[int, int], float] | None = None,
) -> tuple[np.ndarray, float]:
    """Best mapping over a few playback speeds. Returns (orig index per suspect frame, speed).
    `tick` hears the share of the work done; `strict` and `ambiguous` (at any speed) as in time_map.
    The speeds are tried side by side (each is a time map of its own, on SciPy's FFT) and weighed
    in their order, so the answer is the one trying them in turn gives. `confirm` as in time_map,
    asked by the suspect's own frame number; with it the speeds are tried one after another, the
    file's own speed first, so the pictures it may compare go to the likeliest speed."""
    o = _normalise(orig_track)
    lock = threading.Lock()

    def heard(f: float) -> None:
        with lock:
            tick(f / len(SPEEDS))

    def one(sp: float):
        twice = [] if ambiguous is not None else None
        last = susp_track.shape[1] - 1
        seen = None if confirm is None else (lambda i, oj: confirm(min(last, int(round(i / sp))), oj))
        mp_, q = time_map(o, _normalise(_resample(susp_track, sp)), fps, heard, strict, twice, seen)
        return mp_, q / sp, twice  # quality per suspect frame, comparable across speeds

    if confirm is not None:
        tried = [one(sp) for sp in SPEEDS]
    else:
        with ThreadPoolExecutor(len(SPEEDS), thread_name_prefix="underprint-align") as pool:
            tried = list(pool.map(one, SPEEDS))
    best = (None, 0.0, 1.0)
    for sp, (mp_, q, twice) in zip(SPEEDS, tried):
        if ambiguous is not None:
            ambiguous.extend(twice)
        if best[0] is None or q > best[1] * 1.05:
            best = (mp_, q, sp)
    mp, _, sp = best
    n = susp_track.shape[1]
    i = np.minimum(np.rint(np.arange(n) * sp).astype(np.int64), len(mp) - 1)
    return mp[i], sp


def picture_fit(
    suspect: Path,
    s_chain: str,
    ssize: tuple[int, int],
    film: Film,
    fps: float,
    tries: int = PLACE_TRIES,
) -> Callable[[int, int], float]:
    """`confirm` for `align`: how well suspect frame j fits the film's frame k as a picture (the
    inliers of `register`, 0 when it does not register), for `tries` pairs at most. Compared at the
    nearest frame whose landmarks were kept, the suspect's moved as far. It reads one frame and no key,
    so asking it cannot bias a verdict."""
    frames: dict[int, np.ndarray | None] = {}
    seen: dict[tuple[int, int], float] = {}

    def one(n: int) -> np.ndarray | None:
        reader = read_luma(suspect, s_chain, ssize, start=n / fps if n else None)
        try:
            return next(reader, None)
        finally:
            reader.close()

    def confirm(j: int, k: int) -> float:
        near = film.near(k)
        j = j + near - k
        if j < 0:
            return 0.0
        if (j, near) not in seen:
            if len(seen) >= tries:
                return 0.0
            if j not in frames:
                frames[j] = one(j)
            H, n_in = (None, 0) if frames[j] is None else register(frames[j], film.points(near))
            seen[(j, near)] = float(n_in) if H is not None else 0.0
        return seen[(j, near)]

    return confirm


# ---------- 2. space ----------

_sift = threading.local()


def _features(img: np.ndarray):
    if not hasattr(_sift, "one"):
        _sift.one = cv2.SIFT_create(nfeatures=2000)
    return _sift.one.detectAndCompute(img, None)


def register(susp: np.ndarray, points: tuple[np.ndarray, np.ndarray] | None) -> tuple[np.ndarray | None, int]:
    """Homography taking suspect pixels to the film's, and its inlier count, from the film's kept
    landmarks (`forensic.Film.points`).

    Rejected unless the inliers are many and spread over the picture, so a fit on one logo or
    one patch of texture cannot pass.
    """
    best = (None, 0)
    if points is None or len(points[0]) < MIN_INLIERS:
        return best
    xy, des_o = points
    area = susp.shape[0] * susp.shape[1]
    for flip in (False, True):
        img = cv2.flip(susp, 1) if flip else susp
        kp_s, des_s = _features(img)
        if des_s is None or len(kp_s) < MIN_INLIERS:
            continue
        # From the film's few landmarks to the suspect's many: the second best is then a real rival.
        pairs = cv2.BFMatcher(cv2.NORM_L2).knnMatch(des_o, des_s, k=2)
        good = [m for m, *rest in pairs if rest and m.distance < 0.8 * rest[0].distance]
        if len(good) < MIN_INLIERS or len({m.trainIdx for m in good}) < MIN_INLIERS:
            continue
        src = np.float32([kp_s[m.trainIdx].pt for m in good])
        dst = np.float32([xy[m.queryIdx] for m in good])
        H, inl = cv2.findHomography(src, dst, cv2.USAC_MAGSAC, 2.5)
        if H is None or not np.isfinite(H).all():
            continue
        inl = inl.ravel().astype(bool)
        n_in = len(np.unique(src[inl], axis=0))
        if n_in < MIN_INLIERS or cv2.contourArea(cv2.convexHull(src[inl])) < 0.05 * area:
            continue
        if n_in > best[1]:
            if flip:
                w = susp.shape[1]
                F = np.array([[-1, 0, w - 1], [0, 1, 0], [0, 0, 1]], np.float64)
                H = H @ F
            best = (H, n_in)
        if best[1] >= 0.4 * len(xy):
            break
    return best


# ---------- 3. signal ----------


@dataclass
class SegStats:
    c: np.ndarray
    d: np.ndarray
    frames: int = 0


@dataclass
class Unfilmed:
    """What a suspect frame holds beyond the film's own, per pattern and cell."""

    left: np.ndarray  # (patterns, cells): what the film does not explain
    noise: np.ndarray  # (cells,): its variance, as the patterns never used have it
    good: np.ndarray  # (cells,): which could be read
    gain: np.ndarray  # (cells,): how much brighter the suspect is there


def unfilmed(img: np.ndarray, H: np.ndarray, film: Film, frame: int, pats: Patterns) -> Unfilmed | None:
    """Take the film's own frame off a suspect frame, by the numbers kept of it; None when too
    little of the picture can be read.

    How the suspect goes with a pattern is how the film's frame goes with it (kept), times how much
    brighter the suspect is there, plus the mark. The brightness is one smooth curve over the picture
    (six numbers: a filmed screen is brighter in the middle than at its edges), fitted on FITTED
    patterns that were never used, so nothing of the mark can go into it. Cells the film cannot explain
    (a black box over the names, burned-in subtitles, a logo) are found by those same patterns and left
    out."""
    cells = pats.cells
    size = (film.width, film.height)
    warped = cv2.warpPerspective(img.astype(np.float32), H, size, flags=cv2.INTER_LINEAR)
    inside = cv2.warpPerspective(np.ones_like(img, np.float32), H, size, flags=cv2.INTER_LINEAR)
    inside = cv2.erode((inside > 0.999).astype(np.uint8), np.ones((5, 5), np.uint8)).astype(np.float32)
    outside = (pt.to_grid(inside, cells.gw, cells.gh) < 0.98).astype(np.float32)
    seen = cells.used & (cells.sums(cells.keep * outside) < 0.02 * cells.weight)
    if seen.sum() < 6:
        return None
    got = pats.measure(pt.to_grid(warped, cells.gw, cells.gh))
    host = film.host_at(film.row[frame])
    # Black bars and dark cells were given no mark and hold no picture to judge the others by.
    seen = seen & (film.room[film.row[frame]] >= LEAST_ROOM)
    if seen.sum() < 6:
        return None
    good = seen
    for _ in range(3):
        w = np.tile(1 / np.sqrt(cells.weight[good]), FITTED)[:, None]
        A = (host[1 : 1 + FITTED, good, None] * cells.terms[good]).reshape(-1, cells.terms.shape[1])
        g, *_ = np.linalg.lstsq(A * w, got[1 : 1 + FITTED, good].reshape(-1) * w[:, 0], rcond=None)
        gain = cells.terms @ g
        left = got - host * gain
        spread = np.sqrt(np.mean(left[1 : 1 + FITTED] ** 2, axis=0) / np.maximum(cells.weight, 1e-6))
        typical = float(np.median(spread[good]))
        new = seen & (spread <= 4 * typical + 1e-3)
        if (new == good).all() or new.sum() < 6:
            break
        good = new
    if new.sum() < 6 or not np.isfinite(left).all():
        return None
    # A cell's noise is what its own never-used patterns read, steadied by the frame's typical one.
    noise = (np.sum(left[1 : 1 + FITTED] ** 2, axis=0) + 4 * typical**2 * cells.weight) / (FITTED + 4) + 1e-6
    return Unfilmed(left, noise, good, gain)


def frame_evidence(
    img: np.ndarray, H: np.ndarray, film: Film, frame: int, pats: Patterns
) -> tuple[np.ndarray, np.ndarray] | None:
    """For the real pattern, then each decoy the brightness was not fitted on, and each of the job's
    tiles: the correlation, and its variance. Each cell counts by how much mark its picture was given."""
    u = unfilmed(img, H, film, frame, pats)
    if u is None:
        return None
    expected = film.room[film.row[frame]] / 100.0 * pats.cells.weight * u.good
    left = np.concatenate([u.left[:1], u.left[1 + FITTED :]])
    c = pats.cells.folded(left * expected / u.noise)
    d = pats.cells.folded(expected * expected / u.noise)
    return c, np.broadcast_to(d, c.shape)


# ---------- reading many frames: segments side by side, their results in the suspect's order ----------


class _SegmentReader:
    """Reads one segment's frames at a time, a few segments side by side on threads. A frame's numbers
    depend on that frame alone (OpenCV works on one thread for each), and they are taken in the
    suspect's order, so the answer is the one reading them one by one gives."""

    def __init__(self, m: Manifest, film: Film, speed: float = 1.0):
        self.cells, self.film, self.speed, self.fps = Cells(m), film, speed, float(Fraction(m.fps))
        n = read_workers()
        self.depth = 3 * n
        self.kept: dict[int, Patterns] = {}
        self.lock = threading.Lock()
        self.pool = ThreadPoolExecutor(n, thread_name_prefix="underprint-read")
        self.quiet = one_picture_thread()
        self.quiet.__enter__()

    def patterns(self, seg: int) -> Patterns:
        """A segment's patterns; the last few kept (a race makes one twice, the same)."""
        with self.lock:
            got = self.kept.get(seg)
        if got is None:
            got = self.cells.patterns(seg)
            with self.lock:
                self.kept[seg] = got
                while len(self.kept) > 64:
                    self.kept.pop(next(iter(self.kept)))
        return got

    def carries(self, a: tuple[int, int], b: tuple[int, int]) -> bool:
        """Whether a registration made on one (suspect frame, film frame) may be used for another: within
        2 s, and on the same unbroken stretch (no cut or re-edit in between)."""
        moved = b[0] - a[0]
        return abs(moved) <= 2 * self.fps and abs((b[1] - a[1]) - moved * self.speed) <= 2

    def _read(self, seg: int, frames: list) -> list:
        found: dict[int, np.ndarray] = {}
        at = {j: mo for j, mo, *_ in frames}
        out = []
        for j, mo, img, H, find in frames:
            if find:
                H = register(img, self.film.points(mo))[0]
            if H is not None:
                found[j] = H
        for j, mo, img, *_ in frames:
            H = found.get(j)
            if H is None:  # the nearest of this segment's own
                near = [k for k in found if self.carries((k, at[k]), (j, mo))]
                H = found[min(near, key=lambda k: abs(k - j))] if near else None
            ev = None if H is None else frame_evidence(img, H, self.film, mo, self.patterns(seg))
            out.append((found.get(j), H, ev))
        return out

    def submit(self, seg: int, frames: list) -> Future:
        """For each (suspect frame, film frame, picture, registration or None, whether to register it
        here): (its own registration, the one it was read with, its evidence)."""
        return self.pool.submit(self._read, seg, frames)

    def close(self) -> None:
        self.pool.shutdown(wait=True, cancel_futures=True)
        self.quiet.__exit__(None, None, None)


def _soft_bits(y: np.ndarray) -> np.ndarray:
    """The soft bits to three decimals for the evidence. A bit read faintly keeps its sign (0.001 at
    the least): 0 means only "not read", so the bits shown are the bits the scores were made from."""
    s = np.round(y, 3)
    return np.where((s == 0) & (y != 0), np.copysign(0.001, y), s)


def recipient_code(manifest_path: Path, recipient_id: str) -> np.ndarray | None:
    """The hidden code one recipient's copy carries: +1 or -1 for each segment and tile, as
    (segments, tiles). It is the sign the segment's pattern was painted with in that tile, and
    what a soft bit read from a file (`Evidence.soft`) is held against. None when the job has no
    such recipient."""
    m = Manifest.load(manifest_path)
    if not any(r.id == recipient_id for r in m.recipients):
        return None
    n_tiles = int(m.settings.get("tiles_x", 1)) * int(m.settings.get("tiles_y", 1))
    p = biases(m.key, m.n_bits, m.settings.get("tardos_cutoff", 0.05))
    return np.where(codeword(m.key, recipient_id, p), 1, -1).astype(np.int8).reshape(-1, n_tiles)


def _measured_near(film: Film, seg_frames: int, frame: int) -> int | None:
    """The measured frame nearest to `frame` in the segment it is in: they carry the same mark."""
    same = [
        int(f)
        for f in film.frames[np.abs(film.frames - frame) < seg_frames]
        if f // seg_frames == frame // seg_frames
    ]
    return min(same, key=lambda f: abs(f - frame)) if same else None


def mark_read(
    manifest_path: Path, film: Film, suspect: Path, suspect_frame: int, film_frame: int
) -> tuple[np.ndarray, np.ndarray] | None:
    """What one suspect frame holds along the job's pattern beyond the film's own picture, read as detect
    reads it: (the suspect's picture laid in the film's place (h, w), the mark on the grid (gh, gw) in
    grey levels, 0 over the name cards and wherever it could not be read). Frames count on the film's
    clock. None when the suspect can't be lined up there."""
    m = Manifest.load(manifest_path)
    at = _measured_near(film, m.seg_frames, film_frame)
    if at is None:
        return None
    fps = Fraction(m.fps)
    size = working_size(probe(suspect), WORK_W)

    def frame(moved: int) -> np.ndarray | None:
        j = suspect_frame + moved
        if j < 0:
            return None
        reader = read_luma(suspect, suspect_chain(fps), size, start=float(j / fps) or None)
        try:
            return next(reader, None)
        finally:
            reader.close()

    points = film.near(at)
    img, seen = frame(at - film_frame), frame(points - film_frame)
    if img is None or seen is None:
        return None
    H, _ = register(seen, film.points(points))
    if H is None:
        return None
    cells = Cells(m)
    pats = cells.patterns(at // m.seg_frames)
    u = unfilmed(img, H, film, at, pats)
    if u is None:
        return None
    size_ = u.left[0] * u.good / np.maximum(cells.weight * np.maximum(u.gain, 0.1), 1e-6)
    laid = cv2.warpPerspective(img, H, (film.width, film.height), flags=cv2.INTER_LINEAR)
    return laid, (cells.spread(size_) * pats.kept[0]).astype(np.float32)


def mark_given(manifest_path: Path, film: Film, film_frame: int, recipient_id: str) -> np.ndarray | None:
    """The hidden mark one recipient's copy was given at one frame of the film, on the mark's grid (gh, gw),
    in grey levels, to lay beside `mark_read`. It is made from the key and the evidence alone, so it says
    what the copy was given and nothing about any file. None when the job has no such recipient or the
    frame is past its end."""
    code = recipient_code(manifest_path, recipient_id)
    m = Manifest.load(manifest_path)
    seg, pos = divmod(film_frame, m.seg_frames)
    if (
        code is None
        or not 0 <= seg < len(code)
        or (at := _measured_near(film, m.seg_frames, film_frame)) is None
    ):
        return None
    cells = Cells(m)
    tiles = pt.tile_windows(
        cells.gw, cells.gh, int(m.settings.get("tiles_x", 1)), int(m.settings.get("tiles_y", 1))
    )
    gain = float(m.settings.get("alpha", 1.2)) * pt.ramp(
        pos, m.seg_frames, int(m.settings.get("ramp_frames", 3))
    )
    return (
        gain
        * cells.spread(film.room[film.row[at]] / 100.0)
        * cells.keep
        * pt.segment_pattern(m.key, seg, cells.gw, cells.gh)
        * np.tensordot(code[seg].astype(np.float32), tiles, axes=1)
    ).astype(np.float32)


def still_offset(
    suspect: Path,
    s_chain: str,
    ssize,
    n_s: int,
    film: Film,
    m: Manifest,
    log,
    tick: Callable[[float], None],
) -> int:
    """Where a suspect of a still picture starts in the film, found from the job's segment
    patterns alone (no codeword), so a trimmed excerpt still lines up.

    Each candidate start is scored by the sign-free energy of the real patterns it predicts.
    The same search is run with each decoy pattern set, and the best real start is kept only
    if it beats every decoy set's own best start; otherwise the start is taken as 0. So an
    unmarked file gains nothing from the search, and the presence test stays fair.
    """
    n_film, sf, rf = film.track.shape[1], m.seg_frames, int(m.settings.get("ramp_frames", 3))
    if n_s < 3 * sf or n_film - n_s < sf // 2:
        return 0  # too short to place, or no room to be trimmed
    cells = Cells(m)
    points = film.points(int(film.marked[0]))
    pick = set(np.unique(np.linspace(0, n_s - 1, min(120, n_s)).round().astype(int)).tolist())
    size = (film.width, film.height)
    grids: dict[int, np.ndarray] = {}  # suspect frame -> its picture on the grid, in the film's place
    lastH = None
    reader = read_luma(suspect, s_chain, ssize)
    try:
        for j, frame in enumerate(reader):
            tick(1)
            if j not in pick:
                continue
            H, _ = register(frame, points)
            lastH = H if H is not None else lastH
            if lastH is not None:
                warped = cv2.warpPerspective(frame.astype(np.float32), lastH, size, flags=cv2.INTER_LINEAR)
                grids[j] = pt.to_grid(warped, cells.gw, cells.gh)
    finally:
        reader.close()
    if len(grids) < 8:
        return 0
    js = np.array(sorted(grids))
    n_segs = min(math.ceil(n_film / sf), m.n_bits // cells.tiles)
    row = {}  # a segment's first measured frame: the picture never changes, so one stands for all
    for i, f in enumerate(film.frames):
        row.setdefault(int(f) // sf, i)
    # How each kept frame goes with each segment's patterns, per tile, for the few segments the suspect
    # spans at the current offset: a window that slides along the film, so a long one never needs all
    # its segments at once.
    sets = 1 + N_DECOYS - FITTED
    span = (js[-1] - js[0]) // sf + 3
    corr = np.zeros((sets, span, len(js), cells.tiles), np.float32)
    made = -1  # segments 0..made are computed
    per_seg = n_s / max(1, n_segs)  # the compare's share of the ticks, per segment

    def make(seg: int) -> None:
        tick(per_seg)
        corr[:, seg % span] = 0
        if seg not in row:
            return
        pats = cells.patterns(seg)
        whole = film.host_at(row[seg])
        host = whole[:, cells.used]
        room = film.room[row[seg]] / 100.0 * cells.used
        w = np.sqrt(cells.weight[cells.used])
        for b, j in enumerate(js):
            got = pats.measure(grids[int(j)])
            x, y = (host[1 : 1 + FITTED] / w).ravel(), (got[1 : 1 + FITTED, cells.used] / w).ravel()
            left = got - whole * (float(x @ y) / (float(x @ x) + 1e-9))
            noise = float(np.mean((left[1 : 1 + FITTED, cells.used] / w) ** 2)) + 1e-6
            c = cells.folded(np.concatenate([left[:1], left[1 + FITTED :]]) * room)
            corr[:, seg % span, b] = c / np.sqrt(cells.folded(room * room * cells.weight) * noise + 1e-6)

    best = np.full(sets, -np.inf)
    arg = np.zeros(sets, np.int64)
    for off in range(0, n_film - n_s + 1, max(1, sf // 6)):
        mo = js + off
        seg, pos = mo // sf, mo % sf
        ok = (rf <= pos) & (pos < sf - rf) & (seg < n_segs)
        if ok.sum() < 4:
            continue
        while made < seg[ok].max():
            made += 1
            make(made)
        e = np.sum(corr[:, seg[ok] % span, np.flatnonzero(ok)] ** 2, axis=(1, 2)) / ok.sum()
        better = e > best
        best[better], arg[better] = e[better], off
    # A clear margin over every decoy set, so chance alone almost never moves the start.
    if not np.isfinite(best[0]) or best[0] <= STILL_MARGIN * best[1:].max():
        log("  Could not place the still excerpt; assuming it starts at the film's first frame.")
        return 0
    log(f"  Still excerpt placed {arg[0]} frames into the film by its pattern.")
    return int(arg[0])


def frames_to_read(film: Film, mapping: np.ndarray) -> dict[int, int]:
    """Suspect frame -> film frame, for the frames the mark is read from: each measured frame of the
    film that the suspect holds, once in each stretch it is held in."""
    want: dict[int, int] = {}
    last = -1
    for j, mo in enumerate(mapping.tolist()):
        if mo != last and mo in film.row:
            want[j] = mo
        last = mo
    return want


def unnamed_verdict(could_name: bool, presence: float, best_log10: float, n_rec: int) -> str:
    """What a trace that names nobody says. `could_name`: enough was read that a perfect fit
    would have named someone. `presence`: the test that looks at no codeword. `best_log10`: the
    bound of the recipient who fits best. A score a thousand times past chance (over all the
    recipients) shows the job's mark as surely as the presence test does: such a file is too
    damaged to name anyone, not unmarked. Either way nobody is named and nobody is cleared."""
    if not could_name:
        return "not enough evidence"
    if presence >= PRESENT:
        return "no match"
    if best_log10 <= FOUND_LOG10 - math.log10(max(1, n_rec)):
        return "not enough evidence"
    return "mark not found"


# ---------- 4. identity ----------


@dataclass
class Evidence:
    """What a viewer needs to show a trace: plain lists, so it serialises as it is.

    Frames count on the original's clock (`fps`). Segment k holds original frames
    k*seg_frames to (k+1)*seg_frames - 1 and carries one hidden bit per tile.
    """

    fps: str
    seg_frames: int
    n_frames: int  # the original's length
    suspect_frames: int  # the suspect's length, on the original's clock
    time_map: list[list[int]]  # [suspect frame, original frame or -1], one per second of the suspect
    covered: list[int]  # per segment: suspect frames lined up inside it (0: not in the suspect)
    read: list[int]  # per segment: frames the mark was read from
    energy: list[float]  # per segment: sum of its squared soft bits, how much it can say
    agreement: dict[str, list[float]]  # recipient id -> per segment share of their score (strongest rows)
    samples: list[list[int]]  # [suspect frame, original frame] of a few frames that carried the mark well
    exact: bool = False  # byte-for-byte an issued copy: nothing was read, the file itself is the proof
    soft: list[list[float]] = field(default_factory=list)  # per segment, per tile: the bit as read, -1 to 1
    #                                 (above 0 reads as +1 of `recipient_code`; 0: not read). Empty for an exact copy.


@dataclass
class Result:
    verdict: str  # "exact copy", "match", "no match", "mark not found", "not enough evidence"
    usable_bits: int
    total_bits: int
    mapped_frames: int
    speed: float = 1.0
    epsilon: float = 1e-6
    tests: int = 1
    presence: float = 0.0  # how clearly this job's hidden mark is in the file (t, about 0 if not)
    rows: list[dict] = field(default_factory=list)
    accused: list[str] = field(default_factory=list)
    evidence: Evidence | None = None
    # The sound, when the job marked it: "" it did not; else "used" (its bits are in the score),
    # "not found" (read, but its mark is not clearly there: nothing added), "no sound" (the file
    # has none), "not placed" (the picture placed no stretch long enough to read its sound).
    sound: str = ""
    sound_bits: int = 0  # bits read from the sound and scored (0 unless "used")
    sound_bits_total: int = 0  # bits the sound holds over the stretches read
    sound_presence: float = 0.0  # how clearly the job's sound mark is there (t, about 0 if not)


def exact_evidence(m: Manifest) -> Evidence:
    """An issued file, unchanged: every frame is the original's own, one for one."""
    n, sf = m.n_frames, m.seg_frames
    n_segs = math.ceil(n / sf)
    step = max(1, round(float(Fraction(m.fps))))
    mids = [min(n - 1, round((k + 0.5) * n_segs / SAMPLES) * sf + sf // 2) for k in range(SAMPLES)]
    return Evidence(
        m.fps,
        sf,
        n,
        n,
        [[j, j] for j in range(0, n, step)],
        [sf] * (n_segs - 1) + [n - sf * (n_segs - 1)],
        [0] * n_segs,
        [0.0] * n_segs,
        {},
        [[o, o] for o in dict.fromkeys(mids)],
        exact=True,
    )


def exact_result(m: Manifest, r: Recipient, epsilon: float = 1e-6, tests: int = 1) -> Result:
    """The verdict for a file that is byte-for-byte the copy issued to `r`: no mark is read."""
    res = Result(
        "exact copy",
        0,
        m.n_bits,
        0,
        epsilon=epsilon,
        tests=tests,
        accused=[r.name],
        evidence=exact_evidence(m),
    )
    res.rows.append(dict(id=r.id, name=r.name, exact=True))
    return res


def sound_stretches(
    mapping: np.ndarray,
    speed: float,
    fps: float,
    piece_s: float = SOUND_PIECE_S,
    min_s: float = SOUND_MIN_S,
    max_s: float = SOUND_MAX_S,
) -> list[tuple[int, int, int]]:
    """The stretches of the suspect whose sound is read: (first suspect frame, frame past the
    last, the original frame at the first). Each is one unbroken run of the time map (no cut in
    it), at most `piece_s` long and at least `min_s`; at most `max_s` in all, spread evenly over
    the suspect. Chosen from the time map alone: no codeword."""
    runs, j, n = [], 0, len(mapping)
    while j < n:
        if mapping[j] < 0:
            j += 1
            continue
        j0, mo0 = j, int(mapping[j])
        while j < n and mapping[j] >= 0 and abs(mapping[j] - (mo0 + (j - j0) * speed)) <= 2:
            j += 1
        runs.append((j0, j, mo0))
    step, least = max(1, round(piece_s * fps)), round(min_s * fps)
    pieces = []
    for j0, j1, mo0 in runs:
        for a in range(j0, j1, step):
            b = min(j1, a + step)
            if b - a >= least:
                pieces.append((a, b, int(round(mo0 + (a - j0) * speed))))
    most = max(1, int(max_s // piece_s))
    if len(pieces) > most:
        pieces = [pieces[i] for i in np.unique(np.linspace(0, len(pieces) - 1, most).round().astype(int))]
    return pieces


def read_sound_mark(
    m: Manifest,
    suspect: Path,
    film: Film,
    mapping: np.ndarray,
    speed: float,
    log,
    tick: Callable[[float], None],
) -> tuple[str, audio.AudioReading | None, int]:
    """Read the job's sound mark from the suspect where the picture placed it. Returns (what came
    of it, as Result.sound; the reading or None; the bits the stretches read hold)."""
    a = m.sound
    if (
        a["version"] != SOUND_VERSION
        or a["rate"] != SOUND_RATE
        or a["frame"] != audio.FRAME_48K
        or a["bits_per_second"] != audio.BITS_PER_SECOND
    ):
        log("  The job's sound was marked by another version of Underprint; its sound is not read.")
        return "not found", None, 0
    track = probe_sound(suspect)
    if track is None:
        log("  The file has no sound.")
        return "no sound", None, 0
    fps = float(Fraction(m.fps))
    stretches = sound_stretches(mapping, speed, fps)
    if not stretches:
        log("  No stretch of the file is placed long enough to read its sound.")
        return "not placed", None, 0
    seconds = sum(j1 - j0 for j0, j1, _ in stretches) / fps
    log(f"Reading the sound from {len(stretches)} stretches ({seconds:.0f} s)...")
    delay = probe(suspect).av_delay

    def pieces():
        for j0, j1, mo0 in stretches:
            tick(0)  # hears a cancel before each is decoded
            a0, b0 = round((delay + j0 / fps) * SOUND_RATE), round((delay + j1 / fps) * SOUND_RATE)
            late = max(0, -a0)  # the sound starts after the picture
            if b0 > 0:
                at = film.sound_at + mo0 / fps + late / SOUND_RATE * speed
                yield read_sound(suspect, track, a0 + late, b0 - a0 - late), at, speed

    r = audio.read(pieces(), SOUND_RATE, m.key, a["bits"], tick=lambda: tick(1))
    if r.presence < SOUND_PRESENT:
        log(f"  The sound's mark is not clearly there (presence t {r.presence:.1f}): nothing added.")
        return "not found", r, r.covered
    log(f"  {int(r.used.sum())} of the sound's {r.covered} bits read (presence t {r.presence:.1f}).")
    return "used", r, r.covered


def all_bits(key: bytes, rid: str, p: np.ndarray, p_sound: np.ndarray | None) -> np.ndarray:
    """A recipient's codeword over the positions scored: the picture's, then the sound's."""
    x = codeword(key, rid, p)
    return x if p_sound is None else np.concatenate([x, audio.codeword(key, rid, p_sound)])


def detect(
    manifest_path: Path,
    suspect: Path,
    original: Path | None = None,
    epsilon: float = 1e-6,
    tests: int = 1,
    force: bool = False,
    log=print,
    progress: Reporter | None = None,
    cancel: CancelToken | None = None,
    memo: Memo | None = None,
    film: Film | None = None,
) -> Result:
    """`epsilon` is the allowed chance of naming anyone whose copy was not used, for this one
    pre-registered test. `tests` is how many suspect files (or manifests) you will check in total
    under the same budget; epsilon is split between them. `progress` hears the stages (hash,
    align, read, score) and the share of the whole check done; setting `cancel` stops it with
    `Cancelled`. `memo` supplies hashes and activity tracks it already holds.

    The film is not read: the job's evidence is (`film`, when the caller has opened it). A job that has
    none that opens (made by an older version, or lost) is measured first from its original film, or
    from the small copy an older version saved; `forensic.make` does that once and keeps it."""
    if not (0 < epsilon <= 1e-2):
        raise ValueError("epsilon must be in (0, 0.01]")
    if tests < 1:
        raise ValueError("tests must be at least 1")
    memo = memo or Plain()
    meter = Meter(STAGES, progress, cancel)
    meter.at("hash")
    m = Manifest.load(manifest_path)
    if not m.recipients:  # a key file reserved by a render that never finished (embed.publish)
        raise DamagedKeyFile("it names nobody: the render that wrote it did not finish.", Path(manifest_path))
    tick = meter.counter("hash", Path(suspect).stat().st_size)
    fps = Fraction(m.fps)
    key = m.key
    n_rec = len(m.recipients)

    h = memo.sha256(suspect, tick)
    same = [r for r in m.recipients if r.sha256 == h]
    if len(same) == 1:
        meter.finish()
        return exact_result(m, same[0], epsilon, tests)
    if same:  # identical issued files (older jobs): the hash cannot tell them apart
        log(f"Note: the file is identical to {len(same)} issued copies; reading the hidden mark instead.")

    if film is None:
        film = forensic.find(manifest_path, m, original, force, log, cancel)
    log("Lining up time...")
    s_chain = suspect_chain(fps)
    s_info = probe(suspect)
    ssize = working_size(s_info, WORK_W)
    tick = meter.counter("align", s_info.duration * float(fps), 0, 0.7)
    otrack, strack = film.track, memo.track(suspect, s_chain, tick)
    # The time map depends on the two tracks only: another job of the same film, read in the same
    # search, takes it from here.
    maps = getattr(memo, "alignments", None)
    film_key = (h, m.source_sha256, s_chain, m.chain, hashlib.sha256(otrack.tobytes()).hexdigest())
    if maps is not None and film_key in maps:
        mapping, speed = maps[film_key]
    else:
        twice: list = []
        mapping, speed = align(
            otrack, strack, float(fps), meter.counter("align", 1.0, 0.7, 1.0), ambiguous=twice
        )
        if twice and (speed != 1.0 or (mapping >= 0).sum() < 0.5 * len(mapping)):
            # The motion fits the film at more than one moment (a short clip with a cut or two in
            # it, a film that repeats), and what it settled alone is little or at another speed:
            # ask the pictures. Chosen without looking at any codeword.
            fit = picture_fit(suspect, s_chain, ssize, film, float(fps))
            by_picture, sp = align(otrack, strack, float(fps), lambda f: check(cancel), confirm=fit)
            if (by_picture >= 0).sum() > (mapping >= 0).sum() or (
                sp == 1.0 != speed and (by_picture >= 0).any()
            ):
                mapping, speed = by_picture, sp
                log(
                    f"  The motion fits the film at more than one moment; placed by its picture "
                    f"({int((mapping >= 0).sum())} frames)."
                )
        if maps is not None:
            maps[film_key] = (mapping, speed)
    if (mapping >= 0).sum() == 0 and strack.shape[1] <= otrack.shape[1] + float(fps):
        # Nothing moves enough to line up by activity (a still, a title card): assume the
        # suspect starts where the original starts. Chosen without looking at any codeword,
        # so the bound still holds; if the guess is wrong the evidence is just weak.
        log("  No motion to line up on; placing the still by the job's patterns...")
        off = still_offset(
            suspect,
            s_chain,
            ssize,
            strack.shape[1],
            film,
            m,
            log,
            meter.counter("align", 2 * strack.shape[1]),
        )  # reading it, then comparing
        mapping, speed = np.arange(strack.shape[1], dtype=np.int64) + off, 1.0
        mapping[mapping >= otrack.shape[1]] = -1
    mapped = int((mapping >= 0).sum())
    log(f"  {mapped} of {len(mapping)} suspect frames matched to the original (speed x{speed:.3f})")

    sf = m.seg_frames
    n_tiles = int(m.settings.get("tiles_x", 1)) * int(m.settings.get("tiles_y", 1))
    n_segs = m.n_bits // n_tiles
    want = frames_to_read(film, mapping)
    sets = 1 + N_DECOYS - FITTED
    stats: dict[int, SegStats] = {}
    log(f"Reading the mark from {len(want)} frames...")

    last = None  # (H, suspect frame, original frame) of the last registration
    done = 0
    samples: dict[
        int, tuple[float, int, int]
    ] = {}  # sixth of the suspect -> (strength, frame, original frame)
    reads_sound = m.sound is not None
    tick = meter.counter(
        "read", len(mapping) + READ_COST * len(want), 0, 1 - SOUND_SHARE if reads_sound else 1
    )
    # A frame's registration depends on the two pictures only: another job of the same film, read in
    # the same search, takes it from here instead of registering again.
    known = getattr(memo, "registrations", None)
    known = known.setdefault((*film_key, ssize), {}) if known is not None else {}
    batch: list = []  # consecutive wanted frames of one segment: (j, mo, suspect)
    pending: deque = deque()  # (segment, its frames, their results), in the suspect's order

    def send() -> None:
        if batch:
            seg = batch[0][1] // sf
            work = [
                (j, mo, s, known.get((j, mo)), (j, mo) not in known and film.points(mo) is not None)
                for j, mo, s in batch
            ]
            pending.append((seg, list(batch), reader.submit(seg, work)))
            batch.clear()

    ready: deque = deque()  # (suspect frame, original frame, segment, its evidence or its future), in order

    def settle() -> None:
        """The oldest batch's registrations, decided in order; its evidence queued for `take`."""
        nonlocal last
        seg, frames, fut = pending.popleft()
        for (j, mo, s_frame), (own, H, ev) in zip(frames, fut.result()):
            if film.points(mo) is not None:
                known[(j, mo)] = own
            if H is None and last is not None and reader.carries(last[1:], (j, mo)):
                H = last[0]
                ev = reader.submit(seg, [(j, mo, s_frame, H, False)])  # its evidence with the one reused
            if H is None:
                continue
            if own is not None:
                last = (own, j, mo)
            ready.append((j, mo, seg, ev))
        while len(ready) > 6 * reader.depth:
            take()

    def take() -> None:
        """The oldest frame's evidence, added in the suspect's order."""
        j, mo, seg, ev = ready.popleft()
        if isinstance(ev, Future):
            ev = ev.result()[0][2]
        if ev is None:
            return
        st = stats.setdefault(seg, SegStats(np.zeros((sets, n_tiles)), np.zeros((sets, n_tiles))))
        st.c += ev[0]
        st.d += ev[1]
        st.frames += 1
        strength = float(np.sum(ev[0][0] ** 2 / np.maximum(ev[1][0], 1e-9)))
        b = j * SAMPLES // len(mapping)
        if strength > samples.get(b, (-1.0,))[0]:
            samples[b] = (strength, j, mo)

    reader = _SegmentReader(m, film, speed)
    s_iter = None
    try:
        s_iter = read_luma(suspect, s_chain, ssize)
        for j, s_frame in enumerate(s_iter):
            tick(1)
            if j not in want:
                continue
            tick(READ_COST)
            done += 1
            if done % 500 == 0:
                log(f"  {done} of {len(want)} frames")
            mo = want[j]
            if batch and batch[0][1] // sf != mo // sf:
                send()
            batch.append((j, mo, s_frame.copy()))
            while len(pending) > reader.depth:
                settle()
        send()
        while pending:
            settle()
        while ready:
            take()
    finally:  # on cancel too: no ffmpeg or thread is left running
        reader.close()
        if s_iter is not None:
            s_iter.close()

    sound, sound_reading, sound_total = "", None, 0
    if reads_sound:
        stretches = len(sound_stretches(mapping, speed, float(fps)))
        sound, sound_reading, sound_total = read_sound_mark(
            m,
            suspect,
            film,
            mapping,
            speed,
            log,
            meter.counter("read", max(1, stretches), 1 - SOUND_SHARE, 1),
        )

    meter.at("score")
    zall = np.zeros((sets, m.n_bits), np.float64)
    for seg, st in stats.items():
        ok = st.d > 1e-9
        zz = np.zeros_like(st.c)
        zz[ok] = st.c[ok] / np.sqrt(st.d[ok])
        zall[:, seg * n_tiles : (seg + 1) * n_tiles] = zz
    z = zall[0]
    used = np.flatnonzero(z != 0)
    # Is the mark there at all? Compare the real pattern's evidence energy with decoy patterns'
    # on the same bits (paired). Uses no codeword, so it says nothing about who.
    presence = 0.0
    if used.size >= 8:
        diff = zall[0, used] ** 2 - np.mean(zall[1:, used] ** 2, axis=0)
        presence = float(np.mean(diff) / (np.std(diff, ddof=1) / math.sqrt(used.size) + 1e-12))
    kappa = max(float(np.median(np.abs(z[used]))) if used.size else 1.0, 1e-3)
    y = np.tanh(z / kappa)  # fixed before any codeword is looked at

    p = biases(key, m.n_bits, m.settings.get("tardos_cutoff", 0.05))
    # The sound's bits are further positions of the same code, with their own keyed biases and
    # codewords and their own soft-bit scale, fixed (like the picture's) before any codeword is
    # looked at; they are added only when the sound's presence test passed. So a non-holder's
    # codeword is as independent of them as of the picture's, and the bound below still holds.
    p_sound = y_sound = None
    if sound == "used":
        y_sound = audio.soft(sound_reading.z)
        p_sound = audio.biases(key, len(y_sound))
    y_all = y if y_sound is None else np.concatenate([y, y_sound])
    p_all = p if p_sound is None else np.concatenate([p, p_sound])
    # Accuse when P(any innocent among n_rec, over all `tests`) <= epsilon, compared in log10.
    bar = math.log10(epsilon) - math.log10(n_rec) - math.log10(tests)
    res = Result(
        "no match",
        int(used.size),
        m.n_bits,
        mapped,
        speed,
        epsilon,
        tests,
        presence,
        sound=sound,
        sound_bits=int(np.sum(y_sound != 0)) if y_sound is not None else 0,
        sound_bits_total=sound_total,
        sound_presence=float(sound_reading.presence) if sound_reading is not None else 0.0,
    )
    for r in m.recipients:
        x = all_bits(key, r.id, p, p_sound)
        sc = score(y_all, x, p_all)
        lb = log10_false_alarm_bound(sc, y_all, p_all)
        agree = float(np.mean((y[used] > 0) == x[used])) if used.size else 0.0
        zsc = sc / (np.sqrt(np.sum(y_all * y_all)) + 1e-12)
        lb, zsc = float(lb), float(zsc)
        guilty = bool(lb <= bar)
        row = dict(
            id=r.id,
            name=r.name,
            score=sc,
            z=zsc,
            bit_agreement=agree,
            log10_false_alarm_bound=lb,
            accused=guilty,
        )
        if y_sound is not None:
            xs, read = x[len(y) :], y_sound != 0
            row["sound_score"] = score(y_sound, xs, p_sound)
            row["sound_agreement"] = float(np.mean((y_sound[read] > 0) == xs[read])) if read.any() else 0.0
        res.rows.append(row)
        if guilty:
            res.accused.append(r.name)
    res.rows.sort(key=lambda d: -d["score"])
    step = max(1, round(float(fps)))
    covered = np.bincount(mapping[mapping >= 0] // sf, minlength=n_segs)[:n_segs]
    res.evidence = Evidence(
        m.fps,
        sf,
        m.n_frames,
        len(mapping),
        [[j, int(mapping[j])] for j in range(0, len(mapping), step)],
        covered.tolist(),
        [stats[k].frames if k in stats else 0 for k in range(n_segs)],
        (y * y).reshape(n_segs, n_tiles).sum(1).tolist(),
        {
            r["id"]: score_parts(y, codeword(key, r["id"], p), p).reshape(n_segs, n_tiles).sum(1).tolist()
            for r in res.rows[:TRACKS]
        },
        [[j, mo] for _, j, mo in sorted(samples.values(), key=lambda t: t[1])],
        soft=_soft_bits(y).reshape(n_segs, n_tiles).tolist(),
    )
    best = y_all > 0  # the codeword that would fit this evidence perfectly
    if res.accused:
        res.verdict = "match"
    else:
        res.verdict = unnamed_verdict(
            log10_false_alarm_bound(score(y_all, best, p_all), y_all, p_all) <= bar,
            max(presence, res.sound_presence if sound == "used" else 0.0),
            min((r["log10_false_alarm_bound"] for r in res.rows), default=0.0),
            n_rec,
        )
    meter.finish()
    return res
