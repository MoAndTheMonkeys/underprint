"""Placing a still excerpt from the job's patterns: right, and stopped by Cancel even in a feature-length
film. No file is decoded: the frames are made up and the registration is taken as found."""

import time
from dataclasses import replace

import numpy as np
import pytest
from pictures import as_film, job, marked, measured, scene

from underprint import detect as dt
from underprint.progress import Cancelled

N_S = 96  # the suspect: 4 s at 24 fps


@pytest.fixture
def still(monkeypatch):
    """The suspects given: a list of pictures each. Every frame registers where it is."""
    suspects, open_ = {}, []

    def read_luma(path, chain, size, start=None, threads=None):
        def frames():
            try:
                yield from suspects[path]
            finally:
                open_.remove(gen)

        gen = frames()
        open_.append(gen)
        return gen

    monkeypatch.setattr(dt, "read_luma", read_luma)
    monkeypatch.setattr(dt, "register", lambda frame, points: (np.eye(3), 50))
    return suspects, open_


def place(name, film, m, tick=lambda n: None):
    return dt.still_offset(name, "", (640, 360), N_S, film, m, lambda *_: None, tick)


def noisy(img, seed):
    return as_film(img + np.random.default_rng(seed).normal(0, 1.5, img.shape))


def test_a_still_is_placed_by_its_pattern_and_an_unmarked_one_never_moved(still):
    suspects, open_ = still
    n, at = 24 * 10, 72
    m, img = job(n), scene()
    film = measured(m, [as_film(img)] * n)
    copy = [marked(img, m, seg) for seg in range(n // 24)]
    suspects["copy"] = [noisy(copy[(at + j) // 24], j) for j in range(N_S)]
    suspects["plain"] = [noisy(img, j) for j in range(N_S)]
    assert abs(place("copy", film, m) - at) <= 4
    assert place("plain", film, m) == 0
    assert open_ == [], "every reader closed"


def test_placing_a_still_against_a_feature_stops_at_cancel(still):
    """Cancel pressed once the suspect is read, while the job's patterns are compared: an hour of film
    has 3,600 of them to try. The ticks carry the cancel check."""
    suspects, open_ = still
    img, hour = scene(), 24 * 3600
    m = job(hour)
    one = measured(job(24), [as_film(img)] * 24)
    k = len(one.frames)
    film = replace(
        one,
        track=np.zeros((2, hour), np.float32),
        frames=(np.arange(3600)[:, None] * 24 + one.frames).ravel(),
        host=np.tile(one.host, (3600, 1, 1)),
        room=np.tile(one.room, (3600, 1)),
    )
    assert len(film.host) == 3600 * k
    suspects["s"] = [as_film(img)] * N_S
    seen = 0

    def tick(n):
        nonlocal seen
        if seen >= N_S:  # every suspect frame read: Cancel is pressed now
            raise Cancelled()
        seen += n

    t0 = time.monotonic()
    with pytest.raises(Cancelled):
        place("s", film, m, tick)
    assert time.monotonic() - t0 < 30
    assert open_ == [], "every reader closed"
