"""The mark is read several segments at a time: the same numbers as one frame after another, a second job
of the same film registers no frame again, and Cancel leaves nothing running."""

import subprocess
import threading
import time
from dataclasses import asdict

import cv2
import numpy as np
import pytest
from pictures import KEY as A_KEY
from pictures import as_film, job, marked, measured, scene
from test_roundtrip import KEY, OTHER_KEY, leak, make_clip

import underprint.detect as dt
from underprint.detect import Plain, detect
from underprint.embed import Settings, embed
from underprint.progress import Cancelled

FIELDS = (
    "verdict",
    "usable_bits",
    "total_bits",
    "mapped_frames",
    "speed",
    "epsilon",
    "tests",
    "presence",
    "rows",
    "accused",
)


def numbers(r):
    return {k: getattr(r, k) for k in FIELDS} | {"evidence": asdict(r.evidence)}


@pytest.fixture(scope="module")
def films(tmp_path_factory):
    """One 40 s film, two jobs of it (two keys), a re-encoded leak of job A's second copy and the
    two first copies averaged."""
    d = tmp_path_factory.mktemp("workers")
    src = d / "src.mp4"
    make_clip(src)
    a = embed(src, d / "a", ["One", "Two", "Three"], "A", Settings(), d / "keys", visible=False, key=KEY)
    b = embed(src, d / "b", ["Uno", "Dos"], "B", Settings(), d / "keys", visible=False, key=OTHER_KEY)
    lk = d / "leak.mp4"
    leak(d / "a" / "A_r002_Two.mp4", lk, ["-vf", "scale=480:-2", "-c:v", "libx264", "-b:v", "300k"])
    mix = d / "mix.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            "-i",
            str(d / "a" / "A_r001_One.mp4"),
            "-i",
            str(d / "a" / "A_r003_Three.mp4"),
            "-filter_complex",
            "[0:v][1:v]blend=all_mode=average",
            "-c:v",
            "libx264",
            "-crf",
            "20",
            "-an",
            str(mix),
        ],
        check=True,
    )
    return src, a, b, lk, mix


@pytest.mark.slow
def test_reading_side_by_side_gives_every_number_a_one_by_one_read_gives(films, monkeypatch):
    src, a, _, lk, mix = films
    src.rename(src.with_name("away.mp4"))  # no film is read
    try:
        for suspect in (lk, mix):
            monkeypatch.setenv("UNDERPRINT_READ_WORKERS", "1")
            one = detect(a, suspect, log=lambda *_: None)
            monkeypatch.setenv("UNDERPRINT_READ_WORKERS", "7")
            many = detect(a, suspect, log=lambda *_: None)
            assert numbers(many) == numbers(one)
        assert one.verdict == "match" and set(one.accused) == {"One", "Three"}
    finally:
        src.with_name("away.mp4").rename(src)


class Kept(Plain):
    """A search's memo: hashes and tracks as Plain gives them, and the time maps and registrations
    it keeps."""

    def __init__(self):
        self.registrations, self.alignments = {}, {}


@pytest.mark.slow
def test_a_second_job_of_the_same_film_lines_up_time_only_once(films, monkeypatch):
    """Two jobs of one film, read in one search: neither the time map nor a frame's registration depends
    on the job, so the second read takes them from the first."""
    _, a, b, lk, _ = films
    calls, aligned = [], []
    real, real_align = dt.register, dt.align
    monkeypatch.setattr(dt, "register", lambda s, f: calls.append(1) or real(s, f))
    monkeypatch.setattr(dt, "align", lambda *a, **k: aligned.append(1) or real_align(*a, **k))
    memo = Kept()
    first = detect(b, lk, log=lambda *_: None, memo=memo)
    n = len(calls)
    assert n > 0 and first.verdict == "mark not found"
    second = detect(a, lk, log=lambda *_: None, memo=memo)
    assert len(calls) == n, "the second job registered frames again"
    assert len(aligned) == 1, "the second job lined up time again"
    assert numbers(second) == numbers(detect(a, lk, log=lambda *_: None))
    assert second.accused == ["Two"]


@pytest.mark.slow
def test_cancel_during_a_read_stops_it_and_ends_every_thread(films, monkeypatch):
    _, a, _, lk, _ = films
    readers = []

    class Reader(dt._SegmentReader):
        def __init__(self, *args):
            super().__init__(*args)
            readers.append(self)

    monkeypatch.setattr(dt, "_SegmentReader", Reader)

    class Stop:
        def __init__(self):
            self.n = 0

        def is_set(self):
            self.n += bool(readers)
            return self.n > 300  # well into the read: some frames are with the threads

    t0 = time.monotonic()
    with pytest.raises(Cancelled):
        detect(a, lk, log=lambda *_: None, cancel=Stop())
    assert time.monotonic() - t0 < 60 and readers
    assert not [t for t in threading.enumerate() if t.name.startswith("underprint-read")]


def test_the_speeds_of_a_time_line_up_are_tried_at_once(monkeypatch):
    """align tries five playback speeds; each is a time map of its own, so they run side by side.
    The answer is the one trying them in turn gives (combined in the same order)."""
    rng = np.random.default_rng(1)
    o = np.abs(rng.normal(size=(2, 6000))).cumsum(1) % 7
    s = o[:, 2000:2480] + rng.normal(0, 0.1, (2, 480))
    on = dt._normalise(o)
    best = None
    for sp in dt.SPEEDS:  # align as it was: one speed after another
        mp, q = dt.time_map(on, dt._normalise(dt._resample(s, sp)), 24.0, lambda f: None)
        q /= sp
        if best is None or q > best[1] * 1.05:
            best = (mp, q, sp)
    n = s.shape[1]
    i = np.minimum(np.rint(np.arange(n) * best[2]).astype(np.int64), len(best[0]) - 1)
    mapping, speed = dt.align(o, s, 24.0)
    assert speed == best[2] and np.array_equal(mapping, best[0][i])
    real = dt.time_map

    def slow(*args, **kw):
        time.sleep(0.3)
        return real(*args, **kw)

    monkeypatch.setattr(dt, "time_map", slow)
    t0 = time.monotonic()
    dt.align(o, s, 24.0)
    assert time.monotonic() - t0 < 0.3 * len(dt.SPEEDS) / 2, "the speeds were tried one after another"


def test_two_reads_in_one_process_keep_their_own_jobs():
    """Two reads going at once (two traces, two keys, two layouts) never mix: each reads its own mark."""
    img, at = scene(), 6
    jobs = [job(72, tiles=2), job(72, tiles=1, key=bytes(reversed(A_KEY)))]
    films = [measured(m, [as_film(img)] * 72) for m in jobs]
    frames = [f.frames[f.frames // 24 == 0].tolist() for f in films]
    assert frames[0] == frames[1] and at

    def read(readers) -> list:
        got = [[], []]
        for seg in range(3):
            for r, m, out in zip(readers, jobs, got):
                work = [(j, seg * 24 + j, marked(img, m, seg), np.eye(3), False) for j in frames[0]]
                out.append(r.submit(seg, work))
        return [[ev for f in out for _, _, ev in f.result()] for out in got]

    alone = []
    for i in range(2):
        r = dt._SegmentReader(jobs[i], films[i])
        alone.append(read([r, r])[i] if i == 0 else None)
        r.close()
    pair = [dt._SegmentReader(m, f) for m, f in zip(jobs, films)]
    both = read(pair)
    for r in pair:
        r.close()
    assert all(np.array_equal(x[0], y[0]) for x, y in zip(both[0], alone[0]))
    assert both[0][0][0].shape[1] == 4 and both[1][0][0].shape[1] == 1, "four tiles and one"
    for out in both:
        for c, d in out:
            z = c.sum(1) / np.sqrt(d.sum(1))
            assert z[0] > 5 * np.abs(z[1:]).max(), "each finds its own job's mark"


def test_a_read_leaves_opencvs_threads_as_they_were():
    """Frames are read side by side, OpenCV's own work on one thread for each; the number of threads it
    had is put back."""
    m = job(24)
    was = cv2.getNumThreads()
    cv2.setNumThreads(3)
    try:
        r = dt._SegmentReader(m, measured(m, [as_film(scene())] * 24))
        r.close()
        assert cv2.getNumThreads() in (3, was)  # a Mac's OpenCV always reports its core count
    finally:
        cv2.setNumThreads(was)
