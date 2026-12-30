"""Stands in for measuring a film (`underprint.forensic.measure`): the job then has real evidence, saved
and opened as ever, whose track is the one a test gives and whose other numbers are nothing. `Computer` is one that keeps
its jobs online."""

import hashlib
import io
from pathlib import Path

import numpy as np

from underprint import forensic, reference, sealed
from underprint.embed import Manifest, Recipient
from underprint_app import vault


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


class Computer:
    """One computer's keys folder, cache and online folder."""

    def __init__(self, root: Path, access: vault.Access):
        self.root, self.access = root, access
        self.keys, self.cache, self.online = root / "keys", root / "cache", root / "online"
        self.keys.mkdir(parents=True)
        self.jobs: list[vault.LocalJob] = []

    def job(self, name="Film", key=b"k" * 32, evidence=True, film="a" * 64) -> Path:
        m = Manifest(
            2, name, key.hex(), str(self.root / "film.mp4"), film, 1280, 720, "24", 240, 24, 900, [],
            {"pre_filter": None}, [Recipient("r001", "Name One", f"{name}_r001.mp4", "c" * 64)],
            chain="fps=24/1",
        )  # fmt: skip
        path = self.keys / f"{name}.manifest.json"
        m.save(path)
        if evidence:
            save_evidence(path)
        self.jobs.append(vault.LocalJob(path, "2026-12-25T10:00:00+03:00"))
        return path

    def older_job(self, small=b"a small film", key=b"k" * 32) -> Path:
        """A job as 0.15 left it: no evidence, a small encrypted copy of its film beside the key file."""
        path = self.job(evidence=False, key=key)
        blob = io.BytesIO()
        sealed.seal(reference.KIND, [small], blob, key)
        (self.keys / "Film.reference").write_bytes(blob.getvalue())
        m = Manifest.load(path)
        m.reference = dict(
            file="Film.reference",
            sha256=hashlib.sha256(blob.getvalue()).hexdigest(),
            size=len(blob.getvalue()),
            plain_sha256=hashlib.sha256(small).hexdigest(),
            chain="setpts=PTS-STARTPTS,fps=24/1",
            width=640,
            height=360,
        )
        m.save(path)
        return path

    def sync(self) -> vault.Synced:
        got = vault.sync(vault.SyncRequest(self.access, tuple(self.jobs), self.cache, self.online))
        self.jobs += [vault.LocalJob(p.manifest, p.created) for p in got.pulled]
        return got
