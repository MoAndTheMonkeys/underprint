"""How a trace reads a job's sound mark and adds it to the score: which stretches it reads, what
it decodes, and that the bound stays honest. Synthetic numbers and stand-ins: no film here."""

import math

import numpy as np

from underprint import audio
from underprint import detect as dt
from underprint.embed import Manifest, Recipient, sound_settings
from underprint.keys import biases, log10_false_alarm_bound, score
from underprint.video import Sound

KEY = bytes(range(32))
FPS = 24.0


def test_stretches_follow_the_time_map_and_skip_its_cuts():
    m = np.full(24 * 100, -1)
    m[0 : 24 * 70] = 1000 + np.arange(24 * 70)  # 70 s in one piece
    m[24 * 70 : 24 * 72] = 50_000 + np.arange(48)  # 2 s after a cut: too short to read
    m[24 * 72 : 24 * 100] = 9000 + np.arange(24 * 28)  # 28 s from elsewhere
    assert dt.sound_stretches(m, 1.0, FPS) == [(0, 1440, 1000), (1440, 1680, 2440), (1728, 2400, 9000)]


def test_stretches_at_another_speed_and_at_most_the_cap():
    j = np.arange(24 * 2000)
    m = np.round(500 + j * 1.04).astype(int)
    got = dt.sound_stretches(m, 1.04, FPS)
    assert len(got) == dt.SOUND_MAX_S / dt.SOUND_PIECE_S
    assert got[0] == (0, 1440, 500) and got[-1][1] == len(m)
    assert all(mo == round(500 + a * 1.04) for a, _, mo in got)


def film(sound_at: float = 0.0):
    return type("F", (), {"sound_at": sound_at})()


def test_only_the_suspects_sound_is_read_each_stretch_where_the_picture_put_it(monkeypatch):
    """A 70 s suspect from an hour into a 2-hour film: 70 s of sound decoded, the suspect's own, and
    nothing of the film. A file whose sound starts later than its picture is read from there."""
    asked, given = [], []
    sound = Sound(2, "stereo", 48000, "aac", 0.0, 7200.0, 1)

    def read_sound(path, track, first, count, rate=48000):
        asked.append((path, first, count))
        return np.zeros((count, 2), np.float32)

    def read(pieces, rate, key, nb, tick=None):
        for x, at, speed in pieces:
            given.append((len(x), at, speed))
            tick()
        return audio.AudioReading(np.zeros(nb), np.zeros((audio.N_DECOYS, nb)), 0.0, 0, [], [])

    monkeypatch.setattr(dt, "read_sound", read_sound)
    monkeypatch.setattr(dt, "probe_sound", lambda path: sound)
    monkeypatch.setattr(dt, "probe", lambda path: type("I", (), {"av_delay": 0.5})())
    monkeypatch.setattr(dt.audio, "read", read)
    m = Manifest(
        2,
        "j",
        "11" * 32,
        "original",
        "0" * 64,
        64,
        36,
        "24/1",
        172800,
        24,
        7200,
        [],
        {"audio": sound_settings(sound, 7200 * 48000)},
        [Recipient("r001", "One", "f.mp4")],
    )
    mapping = 3600 * 24 + np.arange(70 * 24)
    ticks = []
    got = dt.read_sound_mark(m, "suspect", film(0.25), mapping, 1.0, lambda *a: None, ticks.append)
    assert got[0] == "not found" and sum(ticks) == 2
    assert asked == [("suspect", 24000, 60 * 48000), ("suspect", 24000 + 60 * 48000, 10 * 48000)]
    assert given == [(60 * 48000, 3600.25, 1.0), (10 * 48000, 3660.25, 1.0)]


def test_a_file_with_no_sound_adds_nothing(monkeypatch):
    monkeypatch.setattr(dt, "probe_sound", lambda path: None)
    m = Manifest(
        2,
        "j",
        "11" * 32,
        "original",
        "0" * 64,
        64,
        36,
        "24/1",
        240,
        24,
        40,
        [],
        {"audio": sound_settings(Sound(2, "stereo", 48000, "aac", 0.0, 10.0, 1), 480000)},
    )
    assert dt.read_sound_mark(m, "s", film(), np.arange(240), 1.0, lambda *a: None, lambda n: None) == (
        "no sound",
        None,
        0,
    )


def null_trial_bits(rng, n_pic=2000, n_sound=600, holder="r001"):
    """Soft bits as a trace makes them from a copy that is r001's: the picture's from noisy reads,
    the sound's from noisier ones with some not read at all; each scaled by its own median."""
    p = biases(KEY, n_pic, 0.05)
    x = dt.codeword(KEY, holder, p)
    z = np.where(x, 1.0, -1.0) * 0.4 + rng.standard_normal(n_pic)
    z[rng.random(n_pic) < 0.3] = 0  # segments not in the suspect
    used = z != 0
    y = np.tanh(z / np.median(np.abs(z[used])))
    y[~used] = 0
    ps = audio.biases(KEY, n_sound)
    xs = audio.codeword(KEY, holder, ps)
    zs = np.where(xs, 1.0, -1.0) * 1.5 + rng.standard_normal(n_sound) * 1.2
    zs[rng.random(n_sound) < 0.4] = 0
    return y, p, audio.soft(zs), ps


def test_people_who_do_not_hold_the_copy_score_as_chance_with_the_sound_added():
    """Invariant (c): the combined score of a recipient whose copy was not used is about N(0, 1),
    and the bound it is judged by is not beaten more often than it says, over 400 trials."""
    rng = np.random.default_rng(11)
    zs, lows = [], 0
    for t in range(400):
        y, p, ys, ps = null_trial_bits(rng)
        y_all, p_all = np.concatenate([y, ys]), np.concatenate([p, ps])
        x = dt.all_bits(KEY, f"innocent{t}", p, ps)  # as detect builds a codeword
        sc = score(y_all, x, p_all)
        zs.append(sc / math.sqrt(np.sum(y_all**2)))
        lows += log10_false_alarm_bound(sc, y_all, p_all) <= -2
    zs = np.array(zs)
    assert abs(zs.mean()) < 0.15 and 0.85 < zs.std() < 1.15
    assert lows <= 4 + 3 * 2, f"{lows} of 400 beat a bound of 1 in 100"


def test_the_holder_scores_higher_with_the_sound_added():
    rng = np.random.default_rng(12)
    y, p, ys, ps = null_trial_bits(rng)
    alone = log10_false_alarm_bound(score(y, dt.codeword(KEY, "r001", p), p), y, p)
    y_all, p_all = np.concatenate([y, ys]), np.concatenate([p, ps])
    both = log10_false_alarm_bound(score(y_all, dt.all_bits(KEY, "r001", p, ps), p_all), y_all, p_all)
    assert both < alone - 5
