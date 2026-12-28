"""Films made of pictures at hand: a job's key file in memory, and its evidence measured by the real
`forensic.measure` from arrays instead of a file. No ffmpeg."""

from fractions import Fraction
from unittest import mock

import cv2
import numpy as np

from underprint import forensic
from underprint import pattern as pt
from underprint.embed import Manifest, Recipient
from underprint.video import Info

KEY = bytes(range(32))


def job(n_frames: int = 24, *, size=(640, 360), seg=24, tiles=1, exclude=(), key=KEY, **more) -> Manifest:
    segs = -(-n_frames // seg)
    return Manifest(
        2,
        "j",
        key.hex(),
        "film.mp4",
        "0" * 64,
        *size,
        "24/1",
        n_frames,
        seg,
        segs * tiles * tiles,
        list(exclude),
        {"tiles_x": tiles, "tiles_y": tiles, "ramp_frames": 3, **more},
        [Recipient("r001", "Name One", "j_r001.mp4", "1" * 64)],
        chain="fps=24/1",
    )


def measured(m: Manifest, pictures) -> forensic.Film:
    """The evidence of a film whose frames are `pictures` (uint8, all of one size)."""
    pictures = list(pictures)
    h, w = pictures[0].shape
    info = Info(w, h, Fraction(24), len(pictures) / 24, False, None, False, {})
    with (
        mock.patch.object(forensic, "probe", lambda p: info),
        mock.patch.object(forensic, "working_size", lambda i, most: (w, h)),
        mock.patch.object(forensic, "read_luma", lambda p, chain, size: (f for f in pictures)),
    ):
        return forensic.measure(m, "film.mp4", m.chain)


def scene(seed=4, size=(640, 360)) -> np.ndarray:
    """A picture with detail at every scale, as a film frame has (float32, 30 to 225)."""
    rng = np.random.default_rng(seed)
    w, h = size
    img = np.zeros((h, w), np.float32)
    for s in (4, 12, 40):
        small = rng.standard_normal((h // s + 1, w // s + 1)).astype(np.float32)
        img += cv2.resize(small, (w, h), interpolation=cv2.INTER_CUBIC) * (s**0.5)
    return np.clip(128 + 9 * img, 30, 225).astype(np.float32)


def as_film(img: np.ndarray) -> np.ndarray:
    return np.clip(np.rint(img), 0, 255).astype(np.uint8)


def marked(orig: np.ndarray, m: Manifest, seg: int = 0, strength: float = 1.5) -> np.ndarray:
    """The picture with a segment's mark in it, as a copy whose bits are all +1 carries it."""
    gw, gh = pt.grid_size(m.width, m.height)
    pat = pt.segment_pattern(m.key, seg, gw, gh)
    laid = pt.visibility_mask(pt.to_grid(orig, gw, gh)) * pat
    return orig + strength * cv2.resize(laid, orig.shape[::-1], interpolation=cv2.INTER_CUBIC)
