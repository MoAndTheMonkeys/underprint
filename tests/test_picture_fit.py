"""What a suspect frame holds beyond the film's own, read from the film's kept numbers (no film at hand).
A filmed screen is brighter in the middle than at its edges; one brightness for the whole picture cannot
follow that, and what it leaves behind drowns the mark."""

import cv2
import numpy as np
import pytest
from pictures import as_film, job, marked, measured, scene

import underprint.detect as dt
from underprint import forensic

EYE = np.eye(3)


def clearly(ev) -> tuple[float, np.ndarray]:
    """How clearly the real pattern reads (its z over all tiles), and each pattern never used."""
    c, d = ev[0].sum(1), ev[1].sum(1)
    z = c / np.sqrt(d)
    return float(z[0]), z[1:]


@pytest.fixture(scope="module")
def film():
    """A 1 s film of one picture, its evidence, and one of its frames as a copy carries it."""
    m, orig = job(), scene()
    f = measured(m, [as_film(orig)] * 24)
    return m, orig, f, int(f.frames[0]), marked(orig, m)


def read(film, img):
    m, _, f, at, _ = film
    return dt.frame_evidence(img, EYE, f, at, forensic.Cells(m).patterns(0))


def vignette(img):
    h, w = img.shape
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    return img * (1.0 - 0.45 * (((x - w / 2) / (w / 2)) ** 2 + ((y - h / 2) / (h / 2)) ** 2) / 2)


def test_a_copy_reads_and_the_film_itself_does_not(film):
    _, orig, _, _, copy = film
    z, never = clearly(read(film, copy))
    assert z > 20 and np.abs(never).max() < 0.25 * z, (z, never)
    noise = np.random.default_rng(1).normal(0, 1, orig.shape).astype(np.float32)
    plain, never = clearly(read(film, orig + noise))
    assert abs(plain) < 0.2 * z, "an unmarked frame reads as nothing"


def test_a_screen_brighter_in_the_middle_still_reads(film):
    _, orig, _, _, copy = film
    flat, _ = clearly(read(film, copy))
    filmed, _ = clearly(read(film, vignette(copy)))
    plain, _ = clearly(read(film, vignette(orig)))
    assert filmed > 0.25 * flat, (filmed, flat)
    assert abs(plain) < 0.35 * filmed, "and an unmarked frame filmed alike reads as nothing"


@pytest.mark.parametrize("gain,lift", [(0.7, 0.0), (1.25, -20.0), (1.0, 25.0)])
def test_brighter_or_darker_changes_little(film, gain, lift):
    copy = film[4]
    assert clearly(read(film, copy * gain + lift))[0] > 0.6 * clearly(read(film, copy))[0]


def test_a_black_box_is_left_out_and_the_rest_reads(film):
    copy = film[4].copy()
    copy[250:330, 80:420] = 0
    z, never = clearly(read(film, copy))
    assert z > 10 and np.abs(never).max() < 0.35 * z, (z, never)


def test_a_picture_from_somewhere_else_reads_as_nothing(film):
    z, never = clearly(read(film, scene(99)))
    assert abs(z) < 4 + np.abs(never).max(), (z, never)


def test_a_frame_that_shows_next_to_nothing_of_the_film_is_not_read(film):
    m, _, f, at, copy = film
    far = np.array([[1, 0, 600], [0, 1, 330], [0, 0, 1]], np.float64)
    assert dt.frame_evidence(copy, far, f, at, forensic.Cells(m).patterns(0)) is None


def test_a_leak_is_lined_up_on_the_kept_landmarks(film):
    """Cropped, shrunk, tilted or mirrored: the few landmarks kept of the film place it."""
    _, _, f, _, copy = film
    img = as_film(copy)
    corners = np.float32([[0, 0], [639, 0], [639, 359], [0, 359]])
    for name, to, flip in (
        ("shrunk", np.float32([[0, 0], [399, 0], [399, 224], [0, 224]]), False),
        ("cropped", np.float32([[-90, -50], [700, -50], [700, 394], [-90, 394]]), False),
        ("tilted", np.float32([[60, 40], [600, 10], [570, 330], [30, 300]]), False),
        ("mirrored", corners, True),
    ):
        H = cv2.getPerspectiveTransform(corners, to)
        w, h = (400, 225) if name == "shrunk" else (640, 360)
        leak = cv2.warpPerspective(img, H, (w, h), flags=cv2.INTER_AREA)
        if flip:
            leak = cv2.flip(leak, 1)
            H = np.array([[-1, 0, w - 1], [0, 1, 0], [0, 0, 1]], np.float64) @ H
        back, n = dt.register(leak, f.points(int(f.marked[0])))
        assert back is not None and n >= dt.MIN_INLIERS, name
        there = cv2.perspectiveTransform(np.float32([[[320, 180]], [[200, 120]]]), back @ H).reshape(-1, 2)
        assert np.abs(there - [[320, 180], [200, 120]]).max() < 1.0, (name, there)
    assert dt.register(as_film(scene(99)), f.points(int(f.marked[0])))[0] is None, (
        "another picture never does"
    )


def _presence(copy, m, film, frame=3):
    """How the one bit of a frame reads, in standard deviations; None when the frame gives nothing."""
    got = dt.frame_evidence(copy, EYE, film, frame, forensic.Cells(m).patterns(0))
    return None if got is None else float((got[0][0] / np.sqrt(got[1][0] + 1e-9))[0])


def test_a_tall_film_of_hard_black_and_white_is_read():
    """The strongest picture there is: black and white where the job's own pattern turns, on a 9:16 film,
    where a cell is large."""
    size = (360, 640)
    m = job(size=size)
    cells = forensic.Cells(m)
    way = forensic.pt.segment_pattern(m.key, 0, cells.gw, cells.gh)
    img = np.where(cv2.resize(way, size, interpolation=cv2.INTER_CUBIC) > 0, 255, 0).astype(np.uint8)
    f = measured(m, [img] * 24)
    frame = int(f.frames[0])
    host = f.host_at(f.row[frame])
    assert np.isfinite(host).all() and np.abs(host).max() > 0
    for shown in (img, as_film(img * 0.9 + 5)):
        dt.frame_evidence(shown, EYE, f, frame, forensic.Cells(m).patterns(0))


@pytest.mark.parametrize("bars", ["sides", "above and below", "one half", "leaking"])
def test_black_bars_never_cost_the_picture_between_them(bars):
    """Most of the frame black, as a phone's film in a wide one: what is left is still read."""
    m, img = job(), scene(9)
    dark = np.ones(img.shape, bool)
    if bars in ("sides", "leaking"):
        dark[:, 215:425] = False
    elif bars == "one half":
        dark[:, 290:] = False
    else:
        dark[90:270] = False
    img[dark] = 0
    f = measured(m, [as_film(img)] * 24)
    copy = marked(img, m)
    copy[~dark] += np.random.default_rng(1).normal(0, 2, int((~dark).sum()))
    if bars == "leaking":
        copy[dark] += np.random.default_rng(2).normal(0, 0.01, int(dark.sum()))
    frame = int(f.frames[0])
    assert _presence(copy, m, f, frame) > 6 and abs(_presence(img, m, f, frame) or 0) < 4


def test_a_segments_patterns_are_made_side_by_side_without_a_clash(monkeypatch):
    import sys
    from concurrent.futures import ThreadPoolExecutor

    m = job(24 * 400)
    f = measured(job(), [as_film(scene())] * 24)
    r = dt._SegmentReader(m, f)
    monkeypatch.setattr(r.cells, "patterns", lambda seg: seg)
    was = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)
    try:
        with ThreadPoolExecutor(8) as pool:
            want = [i % 400 for i in range(40_000)]
            assert list(pool.map(r.patterns, want, chunksize=50)) == want
    finally:
        sys.setswitchinterval(was)
        r.close()
