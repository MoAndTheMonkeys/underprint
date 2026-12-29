"""The online vault (underprint_app/vault.py) without video: its locks, its format, and what a sync sends,
fetches and never does. The bucket is on this computer (fake_bucket.py)."""

import errno
import hashlib
import io
import json
import shutil
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
from fake_bucket import FakeBucket
from stand_in import evidence, measures, save_evidence, some_track

from underprint import forensic, reference, sealed
from underprint.checks import checks_log
from underprint.embed import Manifest, Recipient
from underprint.progress import Cancelled
from underprint_app import s3, vault
from underprint_app.search import DiskMemo
from underprint_app.vault import Saved

PASS = "correct horse battery"


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr(s3, "PAUSES_S", ())
    monkeypatch.setattr(vault, "SCRYPT_N", 1 << 10)


@pytest.fixture
def fake():
    b = FakeBucket()
    yield b
    b.close()


@pytest.fixture
def conn(fake):
    return vault.Connection(fake.endpoint, fake.NAME, fake.KEY_ID, fake.SECRET)


@pytest.fixture
def access(conn):
    return vault.create(conn, PASS)[0]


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


def flip(path: Path) -> None:
    data = path.read_bytes()
    path.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))


@pytest.fixture
def pc(tmp_path, access):
    return Computer(tmp_path / "pc", access)


@pytest.fixture
def mac(tmp_path, access):
    return Computer(tmp_path / "mac", access)


# ---------- locks ----------


def test_the_passphrase_or_the_recovery_key_opens_it_and_nothing_else_does(conn):
    access, recovery = vault.create(conn, PASS)
    assert vault.sign_in(conn, PASS) == access
    assert vault.sign_in(conn, recovery) == access
    assert vault.sign_in(conn, f" {recovery.lower().replace('-', ' ')} ") == access, "as people type it"
    for wrong in ("correct horse batterz", "", recovery[:-1] + ("A" if recovery[-1] != "A" else "B")):
        with pytest.raises(vault.VaultError) as e:
            vault.sign_in(conn, wrong)
        assert e.value.why is vault.Why.WRONG_PASSPHRASE


def test_a_second_vault_never_replaces_the_first(conn, fake):
    vault.create(conn, PASS)
    before = dict(fake.objects)
    with pytest.raises(vault.VaultError) as e:
        vault.create(conn, "another passphrase")
    assert e.value.why is vault.Why.EXISTS and fake.objects == before


def test_a_bucket_that_holds_something_else_is_not_taken(conn, fake):
    fake.objects["photos/1.jpg"] = b"a picture"
    before = dict(fake.objects)
    with pytest.raises(vault.VaultError) as e:
        vault.create(conn, PASS)
    assert e.value.why is vault.Why.NOT_EMPTY and fake.objects == before
    assert "empty bucket" in vault.fault_words(e.value)


def test_a_short_passphrase_is_refused_before_anything_is_sent(conn, fake):
    with pytest.raises(vault.VaultError) as e:
        vault.create(conn, "short")
    assert e.value.why is vault.Why.WEAK and not fake.log


def test_the_sign_in_code_says_nothing_without_the_passphrase(conn):
    code = vault.sign_in_code(conn, PASS)
    assert vault.read_code(f"\n{code[:40]}\n{code[40:]} ", PASS) == conn
    assert conn.secret not in code and code != vault.sign_in_code(conn, PASS)
    with pytest.raises(vault.VaultError) as e:
        vault.read_code(code, "another passphrase")
    assert e.value.why is vault.Why.WRONG_PASSPHRASE
    for bad in ("", "hello", code[:-20], "underprint-online-9:AAAA"):
        with pytest.raises(vault.VaultError):
            vault.read_code(bad, PASS)


def test_an_empty_bucket_and_a_later_version_are_told_apart(conn, fake):
    with pytest.raises(vault.VaultError) as e:
        vault.sign_in(conn, PASS)
    assert e.value.why is vault.Why.NO_VAULT
    vault.create(conn, PASS)
    d = json.loads(fake.objects["vault.json"])
    fake.objects["vault.json"] = json.dumps(d | {"version": 2}).encode()
    with pytest.raises(vault.VaultError) as e:
        vault.sign_in(conn, PASS)
    assert e.value.why is vault.Why.LATER_VERSION


def test_a_changed_vault_file_cannot_ask_for_endless_work(conn, fake):
    vault.create(conn, PASS)
    d = json.loads(fake.objects["vault.json"])
    for slot in d["slots"]:
        slot["n"] = 1 << 40
    fake.objects["vault.json"] = json.dumps(d).encode()
    with pytest.raises(vault.VaultError) as e:
        vault.sign_in(conn, PASS)
    assert e.value.why is vault.Why.DAMAGED


def test_secrets_are_not_in_any_repr(conn, access):
    for text in (repr(conn), repr(access)):
        assert conn.secret not in text and access.key.hex() not in text and repr(access.key) not in text
    assert vault.Access.loads(access.dumps()) == access


# ---------- the format ----------


def test_an_object_opens_only_where_it_was_put(access):
    sealed = vault.seal(access, "tracks/a", b"data")
    assert vault.unseal(access, "tracks/a", sealed) == b"data"
    other = replace(access, vault_id="0" * 32)
    for who, name, data in (
        (access, "tracks/b", sealed),
        (access, "jobs/a", sealed),
        (other, "tracks/a", sealed),
        (access, "tracks/a", sealed[:-1] + bytes([sealed[-1] ^ 1])),
        (access, "tracks/a", b""),
    ):
        with pytest.raises(vault.VaultError) as e:
            vault.unseal(who, name, data)
        assert e.value.why is vault.Why.DAMAGED


def test_nothing_readable_goes_online(pc, fake):
    pc.job("Secret Film", key=b"\x01" * 32)
    DiskMemo(pc.cache).put_track("a" * 64, "fps=24/1", np.ones((2, 240)))
    checks_log(pc.jobs[0].manifest).write_text('{"suspect": "leak of Name One.mp4"}\n', encoding="utf-8")
    pc.sync()
    everything = b"".join(k.encode() + v for k, v in fake.objects.items()) + repr(fake.log).encode()
    for word in (
        b"Secret",
        b"Name One",
        b"\x01" * 16,
        b"01" * 16,
        b"film.mp4",
        b"leak",
        b"c" * 64,
        b"a" * 64,
    ):
        assert word not in everything, word


# ---------- a job on another computer ----------


def test_a_job_made_on_one_computer_is_on_the_other_with_its_track_and_checks(pc, mac, fake):
    path = pc.job()
    track = np.arange(480.0).reshape(2, 240)
    DiskMemo(pc.cache).put_track("a" * 64, "fps=24/1", track)
    checks_log(path).write_text('{"date": "1", "verdict": "match"}\n', encoding="utf-8")
    sent = pc.sync()
    assert sent.saved == {path: Saved.COMPLETE} and not sent.pulled and not sent.problems
    got = mac.sync()
    (p,) = got.pulled
    assert p.manifest.is_relative_to(mac.online) and p.manifest.name == "Film.manifest.json"
    assert p.manifest.read_text(encoding="utf-8") == path.read_text(encoding="utf-8")
    assert p.created == "2026-12-25T10:00:00+03:00" and got.saved == {p.manifest: Saved.COMPLETE}
    assert checks_log(p.manifest).read_text(encoding="utf-8") == checks_log(path).read_text(encoding="utf-8")
    memo = DiskMemo(mac.cache)
    m = Manifest.load(p.manifest)
    assert np.array_equal(memo.known_track(m.source_sha256, m.chain), track)
    assert not any(k.startswith("evidence/") and m == "GET" for m, k in fake.log), (
        "no evidence is fetched for a list"
    )
    vault.fetch_evidence(mac.access, p.manifest)
    assert (p.manifest.parent / "Film.evidence").read_bytes() == (pc.keys / "Film.evidence").read_bytes()


def test_a_sync_with_nothing_new_sends_nothing(pc, mac, fake):
    pc.job()
    for who in (pc, mac, pc):  # the third: the first computer keeps the film's track, as a search asks for it
        who.sync()
    for who in (pc, mac):
        fake.log.clear()
        got = who.sync()
        assert not got.pulled and {m for m, _ in fake.log} == {"GET"}
        assert all(k.startswith("?") for _, k in fake.log), "only lists are read"


def test_two_jobs_of_one_name_from_two_computers_are_both_kept(pc, mac):
    a, b = pc.job(key=b"1" * 32), mac.job(key=b"2" * 32)
    pc.sync()
    mac.sync()
    pc.sync()
    assert {Manifest.load(j.manifest).key_hex for j in pc.jobs} == {(b"1" * 32).hex(), (b"2" * 32).hex()}
    assert {Manifest.load(j.manifest).key_hex for j in mac.jobs} == {(b"1" * 32).hex(), (b"2" * 32).hex()}
    assert Manifest.load(a).key_hex == (b"1" * 32).hex() and Manifest.load(b).key_hex == (b"2" * 32).hex()


def test_a_job_is_listed_only_after_its_evidence_is_there(pc, mac, fake):
    path = pc.job()
    fake.fail = lambda m, k, q: 403 if m == "PUT" and k.startswith("evidence/") else None
    got = pc.sync()
    assert got.saved == {path: Saved.NOT_YET} and got.problems
    assert not any(k.startswith("jobs/") for k in fake.objects) and not mac.sync().pulled
    fake.fail = lambda m, k, q: None
    assert pc.sync().saved == {path: Saved.COMPLETE} and mac.sync().pulled


def test_damaged_or_missing_evidence_is_never_said_to_be_saved(pc, fake):
    path = pc.job()
    flip(pc.keys / "Film.evidence")
    assert pc.sync().saved == {path: Saved.NOT_YET}
    (pc.keys / "Film.evidence").unlink()
    assert pc.sync().saved == {path: Saved.NOT_YET} and not any(
        k.startswith("evidence/") for k in fake.objects
    )


def test_a_job_with_no_evidence_is_saved_as_its_key_alone_and_a_later_one_replaces_it(pc, mac, fake):
    path = pc.job(evidence=False)
    assert pc.sync().saved == {path: Saved.KEY_ONLY}
    (p,) = mac.sync().pulled
    assert Manifest.load(p.manifest).evidence is None
    first = dict(fake.objects)
    pc.jobs.clear()
    pc.job()
    assert pc.sync().saved == {path: Saved.COMPLETE}
    again = mac.sync()
    assert not again.pulled and again.saved == {p.manifest: Saved.COMPLETE}
    assert Manifest.load(p.manifest).evidence == Manifest.load(path).evidence is not None
    assert all(fake.objects[k] == v for k, v in first.items()), "nothing online is written over"
    assert not [m for m, _ in fake.log if m == "DELETE"]


def test_checks_made_on_both_computers_meet_once_each(pc, mac):
    path = pc.job()
    pc.sync()
    p = mac.sync().pulled[0].manifest
    checks_log(path).write_text('{"date": "1"}\n', encoding="utf-8")
    checks_log(p).write_text('{"date": "2"}\n', encoding="utf-8")
    for who in (pc, mac, pc, mac):
        who.sync()
    for f in (path, p):
        assert sorted(checks_log(f).read_text(encoding="utf-8").splitlines()) == [
            '{"date": "1"}',
            '{"date": "2"}',
        ]


def test_a_job_taken_out_here_stays_out_here_and_stays_online(pc, mac, fake):
    pc.job()
    pc.sync()
    p = mac.sync().pulled[0]
    before = dict(fake.objects)
    mac.jobs.clear()
    shutil.rmtree(p.manifest.parent)
    assert not mac.sync().pulled and fake.objects == before


def test_one_unreadable_job_online_is_its_own_problem(pc, mac, fake):
    pc.job("One", key=b"1" * 32)
    pc.job("Two", key=b"2" * 32)
    pc.sync()
    bad = next(k for k in fake.objects if k.startswith("jobs/"))
    fake.objects[bad] = b"not ours"
    got = mac.sync()
    assert len(got.pulled) == 1 and len(got.problems) == 1


def test_a_job_name_from_online_never_leaves_its_folder(pc, mac):
    path = pc.job()
    m = Manifest.load(path)
    m.job = "..\\..\\evil/../x"
    m.save(path)
    pc.sync()
    (p,) = mac.sync().pulled
    assert p.manifest.resolve().is_relative_to(mac.online.resolve()) and p.manifest.exists()


def test_fetched_evidence_that_is_not_the_jobs_is_not_kept(pc, mac, fake):
    pc.job()
    pc.sync()
    p = mac.sync().pulled[0].manifest
    name = next(k for k in fake.objects if k.startswith("evidence/"))
    fake.objects[name] = bytes(len(fake.objects[name]))
    with pytest.raises(s3.BucketError) as e:
        vault.fetch_evidence(mac.access, p)
    assert e.value.why is s3.Why.DAMAGED
    assert [f.name for f in p.parent.iterdir()] == [p.name]


def test_a_job_fetched_by_a_sync_that_was_then_cut_off_is_still_brought_to_the_list(pc, mac, fake):
    pc.job("One", b"1" * 32)
    pc.job("Two", b"2" * 32)
    pc.sync()
    got = []

    def watch(method, key, _query):
        if method == "GET" and key.startswith("jobs/"):
            got.append(key)

    fake.fail = watch
    with pytest.raises(Cancelled):
        vault.sync(vault.SyncRequest(mac.access, (), mac.cache, mac.online), cancel=Stop(got))
    fake.fail = lambda m, k, q: None
    assert len(mac.sync().pulled) == 2, "the first one too, which the window never heard of"
    mac.sync()
    assert not mac.sync().pulled


class Stop:
    """Cancels as soon as one job was fetched."""

    def __init__(self, got):
        self.got = got

    def is_set(self) -> bool:
        return len(self.got) >= 1


def test_the_recovery_key_opens_a_vault_whose_passphrase_slot_is_damaged(conn, fake):
    access, recovery = vault.create(conn, PASS)
    d = json.loads(fake.objects["vault.json"])
    d["slots"][0]["nonce"] = "not hex"
    fake.objects["vault.json"] = json.dumps(d).encode()
    assert vault.sign_in(conn, recovery) == access
    with pytest.raises(vault.VaultError) as e:
        vault.sign_in(conn, PASS)
    assert e.value.why is vault.Why.DAMAGED


def test_a_code_made_with_the_recovery_key_opens_however_it_is_typed(conn):
    recovery = vault.create(conn, PASS)[1]
    code = vault.sign_in_code(conn, recovery)
    assert vault.read_code(code, recovery.lower().replace("-", " ")) == conn


def test_an_older_key_file_in_the_keys_folder_learns_of_the_evidence_online(pc, mac, tmp_path):
    path = pc.job(evidence=False)
    late = Computer(tmp_path / "late", pc.access)
    here = late.keys / "Film.manifest.json"
    m = Manifest.load(path)
    m.source = "another place/film.mp4"
    m.save(here)
    late.jobs.append(vault.LocalJob(here, "x"))
    pc.jobs.clear()
    pc.job()
    pc.sync()
    assert late.sync().saved[here] is Saved.COMPLETE
    assert Manifest.load(here).evidence == Manifest.load(path).evidence is not None
    assert Manifest.load(here).source == "another place/film.mp4", "only the evidence is taken"
    assert forensic.load(here), "signing out would cost it"
    assert Manifest.load(mac.sync().pulled[0].manifest).evidence, "and does not take its place there"


def test_the_track_goes_online_from_the_evidence_itself(pc, mac):
    path = pc.job(evidence=False)
    save_evidence(path, track := some_track())
    pc.sync()
    m = Manifest.load(mac.sync().pulled[0].manifest)
    assert np.allclose(DiskMemo(mac.cache).known_track(m.source_sha256, m.chain), track)


# ---------- no film online, and none kept ----------


def test_only_numbers_go_online_never_the_film_a_copy_or_a_small_version(pc, fake, monkeypatch):
    (pc.root / "film.mp4").write_bytes(b"THE FILM" * 1000)
    (pc.root / "Film_r001.mp4").write_bytes(b"THE COPY" * 1000)
    measures(monkeypatch)
    pc.job(evidence=False, film=hashlib.sha256(b"THE FILM" * 1000).hexdigest())
    assert set(pc.sync().saved.values()) == {Saved.COMPLETE}, "measured, once, as the film was at hand"
    kinds = {k.split("/")[0] for k in fake.objects}
    assert kinds == {"vault.json", "jobs", "evidence", "tracks"}
    assert not any(b"THE FILM" in v or b"THE COPY" in v for v in fake.objects.values())


def test_what_0_15_kept_of_a_film_online_is_measured_then_deleted(pc, mac, fake, monkeypatch):
    """0.15 put a small encrypted copy of each film online. The first computer to sync measures it, from
    its own file or the one online, puts the evidence there and removes the film: here and online."""
    path = pc.older_job()
    ref = Manifest.load(path).reference
    fake.objects[f"refs/{ref['sha256']}"] = (pc.keys / "Film.reference").read_bytes()
    access, id_ = pc.access, vault._id(pc.access, "job", Manifest.load(path).key_hex)
    name = f"jobs/{id_}/000001"
    data = json.dumps(dict(key_file=path.read_text(encoding="utf-8"), created="x")).encode()
    fake.objects[name] = vault.seal(access, name, data)  # as 0.15 left it
    films = []
    read = measures(monkeypatch, lambda film, chain: films.append(film.read_bytes()) or some_track())

    (p,) = mac.sync().pulled  # another computer, with nothing of the job but what is online
    assert mac.sync().saved == {p.manifest: Saved.COMPLETE}
    assert films == [b"a small film"] and len(read) == 1
    assert (
        not any(k.startswith("refs/") for k in fake.objects) and Manifest.load(p.manifest).reference is None
    )
    assert sorted(f.name for f in p.manifest.parent.iterdir()) == ["Film.evidence", "Film.manifest.json"]
    assert mac.sync().saved == {p.manifest: Saved.COMPLETE}


def test_an_older_jobs_film_is_not_deleted_online_before_its_evidence_is_there(pc, fake, monkeypatch):
    path = pc.older_job()
    name = f"refs/{Manifest.load(path).reference['sha256']}"
    fake.objects[name] = (pc.keys / "Film.reference").read_bytes()
    measures(monkeypatch)
    fake.fail = lambda m, k, q: 403 if m == "PUT" and k.startswith("evidence/") else None
    assert pc.sync().saved == {path: Saved.NOT_YET} and name in fake.objects
    fake.fail = lambda m, k, q: None
    assert pc.sync().saved == {path: Saved.COMPLETE}
    assert name in fake.objects, "no key file online names it, so nothing proves whose it is"


def as_0_15_left_it(pc, fake, path: Path, **reference) -> str:
    """The job online with its key file as it is here, and the small copy of its film: that one's name."""
    m = Manifest.load(path)
    old = f"refs/{m.reference['sha256']}"
    fake.objects[old] = (path.parent / m.reference["file"]).read_bytes()
    m.reference |= reference
    m.save(sent := path.with_name("sent.json"))
    name = f"jobs/{vault._id(pc.access, 'job', m.key_hex)}/000001"
    data = json.dumps(dict(key_file=sent.read_text(encoding="utf-8"), created="x")).encode()
    fake.objects[name] = vault.seal(pc.access, name, data)
    sent.unlink()
    return old


def test_a_film_copy_online_goes_only_if_it_opens_with_the_key_of_the_job_that_names_it(
    pc, tmp_path, fake, monkeypatch
):
    """A key file can be edited to name another job's copy, which another computer may still need."""
    other = Computer(tmp_path / "other", pc.access)
    theirs = as_0_15_left_it(other, fake, other.older_job(key=b"o" * 32))
    path = pc.older_job()
    mine = as_0_15_left_it(pc, fake, path, sha256=theirs.removeprefix("refs/"))
    measures(monkeypatch)
    assert pc.sync().saved[path] is Saved.COMPLETE
    assert theirs in fake.objects and mine in fake.objects


def test_what_underprint_did_not_put_in_the_bucket_is_never_deleted(pc, fake, monkeypatch):
    """refs/ is a common name: a Git remote kept in a bucket has one."""
    path = pc.older_job()
    old = as_0_15_left_it(pc, fake, path)
    theirs = {
        "refs/heads/main": b"1234",
        "refs/tags/v1": b"",
        f"refs/{'a' * 64}": b"someone else's file, named by its SHA-256",
        f"refs/{'b' * 64}": b"",
    }
    fake.objects |= theirs
    measures(monkeypatch)
    assert pc.sync().saved == {path: Saved.COMPLETE}
    pc.sync()
    assert old not in fake.objects and {k: fake.objects.get(k) for k in theirs} == theirs


@pytest.mark.parametrize("own_folder", [True, False])
@pytest.mark.parametrize("bad", ["damaged", "missing"])
def test_evidence_made_here_replaces_what_is_no_good_online(
    pc, mac, tmp_path, fake, monkeypatch, own_folder, bad
):
    save_evidence(pc.job(evidence=False))
    pc.sync()
    name = f"evidence/{Manifest.load(pc.jobs[0].manifest).evidence['sha256']}"
    if bad == "damaged":
        fake.objects[name] = bytes(len(fake.objects[name]))
    else:
        del fake.objects[name]
    late = Computer(tmp_path / "late", pc.access)
    if own_folder:
        late.keys = late.online / "a job"
        late.keys.mkdir(parents=True)
    path = late.older_job()
    measures(monkeypatch)
    assert late.sync().saved == {path: Saved.COMPLETE}
    assert forensic.load(path) and not (late.keys / "Film.reference").exists()
    there = mac.sync().pulled[0].manifest
    vault.fetch_evidence(mac.access, there)
    assert forensic.load(there), "every other computer gets the good one"


def test_damaged_evidence_is_never_taken_for_a_pulled_job_whose_film_is_online(pc, mac, fake, monkeypatch):
    """The other computer listed the job when 0.15 had put its film online, and never fetched that film."""
    path = pc.older_job()
    ref = f"refs/{Manifest.load(path).reference['sha256']}"
    measures(monkeypatch, broken)
    pc.sync()
    fake.objects[ref] = (pc.keys / "Film.reference").read_bytes()
    (there,) = mac.sync().pulled
    measures(monkeypatch)
    fake.fail = lambda m, k, q: 403 if m == "DELETE" else None
    pc.sync()
    fake.fail = lambda m, k, q: None
    name = f"evidence/{Manifest.load(path).evidence['sha256']}"
    fake.objects[name] = bytes(len(fake.objects[name]))
    assert mac.sync().saved == {there.manifest: Saved.COMPLETE}
    assert forensic.load(there.manifest) and ref not in fake.objects


def test_evidence_made_anew_elsewhere_takes_the_old_ones_place(pc, mac, fake, monkeypatch):
    save_evidence(path := pc.job(evidence=False))
    pc.sync()
    (there,) = mac.sync().pulled
    vault.fetch_evidence(mac.access, there.manifest)
    save_evidence(path)
    pc.sync()
    mac.sync()
    assert forensic.status(there.manifest) is not forensic.Status.SAVED, "the old file is not the job's"
    vault.fetch_evidence(mac.access, there.manifest)
    assert forensic.load(there.manifest)


@pytest.mark.parametrize("how", ["fetched", "synced"])
def test_evidence_brought_down_never_replaces_another_jobs_file(pc, tmp_path, monkeypatch, how):
    """Whatever the file is called: it takes a free name, and the key file says so."""
    sent = pc.job()
    pc.sync()
    late = Computer(tmp_path / "late", pc.access)
    path = late.older_job() if how == "synced" else late.job()
    theirs = late.keys / "Film.evidence"
    if how == "fetched":
        shutil.copy(sent, path)
    forensic.write(evidence(Manifest.load(sent), some_track(9)), theirs, b"o" * 32)
    before = theirs.read_bytes()
    measures(monkeypatch, broken)
    if how == "fetched":
        vault.fetch_evidence(late.access, path)
    else:
        assert late.sync().saved == {path: Saved.COMPLETE}
    assert theirs.read_bytes() == before
    assert forensic.load(path) and Manifest.load(path).evidence["file"] != "Film.evidence"
    assert late.sync().saved == {path: Saved.COMPLETE} == late.sync().saved


def full(*_a, **_k):
    raise OSError(errno.ENOSPC, "No space left on device")


def test_a_film_copy_online_outlives_evidence_that_is_another_jobs(pc, tmp_path, fake, monkeypatch):
    """A key file can be edited to name another job's evidence, which is online whole: it proves nothing of
    this job, whose film copy is all there is to measure."""
    other = Computer(tmp_path / "other", pc.access)
    field = Manifest.load(other.job("Other", key=b"o" * 32)).evidence
    other.sync()
    path = pc.older_job()
    film = as_0_15_left_it(pc, fake, path)
    m = Manifest.load(path)
    m.evidence, m.reference = field, None
    m.save(path)
    assert pc.sync().saved[path] is Saved.NOT_YET
    assert film in fake.objects


def test_a_key_file_that_cannot_be_written_keeps_its_evidence(pc, mac, monkeypatch):
    """The disk fills up as the evidence another computer made anew is taken."""
    path = pc.job()
    pc.sync()
    (there,) = mac.sync().pulled
    vault.fetch_evidence(mac.access, there.manifest)
    save_evidence(path)
    pc.sync()
    real = vault._write
    monkeypatch.setattr(vault, "_write", lambda p, text: full() if p == there.manifest else real(p, text))
    assert mac.sync().saved == {there.manifest: Saved.NOT_YET}
    assert forensic.load(there.manifest), "the key file and the evidence are as they were"
    monkeypatch.setattr(vault, "_write", real)
    assert mac.sync().saved == {there.manifest: Saved.COMPLETE}
    assert Manifest.load(there.manifest).evidence == Manifest.load(path).evidence


def test_a_key_file_changed_during_a_download_keeps_the_change(pc, monkeypatch):
    """Its evidence takes a free name, which is all that changes in the key file as it is by then."""
    path = pc.job()
    pc.sync()
    (pc.keys / "Film.evidence").write_bytes(b"someone else's file")
    real = vault._bring

    def bring(*a, **k):
        real(*a, **k)
        m = Manifest.load(path)
        m.recipients[0].name = "Name Changed"
        m.save(path)

    monkeypatch.setattr(vault, "_bring", bring)
    vault.fetch_evidence(pc.access, path)
    assert Manifest.load(path).recipients[0].name == "Name Changed" and forensic.load(path)


@pytest.mark.parametrize("saves", [True, False])
def test_a_download_for_one_copy_of_a_key_file_costs_no_other_copy_its_evidence(pc, monkeypatch, saves):
    """Two copies of one job's key file lie side by side, each with evidence of its own, of one name."""
    path = pc.job()
    pc.sync()
    old = path.with_name("Film as sent.manifest.json")
    shutil.copy(path, old)
    save_evidence(path)  # made anew: the file of that name is no longer the older copy's
    before = sorted(f.name for f in pc.keys.iterdir())
    if saves:
        vault.fetch_evidence(pc.access, old)
        assert forensic.load(old)
    else:
        with monkeypatch.context() as mp:
            mp.setattr(Manifest, "save", full)
            with pytest.raises(OSError):
                vault.fetch_evidence(pc.access, old)
        assert sorted(f.name for f in pc.keys.iterdir()) == before
    assert forensic.load(path)


@pytest.mark.parametrize("copied", [True, False])
def test_older_evidence_stays_while_another_copy_of_the_key_file_names_it(pc, mac, copied):
    """The job's evidence was made anew on the first computer, and the second takes it at its next sync."""
    path = pc.job()
    pc.sync()
    theirs = mac.sync().pulled[0].manifest
    vault.fetch_evidence(mac.access, theirs)
    older = theirs.parent / Manifest.load(theirs).evidence["file"]
    other = theirs.with_name("Film as sent.manifest.json")
    if copied:
        shutil.copy(theirs, other)
    m = Manifest.load(path)
    (path.parent / m.evidence["file"]).unlink()
    m.evidence = None
    m.save(path)
    save_evidence(path)
    pc.sync()
    mac.sync()
    assert Manifest.load(theirs).evidence == Manifest.load(path).evidence, "it took the new one"
    if copied:
        assert forensic.load(other)
    else:
        assert not older.exists(), "nothing names it"


def test_a_file_another_program_holds_is_passed_by(pc, tmp_path, monkeypatch):
    """It lies where the evidence would, and can't be read now: the evidence takes a free name."""
    pc.job()
    pc.sync()
    late = Computer(tmp_path / "late", pc.access)
    path = late.job(evidence=False)
    (held := late.keys / "Film.evidence").write_bytes(b"someone else's file")
    real = vault.sha256

    def sha256(p, *a):
        if Path(p) == held:
            raise PermissionError(errno.EACCES, "in use by another program")
        return real(p, *a)

    monkeypatch.setattr(vault, "sha256", sha256)
    assert late.sync().saved == {path: Saved.COMPLETE}
    assert forensic.load(path) and held.read_bytes() == b"someone else's file"


def test_the_evidence_checked_is_the_evidence_sent(pc, fake, monkeypatch):
    """The file changes as soon as it is checked."""
    path = pc.job()
    size, real, sending = Manifest.load(path).evidence["size"], forensic.read, s3.Bucket.upload

    def spoil():
        (pc.keys / "Film.evidence").write_bytes(bytes(size))

    monkeypatch.setattr(forensic, "read", lambda *a: (real(*a), spoil())[0])
    monkeypatch.setattr(s3.Bucket, "upload", lambda *a, **k: (spoil(), sending(*a, **k))[1])
    pc.sync()
    sent = {k: v for k, v in fake.objects.items() if k.startswith("evidence/")}
    assert sent and all(k == f"evidence/{hashlib.sha256(v).hexdigest()}" for k, v in sent.items())


def test_evidence_online_that_is_another_jobs_is_not_taken(pc, tmp_path, monkeypatch):
    path = pc.job()
    pc.job("Other", key=b"o" * 32)
    pc.sync()
    m = Manifest.load(path)
    m.evidence = Manifest.load(pc.jobs[1].manifest).evidence
    m.save(path)
    pc.sync()
    late = Computer(tmp_path / "late", pc.access)
    here = late.job(evidence=False)
    late.sync()
    assert Manifest.load(here).evidence is None


def test_a_new_name_for_evidence_on_one_computer_costs_no_other_its_own(pc, mac, fake):
    """The key file that says the new name goes online; the evidence is the same, and is already here."""
    path = pc.job()
    pc.sync()
    (there,) = mac.sync().pulled
    vault.fetch_evidence(mac.access, there.manifest)
    (pc.keys / "Film.evidence").write_bytes(b"spoiled from its first byte")
    vault.fetch_evidence(pc.access, path)
    assert Manifest.load(path).evidence["file"] != "Film.evidence" and forensic.load(path)
    pc.sync()
    mac.sync()
    assert forensic.load(there.manifest)
    fake.log.clear()
    pc.sync()
    mac.sync()
    assert {m for m, _ in fake.log} == {"GET"}, "and the two agree"


def test_a_key_file_that_names_another_file_as_its_evidence_sends_nothing(pc, fake):
    """A key file can be edited, and can state any size and SHA-256: a document beside it, say."""
    path = pc.job()
    (pc.keys / "contract.pdf").write_bytes(b"a private contract")
    m = Manifest.load(path)
    m.evidence = dict(file="contract.pdf", sha256=hashlib.sha256(b"a private contract").hexdigest(), size=18)
    m.save(path)
    got = pc.sync()
    assert got.saved == {path: Saved.NOT_YET} and "is not this job's" in got.problems[0]
    assert not any(b"a private contract" in v for v in fake.objects.values())


def test_a_download_leaves_the_small_copy_another_copy_of_the_key_file_needs(pc, tmp_path, monkeypatch):
    pc.job()
    pc.sync()
    late = Computer(tmp_path / "late", pc.access)
    path = late.older_job()
    other = path.with_name("Film as sent.manifest.json")
    other.write_bytes(path.read_bytes())
    measures(monkeypatch, broken)
    assert late.sync().saved == {path: Saved.COMPLETE}
    assert forensic.load(path) and (late.keys / "Film.reference").exists()


@pytest.mark.parametrize("file", ["notes.txt", "other.reference"])
def test_a_download_costs_nobody_a_file_named_as_the_small_copy(pc, tmp_path, monkeypatch, file):
    pc.job()
    pc.sync()
    late = Computer(tmp_path / "late", pc.access)
    path = late.older_job()
    (late.keys / "Film.reference").unlink()
    blob = io.BytesIO()
    sealed.seal(reference.KIND, [b"another job's film"], blob, b"o" * 32)
    theirs = late.keys / file
    theirs.write_bytes(b"notes" if file == "notes.txt" else blob.getvalue())
    m = Manifest.load(path)
    m.reference |= {"file": file, "sha256": hashlib.sha256(theirs.read_bytes()).hexdigest()}
    m.save(path)
    before = theirs.read_bytes()
    measures(monkeypatch, broken)
    assert late.sync().saved == {path: Saved.COMPLETE}
    assert forensic.load(path) and theirs.read_bytes() == before


def test_a_download_never_replaces_evidence_made_meanwhile(pc, monkeypatch):
    save_evidence(path := pc.job(evidence=False))
    pc.sync()
    real = vault._bring

    def bring(*a, **k):
        save_evidence(path)
        real(*a, **k)

    monkeypatch.setattr(vault, "_bring", bring)
    vault.fetch_evidence(pc.access, path)
    assert forensic.load(path)


def test_evidence_mended_online_is_taken_at_a_later_sync(pc, tmp_path, fake, monkeypatch):
    save_evidence(pc.job(evidence=False))
    pc.sync()
    name = f"evidence/{Manifest.load(pc.jobs[0].manifest).evidence['sha256']}"
    good = fake.objects[name]
    late = Computer(tmp_path / "late", pc.access)
    path = late.older_job()
    measures(monkeypatch, broken)
    fake.objects[name] = bytes(len(good))
    assert late.sync().saved == {path: Saved.KEY_ONLY} and (late.keys / "Film.reference").exists()
    fake.objects[name] = good
    assert late.sync().saved == {path: Saved.COMPLETE} and forensic.load(path)
    assert sorted(f.name for f in late.keys.iterdir()) == ["Film.evidence", "Film.manifest.json"]


def test_evidence_a_trace_made_during_the_download_is_kept(pc, tmp_path, monkeypatch):
    save_evidence(pc.job(evidence=False))
    pc.sync()
    late = Computer(tmp_path / "late", pc.access)
    path = late.older_job()
    measures(monkeypatch)
    real = vault._bring

    def bring(bucket, name, about, to, *a, **k):
        if name.startswith("evidence/"):
            forensic.make(path)
        real(bucket, name, about, to, *a, **k)

    monkeypatch.setattr(vault, "_bring", bring)
    late.sync()
    assert forensic.load(path)


def test_a_sync_removes_a_small_copy_that_was_in_use(pc, monkeypatch):
    path = pc.older_job()
    small = (pc.keys / "Film.reference").read_bytes()
    measures(monkeypatch)
    pc.sync()
    (pc.keys / "Film.reference").write_bytes(small)  # as one that could not be removed is left
    assert pc.sync().saved == {path: Saved.COMPLETE}
    assert not (pc.keys / "Film.reference").exists()


def test_a_film_online_that_a_job_still_needs_is_left(pc, mac, fake, monkeypatch):
    """A job of another computer whose evidence cannot be made here keeps its film for the one that can."""
    path = pc.older_job()
    ref = f"refs/{Manifest.load(path).reference['sha256']}"
    fake.objects[ref] = (pc.keys / "Film.reference").read_bytes()
    measures(monkeypatch, broken)
    pc.sync()
    mac.sync()
    mac.job("Other", key=b"o" * 32)
    mac.sync()
    assert ref in fake.objects


def test_a_job_measured_on_one_computer_is_not_measured_again_on_another(pc, tmp_path, fake, monkeypatch):
    late = Computer(tmp_path / "late", pc.access)
    pc.older_job()
    path = late.older_job()
    read = measures(monkeypatch)
    pc.sync()
    assert late.sync().saved == {path: Saved.COMPLETE} and len(read) == 1
    assert sum(k.startswith("evidence/") for k in fake.objects) == 1
    assert sorted(f.name for f in late.keys.iterdir()) == ["Film.evidence", "Film.manifest.json"]


def broken(film, chain):
    raise ValueError("a film that can't be read")


@pytest.mark.parametrize("own_folder", [True, False])
@pytest.mark.parametrize("arrives", [True, False])
def test_a_small_copy_here_goes_only_for_evidence_that_is_here(
    pc, tmp_path, fake, monkeypatch, own_folder, arrives
):
    """This computer cannot measure its small copy; another put the job's evidence online."""
    late = Computer(tmp_path / "late", pc.access)
    if own_folder:
        late.keys = late.online / "a job"
        late.keys.mkdir(parents=True)
    path = late.older_job()
    before = path.read_bytes()
    save_evidence(pc.job(evidence=False))
    pc.sync()
    measures(monkeypatch, broken)
    if not arrives:
        fake.fail = lambda m, k, q: 403 if m == "GET" and k.startswith("evidence/") else None
    got = late.sync()
    fake.fail = lambda m, k, q: None
    files = sorted(f.name for f in late.keys.iterdir())
    if arrives:
        assert got.saved[path] is Saved.COMPLETE and files == ["Film.evidence", "Film.manifest.json"]
        assert forensic.load(path) and Manifest.load(path).reference is None
    else:
        assert got.saved[path] is Saved.NOT_YET and files == ["Film.manifest.json", "Film.reference"]
        assert path.read_bytes() == before


@pytest.mark.parametrize("whole_here", [True, False])
def test_damaged_evidence_online_never_costs_a_job_its_film(pc, fake, monkeypatch, whole_here):
    path = pc.older_job()
    old = path.read_text(encoding="utf-8")
    ref = f"refs/{Manifest.load(path).reference['sha256']}"
    small = (pc.keys / "Film.reference").read_bytes()
    measures(monkeypatch)
    pc.sync()
    e = Manifest.load(path).evidence
    good = fake.objects[f"evidence/{e['sha256']}"]
    fake.objects[f"evidence/{e['sha256']}"] = bytes(len(good))  # the right size, not the right bytes
    fake.objects[ref] = small
    name = f"jobs/{vault._id(pc.access, 'job', Manifest.load(path).key_hex)}/000001"
    data = json.dumps(dict(key_file=old, created="x")).encode()
    fake.objects[name] = vault.seal(pc.access, name, data)
    if not whole_here:
        (pc.keys / e["file"]).unlink()
    got = pc.sync()
    if whole_here:
        assert got.saved == {path: Saved.COMPLETE} and ref not in fake.objects
        assert fake.objects[f"evidence/{e['sha256']}"] == good
    else:
        assert got.saved == {path: Saved.NOT_YET} and ref in fake.objects


def test_a_job_whose_film_cannot_be_measured_keeps_everything_it_has(pc, fake, monkeypatch):
    path = pc.older_job()
    measures(monkeypatch, broken)
    got = pc.sync()
    assert got.saved == {path: Saved.KEY_ONLY} and "can't be read" in got.problems[0]
    assert (pc.keys / "Film.reference").exists() and Manifest.load(path).reference is not None


def test_a_key_file_changed_while_its_film_is_measured_holds_back_no_other_job(pc, fake, monkeypatch):
    path = pc.older_job()

    def changes(film, chain):
        path.write_bytes(path.read_bytes() + b"\n")
        return some_track()

    measures(monkeypatch, changes)
    got = pc.sync()
    assert "key file changed" in got.problems[0] and set(got.saved) == {path}


def test_a_damaged_check_online_holds_back_neither_its_job_nor_the_other_checks(pc, mac, fake):
    path = pc.job()
    checks_log(path).write_text('{"a": 1}\n{"a": 2}\n', encoding="utf-8")
    pc.sync()
    bad = next(k for k in fake.objects if k.startswith("checks/"))
    fake.objects[bad] = b"noise"
    got = mac.sync()
    assert len(got.pulled) == 1 and got.problems
    assert len(checks_log(got.pulled[0].manifest).read_text(encoding="utf-8").splitlines()) == 1


def test_evidence_made_while_a_sync_sends_another_job_goes_up_at_the_next_one(pc, mac, fake):
    second = pc.job("Second", b"2" * 32, evidence=False)
    pc.sync()
    pc.jobs.clear()
    pc.job("First", b"1" * 32)
    pc.jobs.append(vault.LocalJob(second, "x"))
    made = []

    def make_evidence_now(method, key, _query):
        if method == "PUT" and key.startswith("evidence/") and not made:
            made.append(1)
            jobs = list(pc.jobs)
            pc.job("Second", b"2" * 32)
            pc.jobs[:] = jobs

    fake.fail = make_evidence_now
    pc.sync()
    assert made
    assert pc.sync().saved[second] is Saved.COMPLETE
    got = {Manifest.load(p.manifest).job: Manifest.load(p.manifest) for p in mac.sync().pulled}
    assert got["Second"].evidence is not None, "what is said to be online is online"


def test_a_damaged_track_online_hides_no_job(pc, mac, fake):
    m = Manifest.load(pc.job())
    DiskMemo(pc.cache).put_track(m.source_sha256, m.chain, np.ones((2, 240), np.float32))
    pc.sync()
    fake.objects[next(k for k in fake.objects if k.startswith("tracks/"))] = b"noise"
    got = mac.sync()
    assert len(got.pulled) == 1 and got.problems
