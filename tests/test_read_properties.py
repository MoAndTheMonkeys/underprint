"""How a trace reads the mark, over generated readings. Which frames are read (`frames_to_read`), what
a name card contributes to a frame's evidence (`frame_evidence`, on synthetic pictures), and, through
detect with the suspect stood in for, which frames are registered and when a registration is reused:
the time map is given, each frame is a number, and the test decides which frames register.

The slow round trips (a re-cut, names blacked out) are in tests/test_roundtrip.py."""

from __future__ import annotations

import itertools
import math
from fractions import Fraction
from pathlib import Path

import numpy as np
import pytest
from hypothesis import HealthCheck, assume, example, given, settings
from hypothesis import strategies as st
from pictures import job, measured

from underprint import detect as dt
from underprint import forensic
from underprint.video import Info

FIXTURES_ACROSS_EXAMPLES = [HealthCheck.function_scoped_fixture]  # each example sets its own stand-ins
FPS = 24
SF, RF = 24, 3  # frames a segment, ramp frames at each end (carry less than the full mark)


def film_of(n_frames: int) -> forensic.Film:
    """Evidence of a film so long, its numbers nothing, measured where `forensic.measure` measures."""
    m = job(n_frames, size=(64, 36))
    frames = [
        seg * SF + pos
        for seg in range(math.ceil(n_frames / SF))
        for pos in forensic.positions(SF, RF, FPS)
        if seg * SF + pos < n_frames
    ]
    marked = frames[::2]
    cells = len(forensic.Cells(m))
    return forensic.Film(
        64,
        36,
        0.0,
        np.zeros((2, n_frames), np.float32),
        np.int32(frames),
        np.zeros((len(frames), 1 + forensic.N_DECOYS, cells), np.float16),
        np.ones((len(frames), cells), np.uint8),
        np.int32(marked),
        np.zeros(len(marked) + 1, np.int32),
        np.zeros((0, 2), np.float32),
        np.zeros((0, 64), np.uint8),
    )


@settings(max_examples=100, deadline=None)
@given(st.integers(2, 60), st.integers(0, 3), st.sampled_from([12.0, 23.976, 24.0, 30.0, 60.0]))
def test_the_film_is_measured_in_every_segment_where_the_mark_is_whole(seg, ramp, fps):
    """In every segment at least one frame is measured, never two alike, and none where the mark is still
    fading in or out unless the segment is all fade. Harm: segments with no evidence, or weak evidence."""
    at = forensic.positions(seg, ramp, fps)
    assert at and at == sorted(set(at)) and at[0] >= 0 and at[-1] < seg
    if seg > 2 * ramp:
        assert all(ramp <= p < seg - ramp for p in at)


@settings(max_examples=100, deadline=None)
@given(st.data())
def test_every_measured_frame_the_suspect_holds_is_read_once_a_stretch(data):
    """For any time map: each frame the film was measured at is read where the suspect holds it, at the
    first of the suspect's frames that show it (a slowed clip shows one several times over), and again if
    it comes back. Harm: a short clip loses evidence, or one frame's noise counts twice."""
    n = data.draw(st.integers(SF, 400))
    film = film_of(n)
    mapping = np.array(data.draw(st.lists(st.integers(-1, n - 1), min_size=1, max_size=300)))
    if data.draw(st.booleans()):
        mapping = np.repeat(mapping, 2)
    want = dt.frames_to_read(film, mapping)
    first = [j for j in range(len(mapping)) if j == 0 or mapping[j] != mapping[j - 1]]
    assert want == {j: mapping[j] for j in first if mapping[j] in set(film.frames.tolist())}


# ---- a name card never feeds the evidence ----

W, H = 512, 288  # two pixels a grid cell each way: the grid is 256 x 144


@st.composite
def frames_with_cards(draw):
    rng = np.random.default_rng(draw(st.integers(0, 2**32 - 1)))
    picture = rng.normal(0, 1, (H // 8, W // 8)).astype(np.float32)
    orig = np.clip(128 + 45 * np.kron(picture, np.ones((8, 8), np.float32)), 30, 225)
    orig = (orig + rng.normal(0, 3, orig.shape)).astype(np.float32)
    gain, lift = draw(st.floats(0.8, 1.2)), draw(st.floats(-15, 15))
    susp = np.clip(gain * orig + lift + rng.normal(0, draw(st.floats(0.5, 3)), orig.shape), 0, 255)
    cards = draw(
        st.lists(
            st.tuples(st.floats(0, 0.8), st.floats(0, 0.8), st.floats(0.05, 0.3), st.floats(0.03, 0.2)).map(
                lambda b: [b[0], b[1], min(1.0, b[0] + b[2]), min(1.0, b[1] + b[3])]
            ),
            min_size=1,
            max_size=3,
        )
    )
    return (
        orig,
        susp.astype(np.float32),
        cards,
        draw(st.sampled_from(["black", "white", "noise", "another name"])),
    )


@settings(max_examples=40, deadline=None)
@given(frames_with_cards())
def test_what_lies_under_a_name_card_changes_nothing_the_mark_is_read_from(f):
    """For any picture and any name cards on it: whatever the suspect shows where the cards are (another
    recipient's name, a black or white box, noise), the frame's evidence is exactly the same. Harm: the
    burned-in name, different in every copy, went into the evidence and weakened it on short excerpts."""
    orig, susp, cards, cover = f
    m = job(SF, size=(W, H), exclude=cards)
    cells = forensic.Cells(m)
    under = np.kron((cells.keep <= 0).astype(np.uint8), np.ones((2, 2), np.uint8)).astype(bool)
    assume(under.any() and not under.all())
    film = measured(m, [np.rint(orig).astype(np.uint8)] * SF)
    other = susp.copy()
    fill = {
        "black": np.zeros_like(susp),
        "white": np.full_like(susp, 255),
        "noise": np.random.default_rng(1).uniform(0, 255, susp.shape).astype(np.float32),
        "another name": np.where(np.indices(susp.shape).sum(0) % 7 < 3, 235, susp).astype(np.float32),
    }[cover]
    other[under] = fill[under]
    at, pats = int(film.frames[0]), cells.patterns(0)
    a, b = (dt.frame_evidence(x, np.eye(3), film, at, pats) for x in (susp, other))
    assert (a is None) == (b is None)
    if a is not None:
        assert np.array_equal(a[0], b[0]) and np.array_equal(a[1], b[1])


# ---- which frames are registered, and which registration a frame reuses ----


class Memo:
    def __init__(self, n_susp):
        self.n_susp = n_susp

    def sha256(self, path, tick):
        return "f" * 64

    def track(self, path, chain, tick):
        return np.zeros((2, self.n_susp))


_n = itertools.count()


@pytest.fixture(scope="module")
def folder(tmp_path_factory) -> Path:
    d = tmp_path_factory.mktemp("read")
    (d / "suspect.mp4").write_bytes(b"a suspect")
    return d


def trace(folder: Path, monkeypatch, mapping: np.ndarray, n_frames: int, registers) -> dict:
    """detect over a stood-in suspect (frame j is the number j) lined up by `mapping`. For each frame the
    mark was read from: {suspect frame: (film frame, the suspect frame its registration was made on)}."""
    path = folder / f"k{next(_n)}.manifest.json"
    job(n_frames, size=(64, 36)).save(path)
    read = {}

    def evidence(img, H, film, mo, pats):
        assert pats.cells.gw and mo in film.row
        read[int(img[0])] = (mo, H[1])

    monkeypatch.setattr(
        dt, "probe", lambda p: Info(64, 36, Fraction(FPS), len(mapping) / FPS, False, None, False, {})
    )
    monkeypatch.setattr(dt, "align", lambda *a, **k: (mapping.copy(), 1.0))
    monkeypatch.setattr(dt, "read_luma", lambda *a, **k: (np.array([j]) for j in range(len(mapping))))
    monkeypatch.setattr(
        dt, "register", lambda img, pts: (("own", int(img[0])), 50) if registers(int(img[0])) else (None, 0)
    )
    monkeypatch.setattr(dt, "frame_evidence", evidence)
    dt.detect(
        path, folder / "suspect.mp4", memo=Memo(len(mapping)), film=film_of(n_frames), log=lambda *_: None
    )
    return read


@st.composite
def recuts(draw, max_frames: int = 400) -> tuple[np.ndarray, int]:
    """A re-cut: pieces of the film in any order, some not lined up (-1); the job's length."""
    n_frames = draw(st.integers(2 * SF, max_frames))
    pieces = draw(
        st.lists(
            st.tuples(st.integers(1, 60), st.one_of(st.just(-1), st.integers(0, n_frames - 1))),
            min_size=1,
            max_size=6,
        )
    )
    mapping = []
    for length, start in pieces:
        mapping += [-1] * length if start < 0 else [min(start + k, n_frames - 1) for k in range(length)]
    assume(max(mapping) >= 0)  # nothing lined up is a still, placed by its pattern (not stood in for here)
    return np.array(mapping, dtype=np.int64), n_frames


@settings(max_examples=60, deadline=None, suppress_health_check=FIXTURES_ACROSS_EXAMPLES)
@given(recuts())
@example((np.array([10, 850, 847]), 1000))
def test_every_frame_is_read_against_the_film_frame_it_lines_up_with(folder, monkeypatch, cut):
    """For any re-cut, whatever its order and however far it jumps: every frame lined up with a measured
    frame is read, against that very frame's numbers. Harm: a frame's mark is read against another
    picture, or the later pieces of a re-cut are never read."""
    mapping, n_frames = cut
    read = trace(folder, monkeypatch, mapping, n_frames, lambda j: True)
    want = dt.frames_to_read(film_of(n_frames), mapping)
    assert {j: mo for j, (mo, _) in read.items() if j in want} == {j: want[j] for j in read}
    marked = set(film_of(n_frames).marked.tolist())
    assert {j for j, mo in want.items() if mo in marked} <= set(read)


@st.composite
def shots(draw) -> tuple[np.ndarray, int, set[int]]:
    """Shots of a film one after another, and the frames that register. Between two shots is a cut: the
    time map jumps by more than the 2 frames detect allows a stretch for rounding."""
    n_frames = 24 * 30
    mapping: list[int] = []
    lines: list[int] = []  # each shot's original frame minus its suspect frame
    for length, start in draw(
        st.lists(st.tuples(st.integers(24, 240), st.integers(0, n_frames - 241)), min_size=1, max_size=4)
    ):
        line = start - len(mapping)
        if any(abs(line - other) <= 2 for other in lines):
            continue
        lines.append(line)
        mapping += [start + k for k in range(length)]
    fails = draw(st.lists(st.tuples(st.integers(0, len(mapping) - 1), st.integers(1, 200)), max_size=4))
    registers = set(range(len(mapping)))
    for at, length in fails:
        registers -= set(range(at, at + length))
    return np.array(mapping, dtype=np.int64), n_frames, registers


@settings(max_examples=60, deadline=None, suppress_health_check=FIXTURES_ACROSS_EXAMPLES)
@given(shots())
def test_a_registration_is_reused_only_near_by_and_never_across_a_cut(folder, monkeypatch, s):
    """For any shots and any frames that fail to register, a frame that reuses another's registration lies
    on the same unbroken stretch of the time map, at most 2 s away. Harm: frames after a cut were read
    with the last shot's geometry; on a long dark stretch of a filmed screen, whose framing drifts, every
    frame was read with a fit made minutes earlier."""
    mapping, n_frames, registers = s
    read = trace(folder, monkeypatch, mapping, n_frames, registers.__contains__)
    for j, (mo, j0) in read.items():
        assert mo == mapping[j] and mo - mapping[j0] == j - j0 and abs(j - j0) <= 2 * FPS, (j, j0)
    marked = set(film_of(n_frames).marked.tolist())
    own = {j for j, mo in dt.frames_to_read(film_of(n_frames), mapping).items() if mo in marked}
    assert own & registers <= set(read), "a frame that registers is read"


def test_a_cut_inside_one_segment_keeps_each_side_its_own_registration(folder, monkeypatch):
    """Two pieces of the same second of film joined, the second not registering: it is not read with the
    first one's geometry."""
    at = film_of(48).frames.tolist()
    mapping = np.array([*range(at[0], at[0] + 3), *range(at[2] - 1, at[2] + 2)])
    read = trace(folder, monkeypatch, mapping, 48, lambda j: j < 3)
    assert all((j < 3) == (j0 < 3) for j, (_, j0) in read.items()) and read, read
