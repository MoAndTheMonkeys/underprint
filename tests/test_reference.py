"""The small copy of a film that versions 0.14 and 0.15 saved with a job. None is made any more; one an
older job still has is opened only to measure the job's evidence from it, and nothing unencrypted may
outlive that. These tests use bytes, not films."""

import io
import json
import os
import tempfile
from pathlib import Path

import pytest

from underprint import reference as ref
from underprint import sealed
from underprint.embed import Manifest
from underprint.errors import DamagedKeyFile, ReferenceDamaged
from underprint.sealed import CHUNK

KEY = bytes(range(32))
OTHER = bytes(range(1, 33))


def seal(data: bytes, key: bytes = KEY) -> bytes:
    out = io.BytesIO()
    sealed.seal(ref.KIND, [data], out, key)
    return out.getvalue()


# ---------- the key file's reference field ----------

OLD_KEY_FILE = {  # a job made before the saved reference (0.13, the phone-fit engine): no "reference"
    "version": 2,
    "job": "oldjob",
    "key_hex": KEY.hex(),
    "source": "C:/films/somewhere/film.mov",
    "source_sha256": "ab" * 32,
    "width": 1920,
    "height": 1080,
    "fps": "24/1",
    "n_frames": 240,
    "seg_frames": 24,
    "n_bits": 40,
    "exclude": [[0.1, 0.4, 0.2, 0.2]],
    "settings": {"alpha": 1.2, "tiles_x": 2, "tiles_y": 2},
    "recipients": [
        {"id": "r001", "name": "Name One", "file": "oldjob_r001_NameOne.mp4", "sha256": "cd" * 32}
    ],
    "scheme": Manifest.__dataclass_fields__["scheme"].default,
    "chain": "fps=24/1",
}

GOOD = {
    "file": "job.reference",
    "sha256": "ef" * 32,
    "size": 1234,
    "plain_sha256": "01" * 32,
    "chain": "fps=24/1",
    "width": 640,
    "height": 360,
}


def write_key(tmp_path, d) -> Path:
    p = tmp_path / "job.manifest.json"
    p.write_text(json.dumps(d), encoding="utf-8")
    return p


def test_a_key_file_from_before_either_loads_as_it_did(tmp_path):
    m = Manifest.load(write_key(tmp_path, OLD_KEY_FILE))
    assert m.reference is None and m.evidence is None
    assert m.job == "oldjob" and m.recipients[0].name == "Name One"


def test_a_key_file_with_a_reference_loads_and_saves_it(tmp_path):
    m = Manifest.load(write_key(tmp_path, {**OLD_KEY_FILE, "reference": GOOD}))
    assert m.reference == GOOD
    out = tmp_path / "again.manifest.json"
    m.save(out)
    assert Manifest.load(out).reference == GOOD


@pytest.mark.parametrize(
    "bad",
    [
        "job.reference",
        {**GOOD, "file": "../job.reference"},
        {**GOOD, "file": "sub/job.reference"},
        {**GOOD, "file": "sub\\job.reference"},
        {**GOOD, "file": ""},
        {**GOOD, "file": ".."},
        {**GOOD, "file": "job\ud800.reference"},  # no file system on macOS or Linux can name it
        {**GOOD, "sha256": "xyz"},
        {**GOOD, "plain_sha256": 5},
        {**GOOD, "size": -1},
        {**GOOD, "size": True},
        {**GOOD, "width": 0},
        {**GOOD, "height": "360"},
        {**GOOD, "chain": 3},
        {k: v for k, v in GOOD.items() if k != "chain"},
    ],
)
def test_a_reference_field_that_is_not_well_formed_is_refused(tmp_path, bad):
    with pytest.raises(DamagedKeyFile, match="reference"):
        Manifest.load(write_key(tmp_path, {**OLD_KEY_FILE, "reference": bad}))


# ---------- opening for one trace, and nothing left behind ----------


def make_job(tmp_path, data: bytes, key: bytes = KEY) -> Path:
    """A key file whose reference holds `data` (bytes standing in for the film's small copy)."""
    keys = tmp_path / "keys"
    keys.mkdir(parents=True, exist_ok=True)
    blob = seal(data, key)
    (keys / "job.reference").write_bytes(blob)
    import hashlib

    field = {
        "file": "job.reference",
        "sha256": hashlib.sha256(blob).hexdigest(),
        "size": len(blob),
        "plain_sha256": hashlib.sha256(data).hexdigest(),
        "chain": "fps=24/1",
        "width": 640,
        "height": 360,
    }
    p = keys / "job.manifest.json"
    p.write_text(json.dumps({**OLD_KEY_FILE, "key_hex": key.hex(), "reference": field}), encoding="utf-8")
    return p


@pytest.fixture
def temp_root(tmp_path, monkeypatch):
    root = tmp_path / "temp"
    root.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(root))
    return root


def test_opened_gives_the_reference_for_one_trace_then_removes_it(tmp_path, temp_root):
    data = os.urandom(CHUNK + 77)
    m = make_job(tmp_path, data)
    with ref.opened(m) as path:
        assert path.read_bytes() == data
        assert path.is_relative_to(temp_root)
    assert not path.exists() and list(temp_root.iterdir()) == []


def test_opened_removes_it_after_an_exception_inside(tmp_path, temp_root):
    m = make_job(tmp_path, os.urandom(1000))
    with pytest.raises(KeyError), ref.opened(m) as path:
        raise KeyError("the trace failed")
    assert not path.exists() and list(temp_root.iterdir()) == []


def test_a_damaged_reference_leaves_nothing_behind_and_says_so(tmp_path, temp_root):
    m = make_job(tmp_path, os.urandom(2 * CHUNK + 5))
    f = m.parent / "job.reference"
    blob = bytearray(f.read_bytes())
    blob[-3] ^= 1
    f.write_bytes(bytes(blob))
    with pytest.raises(ReferenceDamaged), ref.opened(m):
        pass
    assert list(temp_root.iterdir()) == []


def test_another_jobs_reference_put_in_its_place_is_refused(tmp_path, temp_root):
    mine = make_job(tmp_path / "a", os.urandom(3000))
    theirs = make_job(tmp_path / "b", os.urandom(3000), OTHER)
    (mine.parent / "job.reference").write_bytes((theirs.parent / "job.reference").read_bytes())
    with pytest.raises(ReferenceDamaged), ref.opened(mine):
        pass
    assert list(temp_root.iterdir()) == []


def test_a_missing_reference_is_said_to_be_missing(tmp_path, temp_root):
    m = make_job(tmp_path, os.urandom(100))
    (m.parent / "job.reference").unlink()
    with pytest.raises(FileNotFoundError), ref.opened(m):
        pass


def test_sweep_removes_what_a_crashed_run_left_and_keeps_a_live_one(tmp_path, temp_root):
    dead = temp_root / f"{ref.PREFIX}dead"
    dead.mkdir()
    (dead / ref.OWNER).write_text("999999999", encoding="ascii")
    (dead / "reference.mkv").write_bytes(b"film")
    no_owner = temp_root / f"{ref.PREFIX}none"
    no_owner.mkdir()
    (no_owner / "reference.mkv").write_bytes(b"film")
    os.utime(no_owner, (1e9, 1e9))  # long ago: one opening this moment is kept
    young = temp_root / f"{ref.PREFIX}young"
    young.mkdir()
    other = temp_root / "someone-elses"
    other.mkdir()
    m = make_job(tmp_path, os.urandom(100))
    with ref.opened(m) as live:
        removed = ref.sweep()
        assert live.exists()
    assert sorted(p.name for p in removed) == sorted([dead.name, no_owner.name])
    assert not dead.exists() and not no_owner.exists() and other.exists() and young.exists()
