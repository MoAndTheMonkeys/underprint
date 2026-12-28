"""Which copies can go (underprint_app/copies.py): the job's own, byte for byte, once its evidence opens."""

import hashlib

import pytest
from stand_in import save_evidence

from underprint.embed import Manifest, Recipient
from underprint.errors import EvidenceDamaged
from underprint_app import copies

KEY = b"k" * 32


@pytest.fixture
def job(tmp_path):
    keys, out = tmp_path / "keys", tmp_path / "copies"
    keys.mkdir()
    out.mkdir()
    people = []
    for i, data in enumerate((b"copy one", b"copy two", b"copy three"), 1):
        (out / f"J_r{i:03d}.mp4").write_bytes(data)
        people.append(Recipient(f"r{i:03d}", f"N{i}", f"J_r{i:03d}.mp4", hashlib.sha256(data).hexdigest()))
    m = Manifest(2, "J", KEY.hex(), "film.mp4", "a" * 64, 1280, 720, "24", 240, 24, 900, [], {}, people,
                 chain="fps=24/1")  # fmt: skip
    m.save(keys / "J.manifest.json")
    save_evidence(keys / "J.manifest.json")
    return keys / "J.manifest.json", out


def test_only_the_jobs_own_copies_are_found(job):
    manifest, out = job
    (out / "J_r002.mp4").write_bytes(b"edited since")
    (out / "notes.txt").write_text("mine")
    (out / "J_r003.mp4").unlink()
    got = copies.find_copies(manifest, out)
    assert [f.path.name for f in got.files] == ["J_r001.mp4"] and got.changed == ("J_r002.mp4",)


@pytest.mark.parametrize("how", ["damaged", "gone", "none"])
def test_without_evidence_that_opens_no_copy_is_offered(job, how):
    manifest, out = job
    ref = manifest.parent / "J.evidence"
    if how == "damaged":
        data = ref.read_bytes()
        ref.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))  # changed whatever it was
    elif how == "gone":
        ref.unlink()
    else:
        m = Manifest.load(manifest)
        m.evidence = None
        m.save(manifest)
    with pytest.raises((EvidenceDamaged, FileNotFoundError, ValueError)):
        copies.find_copies(manifest, out)


def test_a_file_changed_after_it_was_read_is_not_removed(job, monkeypatch):
    from PySide6.QtCore import QFile

    binned = []

    def bin_it(name):
        from pathlib import Path

        binned.append(Path(name).name)
        Path(name).unlink()

    monkeypatch.setattr(QFile, "moveToTrash", bin_it)
    manifest, out = job
    got = copies.find_copies(manifest, out)
    (out / "J_r002.mp4").write_bytes(b"something else")
    moved, left = copies.to_bin(got.files)
    assert [p.name for p in moved] == binned == ["J_r001.mp4", "J_r003.mp4"]
    assert [p.name for p in left] == ["J_r002.mp4"] and (out / "J_r002.mp4").read_bytes() == b"something else"
