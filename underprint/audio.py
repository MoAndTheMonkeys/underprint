"""The audio mark: a keyed noise carrier hidden under the programme, read with the key alone.

Marking. The sound is cut into short overlapping frames (about 43 ms, half overlapping) and
each frame into bands about 23 Hz wide. In 0.5 to 4 kHz every cell gets a keyed carrier of unit
size and random phase, scaled to sit LEVEL_DB under the programme's own level in that cell (the
programme's magnitude, smoothed over 5 bands). So silence carries nothing and a loud cell
carries more. The carrier's sign is the recipient's bit: 8 bits a second, a bit every 125 ms. The
same carrier and sign go into left, right and centre, each shaped by its own channel.

Reading needs the key alone, no original. The picture says to a few hundredths of a second where in
the film the suspect's sound is. Each cell is divided by the level around it (so the programme counts as
noise of about unit size, and the mark, which was sized by that level, stands evenly in it), and what is
left is correlated with the carrier at every offset near that place: the offset, and the slow drift of a
recorder's clock, are where the bits' energy is greatest. The same search is done for decoy carriers
that were never embedded: the presence says how far the real carrier's best energy is above theirs.

The bits are positions of the job's Tardos code with their own keyed biases and codewords
(labels "audio/bias" and "audio/code"), so they can be scored with the picture's bits in one
score and one bound (`keys.score`, `keys.log10_false_alarm_bound`).
"""

from __future__ import annotations

import math
import os
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from fractions import Fraction
from functools import lru_cache

import numpy as np
from scipy.signal import get_window, resample_poly, stft

from .keys import uniform

BITS_PER_SECOND = 8
BAND = (500.0, 4000.0)  # Hz, where the carrier lives
LEVEL_DB = -25.0  # carrier level under the programme, per cell
FRAME_48K = 2048  # frame length at 48 kHz (scaled with the rate)
N_DECOYS = 8
CUTOFF = 0.05  # Tardos bias cut-off, as the picture's default
TRUE_PEAK_CEILING_DB = -1.0  # marking never lifts the true peak above this (or above the original's)
CHUNK = 256  # frames per keyed draw of the carrier


# ---------- keyed draws ----------


def biases(key: bytes, n_bits: int, cutoff: float = CUTOFF) -> np.ndarray:
    """Tardos bias per audio bit, arcsine distributed on [cutoff, 1 - cutoff]. Prefix-stable."""
    t = np.arcsin(np.sqrt(cutoff))
    return np.sin(t + uniform(key, n_bits, "audio", "bias") * (np.pi / 2 - 2 * t)) ** 2


def codeword(key: bytes, recipient_id: str, p: np.ndarray) -> np.ndarray:
    """A recipient's audio codeword: bit i is True with probability p[i]."""
    return uniform(key, len(p), "audio", "code", recipient_id) < p


def carrier_chips(key: bytes, which: object, n_bins: int, n_frames: int, first: int = 0) -> np.ndarray:
    """Unit complex chips (bins, frames) of the real carrier (`which` = "mark") or decoy i, for
    frames `first` to `first + n_frames - 1` of the sound. Drawn in chunks of CHUNK frames, so a
    longer draw starts with the shorter one, and any stretch of frames is the same wherever it is drawn."""
    out = np.empty((n_bins, n_frames), np.complex128)
    if n_frames <= 0:
        return out
    for c in range(first // CHUNK, (first + n_frames - 1) // CHUNK + 1):
        lo, hi = max(first, c * CHUNK), min(first + n_frames, (c + 1) * CHUNK)
        u = uniform(key, n_bins * CHUNK, "audio", "carrier", which, c).reshape(CHUNK, n_bins).T
        out[:, lo - first : hi - first] = np.exp(2j * np.pi * u[:, lo - c * CHUNK : hi - c * CHUNK])
    return out


# ---------- frames ----------


def n_bits(n_samples: int, rate: int) -> int:
    """Audio bits a sound of n_samples carries: one per 125 ms begun and completed."""
    return int(n_samples * BITS_PER_SECOND // rate)


def _frame(rate: int) -> tuple[int, int]:
    n = 2 * max(64, round(FRAME_48K * rate / 48000 / 2))
    return n, n // 2


def hop(rate: int) -> int:
    """Samples between frames: frame k is centred on sample k * hop(rate) of the sound."""
    return _frame(rate)[1]


def _window(n: int) -> np.ndarray:
    return get_window("hann", n)  # periodic, as scipy's stft takes it


def _frames_at(x: np.ndarray, x0: int, rate: int, k0: int, k1: int) -> np.ndarray:
    """Frames k0 to k1 - 1 of a sound's STFT (bins, frames), numbered over the whole sound, from
    `x` (1-D), which holds its samples x0 to x0 + len(x) - 1; samples it does not hold count as
    silence. The same numbers as `_stft` of the whole sound, so a stretch is framed as the whole is."""
    n, hp = _frame(rate)
    m = max(0, k1 - k0)
    a = k0 * hp - hp  # first sample of frame k0 (a frame is two hops)
    seg = np.zeros((m + 1) * hp)
    s0, s1 = max(a, x0), min(a + len(seg), x0 + len(x))
    if s1 > s0:
        seg[s0 - a : s1 - a] = x[s0 - x0 : s1 - x0]
    halves = seg.reshape(m + 1, hp)
    w = _window(n)
    return np.fft.rfft(np.concatenate([halves[:-1], halves[1:]], 1) * w, axis=1).T / w.sum()


def _samples_at(X: np.ndarray, k0: int, rate: int, a: int, b: int) -> np.ndarray:
    """Samples a to b - 1 of the inverse STFT of frames X (bins, frames) numbered from k0, as
    scipy's `istft` of the whole sound (Hann window, boundary on) gives them; X must hold every frame that reaches those samples
    (k0 <= a // hop, k0 + frames >= (b - 1) // hop + 2)."""
    n, hp = _frame(rate)
    m = X.shape[1]
    w = _window(n)
    Y = np.fft.irfft(X, n, axis=0).T * (w.sum() * w)
    buf = np.zeros((m + 1) * hp)
    buf[: m * hp] += Y[:, :hp].ravel()
    buf[hp:] += Y[:, hp:].ravel()
    origin = k0 * hp - hp
    norm = w[hp:] ** 2 + w[:hp] ** 2  # the two frames over each sample, by its place in the hop
    return buf[a - origin : b - origin] / norm[np.arange(a, b) % hp]


def _stft(x: np.ndarray, rate: int) -> tuple[np.ndarray, np.ndarray]:
    n, hop = _frame(rate)
    f, _, X = stft(x, rate, "hann", n, n - hop, boundary="zeros", padded=True)
    return f, X


def _band(f: np.ndarray) -> slice:
    idx = np.flatnonzero((f >= BAND[0]) & (f <= BAND[1]))
    return slice(int(idx[0]), int(idx[-1]) + 1)


def frame_bits(n_frames: int, rate: int, first: int = 0) -> np.ndarray:
    """The bit each frame carries (frame k is centred on sample k * hop), for frames `first` on."""
    _, hp = _frame(rate)
    return ((first + np.arange(n_frames)) * hp * BITS_PER_SECOND) // rate


def _box(a: np.ndarray, size: int, axis: int) -> np.ndarray:
    """Mean over `size` neighbours along `axis` (centred, zeros beyond the ends), as plain sums:
    a stretch of silence stays exactly 0, and a stretch gives the numbers the whole sound gives."""
    h = size // 2
    pad = [(0, 0)] * a.ndim
    pad[axis] = (h, h)
    p = np.pad(a, pad)
    n = a.shape[axis]
    cut = [slice(None)] * a.ndim
    out = np.zeros(a.shape)
    for i in range(size):
        cut[axis] = slice(i, i + n)
        out += p[tuple(cut)]
    return out / size


def _shape(X: np.ndarray) -> np.ndarray:
    """The carrier's size per cell: the programme's magnitude smoothed over 5 bands, and over
    3 frames only where that is smaller (no mark before an onset, none in silence)."""
    bands = _box(np.abs(X), 5, 0)
    return np.minimum(_box(bands, 3, 1), bands)


def _band_shape(X: np.ndarray, band: slice) -> np.ndarray:
    """`_shape(X)[band]`, worked out on the band and its two neighbours either side only (the
    smoothing reaches no further), with frames 0 and -1 of X used only as neighbours."""
    lo, hi = band.start - 2, band.stop + 2
    return _shape(X[lo:hi])[2:-2, 1:-1]


def _marked_channels(n_channels: int) -> list[int]:
    """Left, right and centre: mono 0; stereo 0, 1; 5.1 and wider 0, 1, 2 (FL, FR, FC)."""
    return list(range(min(n_channels, 3)))


# ---------- marking ----------


def _true_peak(x: np.ndarray) -> float:
    """Peak of the 4x oversampled signal (the true-peak meter's idea), linear."""
    if x.size == 0:
        return 0.0
    return float(np.abs(resample_poly(x, 4, 1, axis=0)).max())


def mark(samples: np.ndarray, rate: int, key: bytes, bits: np.ndarray) -> np.ndarray:
    """The sound with a recipient's bits hidden in it: same shape, dtype and sample count.

    `samples` is (n,) or (n, channels), floats in [-1, 1]; `bits` the recipient's audio codeword
    (True = 1), one per 125 ms from the start (frames past its end carry nothing). The same as
    marking it a stretch at a time with `Marker`."""
    x = np.asarray(samples)
    two = x.reshape(len(x), 1 if x.ndim == 1 else x.shape[1])
    m = Marker(rate, key, two.shape[1], chunk=max(len(two), 1))
    parts = [st.signed(bits) for st in (*m.push(two), *m.close())]
    out = np.concatenate(parts) if parts else np.zeros((0, two.shape[1]))
    return out.reshape(x.shape).astype(x.dtype, copy=False)


MARK_CHUNK = 1 << 20  # samples a stretch of a film's sound is marked by (about 22 s at 48 kHz)
GUARD_MARGIN = 4096  # samples either side a stretch's true-peak guard looks at


@lru_cache(maxsize=4)
def _peak_gain(up: int = 4) -> float:
    """How far the true-peak meter's oversampling can lift a signal over its largest sample: the
    largest sum of |taps| of a phase of its filter. |up(v)| <= this * max|v| for any v, and
    up(x + v) <= up(x) + up(v) sample by sample."""
    d = np.zeros(401)
    d[200] = 1.0
    h = resample_poly(d, up, 1)
    return float(max(np.sum(np.abs(h[i::up])) for i in range(up)))


class Stretch:
    """One stretch of a film's sound with the per-film work of marking it done: the carrier of
    each marked channel split into the part the even bits carry (A) and the part the odd bits
    carry (B), and which bit each sample's parts belong to. A recipient's mark is a sign per bit:
    `signed`. The parts of two bits of the same parity never overlap (a bit lasts 125 ms, a frame
    43 ms), so this is exactly the inverse STFT of the signed carrier."""

    def __init__(
        self,
        x: np.ndarray,
        a: int,
        b: int,
        ga: int,
        A: np.ndarray,
        B: np.ndarray,
        be: np.ndarray,
        bo: np.ndarray,
        rate: int,
        risky: bool,
    ):
        self.x, self.a, self.b, self.ga = x, a, b, ga  # x: samples ga.. of all channels
        self.A, self.B, self.be, self.bo, self.rate, self.risky = A, B, be, bo, rate, risky

    def __len__(self) -> int:
        return self.b - self.a

    def signed(self, bits: np.ndarray) -> np.ndarray:
        """Samples a to b - 1 of the sound with `bits` hidden in them (n, channels), float64."""
        bits = np.asarray(bits, bool)
        sign = np.concatenate([np.where(bits, 1.0, -1.0), [0.0]])  # past the code's end: nothing

        def at(idx: np.ndarray) -> np.ndarray:
            return sign[np.where((idx >= 0) & (idx < len(bits)), idx, len(bits))]

        nm = self.A.shape[1]
        c0, c1 = self.a - self.ga, self.b - self.ga
        if self.risky:
            wm = at(self.be)[:, None] * self.A + at(self.bo)[:, None] * self.B
            wm = _guard_peaks(self.x[:, :nm], wm, self.rate)[c0:c1]
        else:
            wm = at(self.be[c0:c1])[:, None] * self.A[c0:c1] + at(self.bo[c0:c1])[:, None] * self.B[c0:c1]
        out = self.x[c0:c1].astype(np.float64)
        out[:, :nm] += wm
        return out


class Marker:
    """Marks a film's sound as it is decoded: `push` it the samples (n, channels) as they come,
    `close` it at the end; each gives the stretches now ready, in order, each `signed` for every
    recipient. The per-film work (the programme's STFT, the carrier and its shaping, the inverse
    STFT) is done once per stretch, whatever the number of recipients. Only the samples a stretch
    needs are held."""

    def __init__(self, rate: int, key: bytes, channels: int, chunk: int = MARK_CHUNK):
        n, hp = _frame(rate)
        self.rate, self.key, self.channels, self.hp = rate, key, channels, hp
        self.chunk = max(hp, chunk // hp * hp)
        self.reach = GUARD_MARGIN + 4 * hp  # samples past a stretch its work looks at
        self.buf, self.buf0, self.done = np.zeros((0, channels)), 0, 0
        self.marked = _marked_channels(channels)

    def push(self, x: np.ndarray) -> list[Stretch]:
        x = np.asarray(x, np.float64).reshape(-1, self.channels)
        self.buf = np.concatenate([self.buf, x]) if len(self.buf) else x
        out = []
        while self.buf0 + len(self.buf) >= self.done + self.chunk + self.reach:
            out.append(self._stretch(self.done, self.done + self.chunk, None))
        return out

    def close(self) -> list[Stretch]:
        end = self.buf0 + len(self.buf)
        out = []
        while self.done < end:
            out.append(self._stretch(self.done, min(end, self.done + self.chunk), end))
        return out

    def _stretch(self, a: int, b: int, end: int | None) -> Stretch:
        rate, hp = self.rate, self.hp
        ga = max(0, a - GUARD_MARGIN)
        gb = b + GUARD_MARGIN if end is None else min(end, b + GUARD_MARGIN)
        x = self.buf[ga - self.buf0 : gb - self.buf0]
        ka, kb = ga // hp, (gb - 1) // hp + 2  # every frame reaching samples ga..gb-1
        fb = ((ka + np.arange(kb - ka)) * hp * BITS_PER_SECOND) // rate
        A = np.zeros((gb - ga, len(self.marked)))
        B = np.zeros_like(A)
        for i, ch in enumerate(self.marked):
            X = _frames_at(self.buf[:, ch], self.buf0, rate, ka - 1, kb + 1)
            f = np.fft.rfftfreq(_frame(rate)[0], 1 / rate)
            band = _band(f)
            P = (
                10 ** (LEVEL_DB / 20)
                * _band_shape(X, band)
                * carrier_chips(self.key, "mark", band.stop - band.start, kb - ka, ka)
            )
            for parity, out in ((0, A), (1, B)):
                full = np.zeros((X.shape[0], kb - ka), np.complex128)
                full[band] = P * (fb % 2 == parity)[None, :]
                out[:, i] = _samples_at(full, ka, rate, ga, gb)
        t = np.arange(ga, gb)
        core = (t * BITS_PER_SECOND) // rate
        first_half = (t * BITS_PER_SECOND) % rate < rate / 2
        near = np.where(first_half, core - 1, core + 1)
        even = core % 2 == 0
        be, bo = np.where(even, core, near), np.where(even, near, core)
        # The guard (`_guard_peaks`) can only act where the programme's true peak plus the most the
        # mark can add to it, whatever its signs, passes the ceiling: elsewhere it is not run.
        tp = _true_peak(x[:, self.marked])
        ceiling = max(10 ** (TRUE_PEAK_CEILING_DB / 20), tp)
        most = float(np.max(np.abs(A) + np.abs(B))) if len(x) else 0.0
        st = Stretch(x, a, b, ga, A, B, be, bo, rate, tp + _peak_gain() * most > ceiling)
        self.done = b
        keep = max(0, b - self.reach - hp) - self.buf0  # what the next stretch still looks at
        if keep > 0:
            self.buf, self.buf0 = self.buf[keep:], self.buf0 + keep
        return st


def _smooth_gain(gain: np.ndarray, block: int, n: int) -> np.ndarray:
    """Per-sample gain from per-block gains, smoothed over a block (no click where it changes);
    the ends hold their block's gain, so a stretch's edges are not faded."""
    k = np.hanning(block) / np.hanning(block).sum()
    g = np.pad(np.repeat(gain, block)[:n], block, mode="edge")
    return np.convolve(g, k, "same")[block : block + n]


def _guard_peaks(x: np.ndarray, wm: np.ndarray, rate: int, block: int = 512) -> np.ndarray:
    """Silence the mark where it would lift the true peak above max(-1 dBTP, the original's)."""
    ceiling = max(10 ** (TRUE_PEAK_CEILING_DB / 20), _true_peak(x))
    n = len(x)
    nb = -(-n // block)
    gain = np.ones(nb)
    for _ in range(4):
        g = _smooth_gain(gain, block, n)
        y = x + wm * g[:, None]
        over = np.abs(resample_poly(y, 4, 1, axis=0)).max(1) > ceiling
        if not over.any():
            return wm * g[:, None]
        hit = np.unique(np.flatnonzero(over) // 4 // block)
        for d in (-1, 0, 1):
            gain[np.clip(hit + d, 0, nb - 1)] = 0.0
    return wm * _smooth_gain(gain, block, n)[:, None]


# ---------- reading ----------


@dataclass
class AudioReading:
    """Per audio bit: z, about N(0, 1) when the bit carries no mark (0 = not read; + means bit 1).
    `decoy_z` holds the same for the decoy carriers; `presence` is how far the real
    carrier stands out of them (about 0 when no audio mark of this key is there)."""

    z: np.ndarray
    decoy_z: np.ndarray
    presence: float
    covered: int  # bits the stretches read hold
    offsets: list[float] = field(default_factory=list)  # per stretch: how far from its place it was found, s
    drifts: list[float] = field(default_factory=list)  # and how much its clock ran away, s per s

    @property
    def used(self) -> np.ndarray:
        return self.z != 0


def soft(z: np.ndarray) -> np.ndarray:
    """Soft bits in [-1, 1] as the picture's: tanh(z / kappa), kappa the median |z| of read bits."""
    used = z != 0
    kappa = max(float(np.median(np.abs(z[used]))) if used.any() else 1.0, 1e-3)
    return np.tanh(z / kappa)


SEARCH_S = 0.06  # how far either side of its place the sound is looked for
COARSE_S = 0.004  # frames are taken again at every such step; between two, the phase says where
DRIFT = np.arange(-40, 41) * 5e-6  # how much faster or slower a recorder's clock may run
SPEEDS_NEAR = {1.04: (1.04, 25 / 24), 0.962: (1 / 1.04, 24 / 25)}  # a speed-up of about that is one of these
BLOCK_BITS = 8  # 1 s: within it a clock's drift is too little to matter


def _whitened(x: np.ndarray, x0: int, rate: int, k0: int, k1: int, band: slice) -> np.ndarray:
    """Frames k0 to k1 - 1 of the sound's band, each cell over the level around it, held to CLIP of it."""
    X = _frames_at(x, x0, rate, k0, k1)[band]
    size = np.abs(X)
    level = _box(size, 5, 0)
    heard = level > 1e-7
    held = np.minimum(size, 2.5 * level) / np.where(heard, level, 1)
    return np.where(heard, X / np.maximum(size, 1e-12) * held, 0)


def _best_bits(chips: np.ndarray, frames: list, starts: np.ndarray, rate: int):
    """One carrier's z per bit where it stands out most: (z, offset s, drift s/s, energy a bit). `frames`: the whitened
    frames at each coarse step; `starts`: where each bit's frames begin."""
    n, _ = _frame(rate)
    up = 2 * n  # half-sample steps
    lag = np.arange(-round(COARSE_S / 2 * rate * 2), round(COARSE_S / 2 * rate * 2))  # half samples
    zs = []
    for W in frames:
        S = np.add.reduceat(np.conj(chips) * W, starts, axis=1)
        power = np.add.reduceat(np.sum(np.abs(W) ** 2, 0), starts) / 2
        full = np.zeros((up // 2 + 1, S.shape[1]), np.complex64)
        full[_band(np.fft.rfftfreq(n, 1 / rate))] = S
        turned = np.fft.irfft(full, up, axis=0) * up / 2  # the sum at every offset
        # A stretch that starts later than this step says has its frames that much earlier in it.
        zs.append((turned[-lag % up] / np.sqrt(power + 1e-9)).astype(np.float32))
    z = np.concatenate(zs)  # (offsets, bits), offsets half a sample apart over the whole search
    blocks = np.arange(z.shape[1]) // BLOCK_BITS
    energy = np.add.reduceat(z**2, np.flatnonzero(np.r_[True, np.diff(blocks) > 0]), axis=1)
    middle = (np.arange(energy.shape[1]) - (energy.shape[1] - 1) / 2) * BLOCK_BITS / BITS_PER_SECOND  # s
    best = (-1.0, 0, 0.0)
    for drift in DRIFT if energy.shape[1] > 1 else (0.0,):
        moved = np.round(drift * middle * rate * 2).astype(int)
        total = sum(np.roll(energy[:, b], -int(mv)) for b, mv in enumerate(moved))
        i = int(np.argmax(total))
        if total[i] > best[0]:
            best = (float(total[i]), i, float(drift))
    # Then finer around it, each bit at its own place on the line.
    _, i, drift = best
    each = (np.arange(z.shape[1]) - (z.shape[1] - 1) / 2) / BITS_PER_SECOND
    fine = (-1.0, i, drift, z[i])
    for d in drift + np.arange(-6, 7) * 5e-7 if len(blocks) > BLOCK_BITS else (0.0,):
        for near in range(i - 6, i + 7):
            at = np.clip(near + np.round(d * each * rate * 2).astype(int), 0, len(z) - 1)
            got = z[at, np.arange(z.shape[1])]
            if (e := float(np.mean(got**2))) > fine[0]:
                fine = (e, near, float(d), got)
    e, i, drift, got = fine
    # The offset of row 0: the first coarse step, less half a step.
    return got, i / (2 * rate) - SEARCH_S - COARSE_S / 2, drift, e


SPREAD = 1.3  # the best of a search over a carrier never embedded varies by this / sqrt(bits), any sound


def _stands_out(energy: list[float], bits: int) -> float:
    """How far the real carrier's best energy is above what carriers never embedded reach in the same
    search, in units of how much those vary. A bit's z is about N(0, 1) whatever the sound, so that spread
    is known (SPREAD, measured on synthetic noise of three colours, 12 to 60 s); the few decoys of this
    sound have a quarter of the say, or one lucky set of eight would decide."""
    never = np.array(energy[1:])
    spread = math.sqrt(0.75 * SPREAD**2 / bits + 0.25 * float(never.var(ddof=1)))
    return float((energy[0] - never.mean()) / spread)


def read(pieces, rate: int, key: bytes, nb: int, tick=lambda: None) -> AudioReading:
    """Read a suspect's sound a stretch at a time: `pieces` yields (samples, where in the film's sound the
    first of them should be, in seconds, how many times faster than the film the suspect plays). `nb`:
    the bits the film's sound carries. `tick`, if given, runs after each piece."""
    n, hp = _frame(rate)
    band = _band(np.fft.rfftfreq(n, 1 / rate))
    total = np.zeros((1 + N_DECOYS, nb))
    covered = np.zeros(nb, bool)
    offsets, drifts, stands = [], [], []

    def at_speed(x: np.ndarray, at: float, speed: float):
        if abs(speed - 1) > 1e-6:  # played faster or slower, its pitch with it: brought back
            f = Fraction(speed).limit_denominator(100)
            x = resample_poly(x, f.numerator, f.denominator)
        # Whole bits the stretch holds wherever in the search it turns out to be.
        lo, hi = at + SEARCH_S + 0.05, at + len(x) / rate - SEARCH_S - 0.05
        b0, b1 = max(0, math.ceil(lo * BITS_PER_SECOND)), min(nb, math.floor(hi * BITS_PER_SECOND))
        if b1 - b0 < BITS_PER_SECOND:
            return None
        k0, k1 = (-(-b * rate // (BITS_PER_SECOND * hp)) for b in (b0, b1))
        fb = frame_bits(k1 - k0, rate, k0) - b0
        starts = np.flatnonzero(np.r_[True, np.diff(fb) > 0])
        steps = np.arange(round(-SEARCH_S / COARSE_S), round(SEARCH_S / COARSE_S) + 1) * COARSE_S
        frames = [
            _whitened(x, round((at + s) * rate), rate, k0, k1, band).astype(np.complex64) for s in steps
        ]
        found = [
            _best_bits(
                carrier_chips(key, w, band.stop - band.start, k1 - k0, k0).astype(np.complex64),
                frames,
                starts,
                rate,
            )
            for w in ("mark", *range(N_DECOYS))
        ]
        return b0, b1, found

    def one(piece):
        x, at, speed = piece
        x = np.asarray(x, np.float64)
        x = x.reshape(len(x), -1)
        # Every marked channel carries the same mark. In 5.1 the centre alone is often the clearest: left
        # and right are coded roughly and the voices are not in them.
        mixes = [x[:, _marked_channels(x.shape[1])].mean(1)] + ([x[:, 2]] if x.shape[1] > 2 else [])
        speeds = SPEEDS_NEAR.get(round(speed, 3), (speed,))
        tries = [t for y in mixes for v in speeds if (t := at_speed(y, at, v))]
        if not tries:
            return None
        # Each carrier, embedded or not, takes the speed and the mix it stands out most at.
        b0, b1 = max(t[0] for t in tries), min(t[1] for t in tries)
        found = []
        for w in range(1 + N_DECOYS):
            a0, _, all_ = max(tries, key=lambda t: t[2][w][3])
            z, *rest = all_[w]
            found.append((z[b0 - a0 : b1 - a0], *rest))
        return b0, b1, found

    workers = max(1, min(8, (os.cpu_count() or 2) - 2))
    with ThreadPoolExecutor(workers, thread_name_prefix="underprint-sound") as pool:
        pending: deque = deque()

        def take():
            got = pending.popleft().result()
            tick()
            if got is None:
                return
            b0, b1, found = got
            new = ~covered[b0:b1]
            covered[b0:b1] = True
            if 2 * new.sum() >= len(new):  # the same seconds heard again say nothing new
                stands.append(_stands_out([f[3] for f in found], b1 - b0))
            for w, (z, *_) in enumerate(found):
                total[w, b0:b1][new] = z[new]
            offsets.append(found[0][1])
            drifts.append(found[0][2])

        try:
            for piece in pieces:
                pending.append(pool.submit(one, piece))
                while len(pending) > workers:
                    take()
            while pending:
                take()
        finally:
            for f in pending:
                f.cancel()
    used = covered & (total[0] != 0)
    presence = float(sum(stands) / math.sqrt(len(stands))) if stands else 0.0
    return AudioReading(
        np.where(used, total[0], 0.0), total[1:], presence, int(covered.sum()), offsets, drifts
    )
