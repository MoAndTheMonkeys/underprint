"""A job's evidence: the numbers a trace needs, measured from the film once and sealed beside the key file.
It opens to exactly what was measured, only for its own job, holds no picture, is only ever of the film
the copies were made from, and once made nothing of the film is kept."""

import hashlib
import io
import json
from dataclasses import asdict
from fractions import Fraction

import numpy as np
import pytest
from pictures import KEY, as_film, job, marked, measured, scene
from test_reference import GOOD as OLD_COPY
from test_reference import OLD_KEY_FILE, seal

import underprint.embed as em
from underprint import detect as dt
from underprint import forensic, sealed
from underprint import reference as ref
from underprint.embed import Manifest
from underprint.errors import (
    DamagedKeyFile,
    DiskFull,
    EvidenceDamaged,
    EvidenceNotMade,
    OriginalDiffers,
    TooShort,
)
from underprint.forensic import Status
from underprint.progress import Cancelled
from underprint.video import Info

OTHER = bytes(range(1, 33))


@pytest.fixture(scope="module")
def film():
    """A 3 s film of three shots, its job and its evidence."""
    m = job(72, tiles=2)
    pictures = [as_film(scene(seed)) for seed in (1, 2, 3) for _ in range(24)]
    return m, pictures, measured(m, pictures)


@pytest.fixture
def saved(tmp_path, film):
    """The job as a render leaves it: (its key file, its evidence file)."""
    m, _, f = film
    man = tmp_path / "keys" / "j.manifest.json"
    man.parent.mkdir()
    m.evidence = forensic.write(f, man.parent / "j.evidence", m.key)
    m.save(man)
    m.evidence = None
    return man, man.parent / "j.evidence"


def same(a: forensic.Film, b: forensic.Film) -> bool:
    return (a.width, a.height, a.sound_at) == (b.width, b.height, b.sound_at) and all(
        np.array_equal(getattr(a, k), getattr(b, k)) for k in forensic.Film.ARRAYS
    )


# ---------- what is measured ----------


def test_the_film_is_measured_in_every_segment(film):
    _m, _pictures, f = film
    assert f.track.shape == (2, 72) and (f.width, f.height) == (640, 360)
    assert {int(x) // 24 for x in f.frames} == {0, 1, 2} and len(f.frames) == 12
    assert set(f.marked.tolist()) < set(f.frames.tolist()) and len(f.marked) == 6
    for k in f.marked:
        xy, des = f.points(int(k))
        assert 20 <= len(xy) <= forensic.POINTS and des.shape == (len(xy), 128)
        columns = {int(x // (640 / 6)) for x in xy[:, 0]}
        assert len(columns) == 6, "spread over the picture, so a crop keeps some"
    assert f.points(int(f.frames[1])) is None or int(f.frames[1]) in f.marked


def test_its_track_is_the_one_a_suspects_is_lined_up_with(film, monkeypatch):
    """The same numbers `detect.activity_track` gives for the same frames, from the bigger picture at hand."""
    import cv2

    _, pictures, f = film
    small = [cv2.resize(p, forensic.TRACK, interpolation=cv2.INTER_AREA) for p in pictures]
    monkeypatch.setattr(dt, "read_luma", lambda *a, **k: (x for x in small))
    assert np.allclose(dt.activity_track("f", "", lambda n: None), f.track, atol=1e-4)


def test_no_picture_is_in_it(film):
    """Every number in the evidence is one of these arrays, and none has room for a frame: about 1,000
    numbers for a cell-by-cell measure, 60 landmarks at most, against 230,400 pixels."""
    _, _, f = film
    assert set(asdict(f)) == {"width", "height", "sound_at", *forensic.Film.ARRAYS, "row"}
    assert f.host[0].size + f.room[0].size <= 10 * 64
    assert len(f.packed()) < 0.02 * 72 * 640 * 360


def test_a_film_too_short_to_measure_says_so():
    with pytest.raises(TooShort):
        measured(job(24), [as_film(scene())])


def test_cancel_stops_the_measuring_and_closes_the_reader(monkeypatch, film):
    m, pictures, _ = film
    closed = []

    def read_luma(path, chain, size):
        try:
            yield from pictures
        finally:
            closed.append(1)

    class After:
        n = 0

        def is_set(self):
            self.n += 1
            return self.n > 30

    monkeypatch.setattr(
        forensic, "probe", lambda p: Info(640, 360, Fraction(24), 3.0, False, None, False, {})
    )
    monkeypatch.setattr(forensic, "read_luma", read_luma)
    with pytest.raises(Cancelled):
        forensic.measure(m, "film.mp4", "fps=24/1", cancel=After())
    assert closed == [1]


def test_the_number_of_threads_changes_no_number(film, monkeypatch):
    m, pictures, f = film
    monkeypatch.setenv("UNDERPRINT_READ_WORKERS", "1")
    assert same(measured(m, pictures), f)


# ---------- the file ----------


def test_the_evidence_opens_to_the_very_numbers_measured(saved, film):
    man, _ = saved
    assert forensic.status(man) is Status.SAVED
    assert same(forensic.load(man), film[2])


def test_nothing_of_it_can_be_read_without_the_key(saved):
    _, file = saved
    data = file.read_bytes()
    assert data.startswith(forensic.KIND.magic) and b"PK" not in data[:64] and b"host.npy" not in data


@pytest.mark.parametrize("how", ["flipped", "cut", "another job's", "another file of this job", "not one"])
def test_evidence_that_is_not_the_one_saved_is_never_used(saved, film, how, tmp_path):
    man, file = saved
    data = file.read_bytes()
    if how == "flipped":
        data = data[:-9] + bytes([data[-9] ^ 1]) + data[-8:]
    elif how == "cut":
        data = data[:-100]
    elif how == "not one":
        data = b"x" * len(data)
    else:
        key = OTHER if how == "another job's" else KEY
        forensic.write(film[2], tmp_path / "other", key)
        data = (tmp_path / "other").read_bytes()
    file.write_bytes(data)
    with pytest.raises(EvidenceDamaged):
        forensic.load(man)
    if how == "cut":
        assert forensic.status(man) is Status.DAMAGED


@pytest.mark.parametrize("how", ["other layout", "a field short", "not numbers"])
def test_sealed_with_the_key_but_not_this_jobs_numbers_is_damaged(saved, film, how):
    """Whoever holds the key could seal anything: what opens is still checked against the job."""
    import io

    man, file = saved
    _m, pictures, f = film
    if how == "other layout":
        data = measured(job(72, tiles=1, seg=24, size=(1000, 360)), pictures).packed()
        d = json.loads(man.read_text())
        d["settings"]["tiles_x"], d["n_bits"] = 9, 54
        man.write_text(json.dumps(d))
    elif how == "a field short":
        z = dict(np.load(io.BytesIO(f.packed())))
        del z["host"]
        out = io.BytesIO()
        np.savez(out, **z)
        data = out.getvalue()
    else:
        data = b"hello"
    out = io.BytesIO()
    forensic.seal(forensic.KIND, [data], out, KEY)
    file.write_bytes(out.getvalue())
    d = json.loads(man.read_text())
    d["evidence"] = dict(
        file=file.name, sha256=hashlib.sha256(out.getvalue()).hexdigest(), size=len(out.getvalue())
    )
    man.write_text(json.dumps(d))
    with pytest.raises(EvidenceDamaged):
        forensic.load(man)


def test_evidence_that_is_gone_is_said_to_be_missing(saved):
    man, file = saved
    file.unlink()
    assert forensic.status(man) is Status.MISSING
    with pytest.raises(FileNotFoundError):
        forensic.load(man)


def test_a_full_drive_is_named_and_leaves_nothing(tmp_path, film, monkeypatch):
    import errno

    def full(a, b):
        raise OSError(errno.ENOSPC, "no space left")

    monkeypatch.setattr(forensic.os, "replace", full)
    with pytest.raises(DiskFull):
        forensic.write(film[2], tmp_path / "j.evidence", KEY)
    assert list(tmp_path.iterdir()) == []


GOOD = {"file": "job.evidence", "sha256": "ef" * 32, "size": 1234}


@pytest.mark.parametrize(
    "bad",
    [
        "job.evidence",
        {**GOOD, "file": "../job.evidence"},
        {**GOOD, "file": "sub\\job.evidence"},
        {**GOOD, "file": ""},
        {**GOOD, "sha256": "xyz"},
        {**GOOD, "size": 0},
        {**GOOD, "size": True},
        {k: v for k, v in GOOD.items() if k != "size"},
    ],
)
def test_an_evidence_field_that_is_not_well_formed_is_refused(tmp_path, bad):
    p = tmp_path / "job.manifest.json"
    p.write_text(json.dumps({**OLD_KEY_FILE, "evidence": GOOD}), encoding="utf-8")
    assert Manifest.load(p).evidence == GOOD
    p.write_text(json.dumps({**OLD_KEY_FILE, "evidence": bad}), encoding="utf-8")
    with pytest.raises(DamagedKeyFile, match="evidence"):
        Manifest.load(p)


# ---------- made with the copies ----------


def render(tmp_path, monkeypatch, measure, during=lambda source: None):
    """embed with the copies stood in for: the key file is published as embed publishes it."""

    def made(source, out_dir, names, job_, s, files, manifest_path, *rest):
        job(72, tiles=2).save(manifest_path)
        during(source)
        return manifest_path

    monkeypatch.setattr(em, "_embed_locked", made)
    monkeypatch.setattr(em, "probe", lambda p: Info(640, 360, Fraction(24), 3.0, False, None, False, {}))
    monkeypatch.setattr(forensic, "measure", measure)
    src = tmp_path / "film.mov"
    src.write_bytes(b"stands in for a film")
    heard = []
    path = em.embed(
        src, tmp_path / "copies", ["Name One"], "job", em.Settings(), tmp_path / "keys", key=KEY,
        progress=heard.append,
    )  # fmt: skip
    said = [p.message for p in heard if p.stage == "evidence" and p.message]
    return path, said, heard


def test_a_job_is_made_with_its_evidence(tmp_path, monkeypatch, film):
    path, said, heard = render(tmp_path, monkeypatch, lambda *a, **k: film[2])
    assert said == [] and heard[-1].done == 1.0 and "evidence" in {p.stage for p in heard}
    assert same(forensic.load(path), film[2])
    assert sorted(p.name for p in path.parent.iterdir()) == ["job.evidence", "job.manifest.json"]


def fails(e):
    def measure(*a, **k):
        raise e

    return measure


@pytest.mark.parametrize(
    "error,word",
    [(DiskFull(em.Path("keys"), 3_000_000), "full"), (Cancelled(), "Cancel"), (KeyError("x"), "x")],
)
def test_evidence_that_cannot_be_made_keeps_the_job_and_says_why(tmp_path, monkeypatch, error, word):
    path, said, _heard = render(tmp_path, monkeypatch, fails(error))
    assert Manifest.load(path).evidence is None and forensic.status(path) is Status.NONE
    assert len(said) == 1 and said[0].startswith(em.EVIDENCE_NOT_SAVED) and word in said[0]
    assert sorted(p.name for p in path.parent.iterdir()) == ["job.manifest.json"]


@pytest.mark.parametrize("when", ["before", "while"])
def test_a_film_replaced_before_it_was_measured_gives_no_evidence(tmp_path, monkeypatch, film, when):
    """The copies are made, then the film's path is read again: a file put there since is another film."""
    src = tmp_path / "film.mov"

    def replace(*_, **__):
        src.write_bytes(b"another film, put there by an editor")
        return film[2]

    if when == "before":
        path, said, _ = render(tmp_path, monkeypatch, fails(AssertionError("not even opened")), replace)
    else:
        path, said, _ = render(tmp_path, monkeypatch, replace)
    assert Manifest.load(path).evidence is None
    assert len(said) == 1 and "changed or replaced" in said[0]
    assert sorted(p.name for p in path.parent.iterdir()) == ["job.manifest.json"]


# ---------- made once for an older job ----------


@pytest.fixture
def older(tmp_path, film, monkeypatch):
    """A job without evidence, its film at hand: (the film, its key file, the files measured)."""
    src = tmp_path / "film.mov"
    src.write_bytes(b"the film the copies were made from")
    m = job(72, tiles=2)
    m.source, m.source_sha256 = str(src), hashlib.sha256(src.read_bytes()).hexdigest()
    man = tmp_path / "keys" / "j.manifest.json"
    man.parent.mkdir()
    m.save(man)
    read = []

    def measure(m, path, chain, tick=lambda n: None, cancel=None):
        read.append((em.Path(path).read_bytes(), chain))
        tick(72)
        return film[2]

    monkeypatch.setattr(forensic, "measure", measure)
    monkeypatch.setattr(forensic, "check_filters", lambda chain: None)
    return src, man, read


def with_old_copy(man, data=b"the film, small"):
    """Give the job the small sealed copy 0.14 and 0.15 saved."""
    blob = seal(data)
    (man.parent / "j.reference").write_bytes(blob)
    m = Manifest.load(man)
    m.reference = {
        **OLD_COPY,
        "file": "j.reference",
        "sha256": hashlib.sha256(blob).hexdigest(),
        "size": len(blob),
        "plain_sha256": hashlib.sha256(data).hexdigest(),
        "chain": "fps=24000/1001",
    }
    m.save(man)


def test_an_older_job_is_measured_from_its_film_and_nothing_else_of_it_changes(older, film):
    src, man, read = older
    before = json.loads(man.read_text())
    heard = []
    field = forensic.make(man, progress=heard.append)
    after = json.loads(man.read_text())
    assert after.pop("evidence") == field and after == before
    assert read == [(src.read_bytes(), "fps=24/1")] and same(forensic.load(man), film[2])
    assert {p.stage for p in heard} >= {"hash", "evidence"} and heard[-1].done == 1.0


def test_its_small_copy_goes_once_the_evidence_is_there(older):
    src, man, read = older
    with_old_copy(man)
    forensic.make(man)
    assert read == [(src.read_bytes(), "fps=24/1")], "the film itself is better, and is at hand"
    assert Manifest.load(man).reference is None and "reference" not in json.loads(man.read_text())
    assert sorted(p.name for p in man.parent.iterdir()) == ["j.evidence", "j.manifest.json"]


@pytest.mark.parametrize("then", ["make", "trace"])
def test_a_small_copy_in_use_goes_the_next_time(older, monkeypatch, then):
    """Windows: a virus scanner or a backup holds it open just as the evidence is saved."""
    _, man, read = older
    with_old_copy(man)
    small, real = man.parent / "j.reference", em.Path.unlink

    def held(self, *a, **k):
        if self.name == small.name:
            raise PermissionError(13, "in use", str(self))
        return real(self, *a, **k)

    with monkeypatch.context() as mp:
        mp.setattr(em.Path, "unlink", held)
        forensic.measured(man)
    assert len(read) == 1 and small.exists(), "the evidence is saved, and the film measured once"
    if then == "make":
        forensic.make(man)
    else:
        forensic.find(man, Manifest.load(man), None, False, lambda s: None, None)
    assert not small.exists() and len(read) == 1


def test_a_file_that_only_has_the_small_copys_name_is_left(older):
    _, man, _ = older
    forensic.make(man)
    other = man.parent / "j.reference"
    other.write_bytes(b"notes")
    forensic.make(man)
    assert other.exists()


@pytest.mark.parametrize("file", ["notes.txt", "other.reference"])
def test_a_key_file_that_names_another_file_as_its_small_copy_costs_nobody_that_file(older, file):
    """A key file can be edited, and can state any SHA-256: what goes must open with the job's own key."""
    _, man, _ = older
    with_old_copy(man)
    (man.parent / "j.reference").unlink()
    theirs = man.parent / file
    blob = io.BytesIO()
    sealed.seal(ref.KIND, [b"another job's film"], blob, b"\x09" * 32)
    theirs.write_bytes(b"notes" if file == "notes.txt" else blob.getvalue())
    m = Manifest.load(man)
    m.reference |= {"file": file, "sha256": hashlib.sha256(theirs.read_bytes()).hexdigest()}
    m.save(man)
    before = theirs.read_bytes()
    forensic.make(man)
    assert theirs.read_bytes() == before and forensic.load(man)


@pytest.mark.parametrize("named", [False, True])
def test_evidence_of_another_job_at_this_ones_name_is_never_replaced(older, film, named):
    """The new evidence takes a name of its own, also where the key file names that file as its own: a
    key file can be edited."""
    _, man, _ = older
    theirs = man.parent / "j.evidence"
    m = Manifest.load(man)
    field = forensic.write(film[2], theirs, b"\x09" * 32)
    if named:
        m.evidence = field
        m.save(man)
    before = theirs.read_bytes()
    field = forensic.make(man)
    assert theirs.read_bytes() == before and field["file"] != "j.evidence"
    assert same(forensic.load(man), film[2])


def test_evidence_made_for_one_copy_of_a_key_file_costs_no_other_copy_its_own(older, film):
    """Another copy of this key file names the file at this one's name, and it opens with their key."""
    _, man, _ = older
    m = Manifest.load(man)
    m.evidence = forensic.write(film[2], man.parent / "j.evidence", m.key)
    other = man.with_name("j as sent.manifest.json")
    m.save(other)
    forensic.make(man)
    assert forensic.load(man) and forensic.load(other)


def two_copies(man):
    """An older job's key file with its small copy, and a copy of that key file beside it."""
    with_old_copy(man)
    other = man.with_name("j as sent.manifest.json")
    other.write_bytes(man.read_bytes())
    return other


@pytest.mark.parametrize("then", ["make", "trace"])
def test_the_small_copy_stays_while_another_copy_of_the_key_file_needs_it(older, then):
    """Both copies name the one small copy, and the film is gone: without it the other can never be measured."""
    src, man, _ = older
    other, small = two_copies(man), man.parent / "j.reference"
    src.unlink()
    forensic.make(man)
    if then == "make":
        forensic.make(man)
    else:
        forensic.find(man, Manifest.load(man), None, False, lambda s: None, None)
    assert small.exists()
    forensic.make(other)
    assert forensic.load(man) and forensic.load(other) and not small.exists(), "nobody needs it now"


def test_a_key_file_that_cannot_be_looked_at_keeps_the_small_copy(older, monkeypatch):
    """Held by another program, it may be a copy that needs it."""
    _, man, _ = older
    other, real = two_copies(man), Manifest.load

    def held(path):
        if em.Path(path) == other:
            raise PermissionError(13, "in use", str(path))
        return real(path)

    with monkeypatch.context() as mp:
        mp.setattr(Manifest, "load", staticmethod(held))
        forensic.make(man)
    assert (man.parent / "j.reference").exists()


@pytest.mark.parametrize("what", ["another job", "damaged", "has its evidence"])
def test_a_key_file_that_has_no_use_for_the_small_copy_does_not_keep_it(older, film, what):
    _, man, _ = older
    other = two_copies(man)
    m = Manifest.load(other)
    if what == "damaged":
        other.write_text("{", encoding="utf-8")
    elif what == "another job":  # it names the file, but cannot open it
        m.key_hex = "09" * 32
        m.save(other)
    else:
        m.evidence = forensic.write(film[2], man.parent / "sent.evidence", m.key)
        m.save(other)
    forensic.make(man)
    assert not (man.parent / "j.reference").exists()


def test_without_its_film_it_is_measured_from_the_small_copy(older):
    src, man, read = older
    with_old_copy(man)
    src.unlink()
    forensic.make(man)
    assert read == [(b"the film, small", "fps=24000/1001")]
    assert sorted(p.name for p in man.parent.iterdir()) == ["j.evidence", "j.manifest.json"]


def test_another_file_where_the_film_was_never_becomes_the_jobs_evidence(older):
    src, man, read = older
    src.write_bytes(b"another film")
    before = man.read_bytes()
    with pytest.raises(OriginalDiffers):
        forensic.make(man)
    assert man.read_bytes() == before and read == []
    with_old_copy(man)
    forensic.make(man)
    assert read == [(b"the film, small", "fps=24000/1001")]


def test_a_film_picked_by_hand_is_the_one_checked(older, tmp_path):
    src, man, read = older
    with_old_copy(man)
    picked = tmp_path / "picked.mov"
    picked.write_bytes(b"another film")
    with pytest.raises(OriginalDiffers):
        forensic.make(man, picked)
    picked.write_bytes(src.read_bytes())
    src.unlink()
    forensic.make(man, picked)
    assert read == [(picked.read_bytes(), "fps=24/1")]


def test_a_film_replaced_while_it_is_measured_is_not_the_jobs(older, film, monkeypatch):
    src, man, _ = older
    before = man.read_bytes()

    def measure(*a, **k):
        src.write_bytes(b"another film, put there by an editor")
        return film[2]

    monkeypatch.setattr(forensic, "measure", measure)
    with pytest.raises(EvidenceNotMade, match="changed or replaced"):
        forensic.make(man)
    assert man.read_bytes() == before and [p.name for p in man.parent.iterdir()] == ["j.manifest.json"]


def test_a_key_file_that_changes_meanwhile_is_left_as_it_is(older, film, monkeypatch):
    _, man, _ = older

    def measure(*a, **k):
        d = json.loads(man.read_text())
        d["recipients"][0]["name"] = "Name Two"
        man.write_text(json.dumps(d))
        return film[2]

    monkeypatch.setattr(forensic, "measure", measure)
    with pytest.raises(RuntimeError, match="key file changed"):
        forensic.make(man)
    assert Manifest.load(man).recipients[0].name == "Name Two" and Manifest.load(man).evidence is None


def test_the_small_copy_stays_when_the_evidence_does_not_open(older, monkeypatch):
    _, man, _ = older
    with_old_copy(man)
    before = man.read_bytes()
    real = forensic.write

    def spoiled(film, path, key, run_id=None):
        field = real(film, path, key, run_id)
        path.write_bytes(b"a drive that lies")
        return field

    monkeypatch.setattr(forensic, "write", spoiled)
    with pytest.raises(EvidenceDamaged):
        forensic.make(man)
    assert (man.parent / "j.reference").exists() and man.read_bytes() == before, "and is still named"


def test_a_killed_maker_leaves_nothing_for_the_next_one(older):
    _, man, _ = older
    left = man.parent / "j.evidence.0a1b2c3d.tmp"
    others = [man.parent / "j.evidence.notes.tmp", man.parent / "other.j.evidence.0a1b2c3d.tmp"]
    for f in (left, *others):
        f.write_bytes(b"x")
    forensic.make(man)
    assert not left.exists() and all(f.exists() for f in others)


# ---------- what a trace uses ----------


def test_a_trace_reads_the_evidence_and_never_the_film(older):
    src, man, read = older
    forensic.make(man)
    read.clear()
    for there in (True, False):  # with the film still at hand, and gone
        if not there:
            src.unlink()
        forensic.find(man, Manifest.load(man), None, False, lambda s: None, None)
        assert read == [], f"film there: {there}"


def test_the_first_trace_of_an_older_job_saves_its_evidence_for_the_next(older):
    src, man, read = older

    def find():
        return forensic.find(man, Manifest.load(man), None, False, lambda s: None, None)

    find()
    src.unlink()
    find()
    assert len(read) == 1


def test_a_differing_film_serves_one_trace_and_never_becomes_the_evidence(older):
    src, man, read = older
    src.write_bytes(b"the film, saved again")
    before = man.read_bytes()
    forensic.find(man, Manifest.load(man), None, True, lambda s: None, None)
    assert read == [(b"the film, saved again", "fps=24/1")]
    assert man.read_bytes() == before and [p.name for p in man.parent.iterdir()] == ["j.manifest.json"]


def test_two_at_once_leave_one_whole_evidence(older, monkeypatch):
    """A sync and a trace measure the same older job: both end well, and what the key file names opens."""
    import threading
    from concurrent.futures import ThreadPoolExecutor

    _, man, _ = older
    with_old_copy(man)
    measured_, write = threading.Barrier(2), forensic.write
    measure = forensic.measure

    def together(*a, **k):
        got = measure(*a, **k)
        measured_.wait(10)
        return got

    def slowly(*a, **k):
        field = write(*a, **k)
        threading.Event().wait(0.3)
        return field

    monkeypatch.setattr(forensic, "measure", together)
    monkeypatch.setattr(forensic, "write", slowly)
    with ThreadPoolExecutor(2) as pool:
        both = [pool.submit(forensic.measured, man) for _ in range(2)]
        assert all(b.result()[1] for b in both)
    assert forensic.load(man)
    assert sorted(p.name for p in man.parent.iterdir()) == ["j.evidence", "j.manifest.json"]


def test_starting_to_measure_never_touches_what_another_is_saving(older, monkeypatch):
    _, man, _ = older
    replace = forensic.os.replace

    def started_meanwhile(a, b):
        with monkeypatch.context() as mp:
            mp.setattr(forensic, "from_film", lambda *a, **k: (_ for _ in ()).throw(Cancelled()))
            with pytest.raises(Cancelled):
                forensic.make(man)
        return replace(a, b)

    monkeypatch.setattr(forensic.os, "replace", started_meanwhile)
    assert forensic.make(man) and forensic.load(man)


@pytest.mark.parametrize("after", ["the film was found gone", "the small copy was found"])
def test_a_trace_takes_evidence_made_as_it_looked_for_the_film(older, film, monkeypatch, after):
    """A sync finishes, and removes the small copy, just as a trace of the same job turns to it."""
    src, man, _ = older
    with_old_copy(man)
    src.unlink()
    where = (forensic, "from_film") if after == "the film was found gone" else (ref, "opened")
    real = getattr(*where)

    def late(*a, **k):
        monkeypatch.setattr(*where, real)
        m = Manifest.load(man)
        m.evidence, m.reference = forensic.write(film[2], man.parent / "j.evidence", m.key), None
        m.save(man)
        (man.parent / "j.reference").unlink()
        return real(*a, **k)

    monkeypatch.setattr(*where, late)
    got, own = forensic.measured(man)
    assert own and same(got, film[2])


def test_a_trace_goes_on_when_the_key_file_was_changed_meanwhile(older, film, monkeypatch):
    """A sync named evidence that is still online: the film measured is the job's own all the same."""
    _, man, _ = older

    def measure(m, *a, **k):
        m.evidence = {"file": "j.evidence", "sha256": "0" * 64, "size": 5}
        m.save(man)
        return film[2]

    monkeypatch.setattr(forensic, "measure", measure)
    got, own = forensic.measured(man)
    assert own and same(got, film[2]) and Manifest.load(man).evidence["size"] == 5


def test_evidence_downloaded_while_the_film_was_measured_is_kept(older, film, monkeypatch):
    _, man, _ = older
    field = forensic.make(man)
    file = man.parent / "j.evidence"
    good = file.read_bytes()
    file.unlink()

    def measure(*a, **k):
        file.write_bytes(good)
        return film[2]

    monkeypatch.setattr(forensic, "measure", measure)
    assert forensic.make(man) == field and file.read_bytes() == good


def test_evidence_another_made_meanwhile_is_taken(older, film, monkeypatch):
    _, man, _ = older

    def measure(m, *a, **k):
        m.evidence = forensic.write(film[2], man.parent / "j.evidence", m.key)
        m.save(man)
        return film[2]

    monkeypatch.setattr(forensic, "measure", measure)
    assert forensic.make(man) == Manifest.load(man).evidence and forensic.load(man)


def test_a_trace_goes_on_when_the_evidence_cannot_be_saved(older, film, monkeypatch):
    _, man, read = older

    def denied(*a, **k):
        raise PermissionError("a read-only folder")

    monkeypatch.setattr(forensic, "write", denied)
    said = []
    got = forensic.find(man, Manifest.load(man), None, False, said.append, None)
    assert same(got, film[2]) and "read-only folder" in said[-1] and len(read) == 1, "measured once"


def test_evidence_lost_or_damaged_is_measured_again_only_while_the_film_is_there(older):
    src, man, read = older
    forensic.make(man)
    file = man.parent / "j.evidence"
    file.write_bytes(b"x")
    read.clear()

    def find():
        return forensic.find(man, Manifest.load(man), None, False, lambda s: None, None)

    find()
    assert len(read) == 1 and same(forensic.load(man), find()), "and saved again"
    assert file.read_bytes() == b"x", "beside what can't be shown to be this job's"
    file = man.parent / Manifest.load(man).evidence["file"]
    src.unlink()
    file.write_bytes(b"x")
    with pytest.raises(EvidenceDamaged):
        find()
    file.unlink()
    with pytest.raises(FileNotFoundError):
        find()


def test_a_copys_mark_shown_beside_a_leak_is_the_one_its_frames_were_given(film, tmp_path):
    """What "the mark given" shows of a person's copy, made from the key and the evidence alone, goes with
    what their copy's picture holds beyond the film's."""
    m, pictures, f = film
    man = tmp_path / "j.manifest.json"
    m.save(man)
    at = int(f.frames[4])
    given = dt.mark_given(man, f, at, "r001")
    code = dt.recipient_code(man, "r001")[at // 24]
    cells = forensic.Cells(m)
    whole = marked(pictures[at].astype(np.float32), m, at // 24, 1.2) - pictures[at]
    held = forensic.pt.to_grid(whole, cells.gw, cells.gh) * np.tensordot(
        code.astype(np.float32), forensic.pt.tile_windows(cells.gw, cells.gh, 2, 2), axes=1
    )
    assert np.corrcoef(given.ravel(), held.ravel())[0, 1] > 0.9
    assert dt.mark_given(man, f, at, "r999") is None and dt.mark_given(man, f, 10**6, "r001") is None


def test_a_key_file_that_cannot_be_written_costs_no_evidence(older, monkeypatch):
    """A full disk as the key file is saved: evidence that opened still opens, and none is left unnamed."""
    _, man, read = older

    def full(self, path, *a, **k):
        raise DiskFull(path.parent, 0)

    with monkeypatch.context() as mp:
        mp.setattr(Manifest, "save", full)
        with pytest.raises(DiskFull):
            forensic.make(man)
    assert [p.name for p in man.parent.iterdir()] == ["j.manifest.json"]
    field = forensic.make(man)
    assert forensic.make(man) == field and len(read) == 2, "evidence that opens is not made again"
