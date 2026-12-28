"""The audio mark: a keyed noise carrier under the programme, read with the key alone."""

from __future__ import annotations

import numpy as np
import pytest
from scipy.signal import resample, resample_poly

from underprint import audio
from underprint.detect import SOUND_PRESENT

KEY = bytes(range(32))
OTHER = bytes(range(1, 33))
RATE = 48000


def programme(seconds: float, seed: int = 1, channels: int = 2) -> np.ndarray:
    """Speech- and music-like test sound: pink noise and harmonics under a syllabic envelope."""
    rng = np.random.default_rng(seed)
    n = int(seconds * RATE)
    w = np.fft.rfft(rng.standard_normal(n))
    f = np.fft.rfftfreq(n, 1 / RATE)
    w[1:] /= np.sqrt(f[1:])
    w[0] = 0
    pink = np.fft.irfft(w, n)
    pink /= pink.std()
    t = np.arange(n) / RATE
    # an irregular envelope, so the sound can be lined up in time
    knots = rng.uniform(0.05, 1.0, int(seconds * 5) + 2)
    env = np.interp(t, np.arange(len(knots)) / 5, knots)
    tones = sum(np.sin(2 * np.pi * f0 * k * t) / k for f0 in (180, 247) for k in range(1, 10))
    x = 0.1 * env * pink + 0.02 * env * tones
    x = x / np.abs(x).max() * 0.4
    if channels == 1:
        return x
    return np.stack([x, 0.8 * x + 0.05 * pink * env], 1)


def code(key: bytes, rid: str, n: int) -> np.ndarray:
    return audio.codeword(key, rid, audio.biases(key, n))


@pytest.fixture(scope="module")
def marked():
    x = programme(60.0)
    bits = code(KEY, "r001", audio.n_bits(len(x), RATE))
    return x, audio.mark(x, RATE, KEY, bits), bits


def read(y, bits, at: float = 0.0, speed: float = 1.0, key: bytes = KEY):
    return audio.read([(y, at, speed)], RATE, key, len(bits))


def agreement(reading, bits) -> float:
    return float(np.mean((reading.z[reading.used] > 0) == bits[reading.used]))


def test_n_bits_is_eight_a_second():
    assert audio.n_bits(RATE * 10, RATE) == 80
    assert audio.n_bits(44100 * 3 + 100, 44100) == 24


def test_marking_keeps_the_shape_and_changes_little(marked):
    x, y, _ = marked
    assert y.shape == x.shape and y.dtype == x.dtype
    d = y - x
    assert np.any(d != 0)
    # the difference sits well under the programme in every second
    for s in range(1, 7):
        w = slice(s * RATE, (s + 1) * RATE)
        assert 10 * np.log10(np.sum(d[w] ** 2) / np.sum(x[w] ** 2)) < -24


def test_the_sound_is_read_with_the_key_alone(marked):
    _, y, bits = marked
    r = read(y, bits)
    assert r.covered >= 0.97 * len(bits) and r.presence > 1.5 * SOUND_PRESENT
    assert agreement(r, bits) > 0.75
    assert abs(r.offsets[0]) < 5e-4 and abs(r.drifts[0]) < 2e-6


def test_the_true_peak_is_not_lifted_over_minus_1_dbtp():
    x = programme(6.0, seed=11)
    ceiling = 10 ** (-1 / 20)
    x = x / audio._true_peak(x) * 10 ** (-1.05 / 20)  # just under -1 dBTP
    y = audio.mark(x, RATE, KEY, code(KEY, "r001", audio.n_bits(len(x), RATE)))
    assert audio._true_peak(y) <= ceiling
    assert np.any(y != x)
    # the worst case, a mark in phase with the programme, would lift the peak: the guard stops it
    wm = 0.06 * x
    assert audio._true_peak(x + wm) > ceiling
    kept = audio._guard_peaks(x, wm, RATE)
    assert audio._true_peak(x + kept) <= ceiling
    assert np.mean(kept != 0) > 0.5  # only around the peaks is the mark taken out
    louder = x * 10 ** (0.5 / 20)  # already over -1 dBTP: not lifted further
    kept = audio._guard_peaks(louder, 0.06 * louder, RATE)
    assert audio._true_peak(louder + kept) <= audio._true_peak(louder) + 1e-9


def test_silence_carries_nothing():
    x = programme(6.0)
    x[2 * RATE : 4 * RATE] = 0
    y = audio.mark(x, RATE, KEY, code(KEY, "r001", audio.n_bits(len(x), RATE)))
    quiet = slice(int(2.1 * RATE), int(3.9 * RATE))
    assert np.array_equal(y[quiet], x[quiet])


def test_mono_is_marked_too():
    x = programme(4.0, channels=1)
    y = audio.mark(x, RATE, KEY, code(KEY, "r001", audio.n_bits(len(x), RATE)))
    assert y.shape == x.shape and np.any(y != x)


def test_unmarked_sound_shows_no_mark(marked):
    x, _, bits = marked
    r = read(x, bits)
    assert r.presence < SOUND_PRESENT
    assert 0.4 < agreement(r, bits) < 0.6


def test_another_key_reads_nothing(marked):
    _, y, bits = marked
    r = read(y, bits, key=OTHER)
    assert r.presence < SOUND_PRESENT
    assert 0.4 < agreement(r, bits) < 0.6


def test_decoys_differ_from_the_carrier():
    c = audio.carrier_chips(KEY, "mark", 40, 100)
    assert np.allclose(np.abs(c), 1)
    assert np.array_equal(c, audio.carrier_chips(KEY, "mark", 40, 100))
    assert not np.allclose(c, audio.carrier_chips(KEY, 0, 40, 100))
    assert not np.allclose(c, audio.carrier_chips(OTHER, "mark", 40, 100))
    # prefix-stable: a longer draw starts with the shorter one
    assert np.array_equal(audio.carrier_chips(KEY, "mark", 40, 300)[:, :100], c)


def test_codewords_are_new_positions_of_the_code():
    p = audio.biases(KEY, 500)
    assert p.min() >= 0.05 and p.max() <= 0.95
    from underprint.keys import biases

    assert not np.allclose(p, biases(KEY, 500, 0.05))  # its own keyed biases, not the picture's
    a, b = audio.codeword(KEY, "r001", p), audio.codeword(KEY, "r002", p)
    assert 0.3 < np.mean(a != b) < 0.7


def test_an_excerpt_is_read_where_the_picture_placed_it(marked):
    """The picture places it to a frame or so: 30 ms off is found, and only the bits it holds are read."""
    _, y, bits = marked
    r = read(y[int(8.5 * RATE) : int(56.5 * RATE)], bits, at=8.53)
    got = np.flatnonzero(r.used)
    assert got.min() >= 68 and got.max() < 453 and len(got) > 370
    assert r.presence > SOUND_PRESENT and agreement(r, bits) > 0.75
    assert r.offsets[0] == pytest.approx(-0.03, abs=5e-4)


@pytest.mark.parametrize("speed", [1.04, 1 / 1.04])
def test_a_speed_change_is_read(marked, speed):
    """Played faster or slower, its pitch with it: brought back by the speed the picture gave."""
    _, y, bits = marked
    r = read(resample(y, round(len(y) / speed), axis=0), bits, speed=speed)
    assert r.presence > SOUND_PRESENT and agreement(r, bits) > 0.75


def test_a_recorder_whose_clock_drifts_is_followed(marked):
    _, y, bits = marked
    r = read(resample_poly(y.mean(1), 12001, 12000), bits)  # 83 millionths off: 5 ms over the minute
    assert abs(abs(r.drifts[0]) - 1 / 12000) < 3e-6
    assert r.presence > SOUND_PRESENT and agreement(r, bits) > 0.7


# ---------- a film's sound, a stretch at a time ----------


def mark_streamed(x: np.ndarray, bits_by_id: dict, chunk: int, feed: int) -> dict:
    """Mark `x` for several recipients as embed does: the sound handed over `feed` samples at a
    time, the per-film work done once per stretch, only the signs per recipient."""
    m = audio.Marker(RATE, KEY, 1 if x.ndim == 1 else x.shape[1], chunk=chunk)
    got = {rid: [] for rid in bits_by_id}
    for i in range(0, len(x), feed):
        for stretch in m.push(x[i : i + feed]):
            for rid, bits in bits_by_id.items():
                got[rid].append(stretch.signed(bits))
    for stretch in m.close():
        for rid, bits in bits_by_id.items():
            got[rid].append(stretch.signed(bits))
    return {
        rid: (np.concatenate(parts) if parts else np.zeros((0, m.channels))).reshape(x.shape)
        for rid, parts in got.items()
    }


def test_a_long_sound_marked_a_stretch_at_a_time_is_the_whole_sound_marked():
    x = programme(9.0, seed=21)
    n = audio.n_bits(len(x), RATE)
    bits = {rid: code(KEY, rid, n) for rid in ("r001", "r002")}
    for chunk, feed in ((1 << 16, 7777), (1 << 17, 48000), (1 << 22, len(x))):
        got = mark_streamed(x, bits, chunk, feed)
        for rid, b in bits.items():
            whole = audio.mark(x, RATE, KEY, b)
            assert got[rid].shape == x.shape
            assert np.max(np.abs(got[rid] - whole)) < 1e-9, (chunk, feed, rid)
    assert not np.allclose(got["r001"], got["r002"])


def test_the_sign_work_is_the_mark(marked):
    """One film-wide carrier split by even and odd bits, signed per recipient, is the mark."""
    x, _, _ = marked
    b = code(KEY, "r003", audio.n_bits(len(x), RATE))
    r = read(mark_streamed(x, {"r003": b}, 1 << 16, len(x))["r003"], b)
    assert r.presence > SOUND_PRESENT and agreement(r, b) > 0.75


def test_five_one_marks_left_right_and_centre_only():
    rng = np.random.default_rng(5)
    st = programme(6.0, seed=23)
    six = np.stack(
        [
            st[:, 0],
            st[:, 1],
            0.7 * st[:, 0] + 0.3 * st[:, 1],  # FL FR FC
            0.5 * rng.standard_normal(len(st)) * 0.05,  # LFE
            0.4 * st[:, 1],
            0.4 * st[:, 0],
        ],
        1,
    )  # surrounds
    b = code(KEY, "r001", audio.n_bits(len(six), RATE))
    y = mark_streamed(six, {"r001": b}, 1 << 16, 30000)["r001"]
    assert all(np.any(y[:, c] != six[:, c]) for c in (0, 1, 2))
    assert all(np.array_equal(y[:, c], six[:, c]) for c in (3, 4, 5))


def test_a_short_sound_and_silence_stream_too():
    x = np.zeros((3000, 2))
    y = mark_streamed(x, {"r001": code(KEY, "r001", 1)}, 1 << 16, 1000)["r001"]
    assert np.array_equal(y, x)
    assert mark_streamed(np.zeros((0, 2)), {"r001": code(KEY, "r001", 0)}, 1 << 16, 1000)["r001"].shape == (
        0,
        2,
    )


def test_stretches_are_put_together_bit_by_bit(marked):
    """Three stretches of a suspect, two of them holding the same seconds: every bit is where the film has
    it, one held twice counts once, and `tick` hears each stretch."""
    _, y, bits = marked
    cuts = [(0, 25), (25, 50), (20, 45)]
    ticks = []
    r = audio.read(
        ((y[a * RATE : b * RATE], float(a), 1.0) for a, b in cuts),
        RATE,
        KEY,
        len(bits),
        tick=lambda: ticks.append(1),
    )
    assert len(ticks) == 3 and len(r.offsets) == 3
    assert r.covered == r.used.sum() <= 50 * 8 and np.flatnonzero(r.used).max() < 400
    first = audio.read([(y[: 25 * RATE], 0.0, 1.0)], RATE, KEY, len(bits))
    assert np.array_equal(r.z[first.used], first.z[first.used])
    assert agreement(r, bits) > 0.7


def test_the_same_seconds_heard_again_say_nothing_new(marked):
    _, y, bits = marked
    once = audio.read([(y[: 25 * RATE], 0.0, 1.0)], RATE, KEY, len(bits))
    again = audio.read([(y[: 25 * RATE], 0.0, 1.0)] * 3, RATE, KEY, len(bits))
    assert again.presence == once.presence


def test_a_stretch_too_short_to_place_reads_nothing(marked):
    _, y, bits = marked
    r = read(y[:RATE], bits)
    assert r.covered == 0 and r.presence == 0.0 and not r.used.any()


def test_sound_from_somewhere_else_shows_no_mark(marked):
    _, _, bits = marked
    r = read(programme(30.0, seed=26), bits, at=5.0)
    assert r.presence < SOUND_PRESENT
