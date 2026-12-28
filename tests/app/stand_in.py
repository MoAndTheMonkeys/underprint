"""Stands in for measuring a film (`underprint.forensic.measure`): the job then has real evidence, saved
and opened as ever, whose track is the one a test gives and whose other numbers are nothing."""

from pathlib import Path

import numpy as np

from underprint import forensic


def evidence(m, track) -> forensic.Film:
    """Evidence of job `m`'s film with this activity track, one frame measured, with no landmarks."""
    cells = len(forensic.Cells(m))
    return forensic.Film(
        64,
        36,
        0.0,
        np.asarray(track, np.float32),
        np.int32([0]),
        np.zeros((1, 1 + forensic.N_DECOYS, cells), np.float16),
        np.zeros((1, cells), np.uint8),
        np.int32([0]),
        np.int32([0, 0]),
        np.zeros((0, 2), np.float32),
        np.zeros((0, 64), np.uint8),
    )


def some_track(seed: int = 7, n: int = 240) -> np.ndarray:
    return np.abs(np.random.default_rng(seed).normal(3, 2, (2, n)))


def measures(monkeypatch, track=None) -> list[Path]:
    """Every film measured gives `track` (an array, or a function of the film's path and chain); the
    films measured, in order. No ffmpeg is asked for its filters."""
    read: list[Path] = []

    def measure(m, film, chain, tick=lambda n: None, cancel=None):
        read.append(Path(film))
        t = some_track() if track is None else track(film, chain) if callable(track) else track
        return evidence(m, t)

    monkeypatch.setattr(forensic, "measure", measure)
    monkeypatch.setattr(forensic, "check_filters", lambda chain: None)
    return read


def save_evidence(manifest: Path, track=None) -> None:
    """Give a key file written by hand its evidence, as a render does."""
    from underprint.embed import Manifest

    m = Manifest.load(manifest)
    path = Path(manifest).parent / forensic.file_name(manifest)
    m.evidence = forensic.write(evidence(m, some_track() if track is None else track), path, m.key)
    m.save(manifest)
