"""A person's own Google Drive as the online vault's storage (underprint_app/drive.py), against a Drive on
this computer. It keeps the promises a bucket keeps (test_s3.py)."""

import threading
from urllib.parse import parse_qs, urlsplit

import pytest
from fake_drive import FakeDrive
from stand_in import Computer

from underprint import forensic
from underprint.checks import checks_log
from underprint.embed import Manifest
from underprint.progress import Cancelled
from underprint_app import drive, s3, vault


@pytest.fixture
def fake():
    d = FakeDrive(page=2)
    yield d
    d.close()


@pytest.fixture
def store(fake, monkeypatch):
    monkeypatch.setattr(s3, "PAUSES_S", (0, 0, 0))
    return drive.Drive(fake.CLIENT, fake.REFRESH, api=fake.address, token_url=f"{fake.address}/token")


def test_what_is_put_is_got_listed_over_every_page_and_deleted(store):
    assert not store.holds_something()
    for i in range(5):
        store.put(f"jobs/{i}", bytes([i]) * (i + 1))
    store.put("other", b"x")
    assert store.holds_something() and store.get("jobs/3") == b"\x03" * 4
    assert store.begins("jobs/4", 2) == b"\x04\x04"
    assert sorted((o.key, o.size) for o in store.list("jobs/")) == [(f"jobs/{i}", i + 1) for i in range(5)]
    store.delete("jobs/3")
    assert store.head("jobs/3") is None and store.head("jobs/4").size == 5
    with pytest.raises(s3.BucketError) as e:
        store.get("jobs/3")
    assert e.value.why is s3.Why.NOT_FOUND


def test_of_two_computers_making_one_file_at_once_the_first_keeps_it(store, fake, monkeypatch):
    """Drive takes both. Every computer must then choose the same one, and the other must hear it lost."""
    store.put("vault.json", b"mine", only_new=True)
    with pytest.raises(s3.BucketError) as e:
        store.put("vault.json", b"late", only_new=True)
    assert e.value.why is s3.Why.CHANGED and fake.named("vault.json") == [b"mine"]

    made = fake._made

    def both(about, data, at=None):  # another computer's file lands just before this one's
        fake._made = made
        fake.add("jobs/1", b"theirs", at="2026-12-30T11:59:59.000Z")
        return made(about, data, at)

    fake._made = both
    with pytest.raises(s3.BucketError) as e:
        store.put("jobs/1", b"ours", only_new=True)
    assert e.value.why is s3.Why.CHANGED
    assert fake.named("jobs/1") == [b"theirs"], "what lost is taken away again"


def test_of_two_files_with_one_key_the_first_made_is_the_one_whatever_the_order_told(store, fake):
    fake.add("vault.json", b"second", at="2026-12-30T10:00:01.000Z")
    fake.add("vault.json", b"the first", at="2026-12-30T10:00:00.000Z")
    assert store.get("vault.json") == b"the first" and store.head("vault.json").size == 9
    assert [(o.key, o.size) for o in store.list("")] == [("vault.json", 9)]


def hides(fake, monkeypatch, *ids):
    """Google lists a new file a moment late: these are not listed yet."""
    shown = fake._list

    def late(h, q):
        files, hidden = fake.files, {i: f for i, f in fake.files.items() if i in ids or "*" in ids}
        fake.files = {i: f for i, f in files.items() if i not in hidden}
        try:
            shown(h, q)
        finally:
            fake.files = files

    monkeypatch.setattr(fake, "_list", late)


def test_a_new_file_google_does_not_list_yet_is_there_all_the_same(store, fake, monkeypatch):
    hides(fake, monkeypatch, "*")
    store.put("vault.json", b"mine", only_new=True)
    assert fake.named("vault.json") == [b"mine"]


def test_a_file_that_is_gone_already_is_deleted(store, fake):
    store.put("a", b"1")
    (id_,) = [o.etag for o in store.list("a")]
    store._drop(id_)
    store._drop(id_)
    assert store.head("a") is None


def test_everything_is_in_one_folder_that_says_what_it_is(store, fake):
    """A person sees these files in their Drive, among their own."""
    store.put("vault.json", b"a")
    drive.Drive(fake.CLIENT, fake.REFRESH, fake.address, f"{fake.address}/token").put("jobs/1", b"b")
    (folder,) = [i for i, f in fake.files.items() if f.get("mimeType") == drive.FOLDER]
    assert "Underprint" in fake.files[folder]["name"]
    assert all(f["parents"] == [folder] for i, f in fake.files.items() if i != folder)
    assert sorted(o.key for o in store.list("")) == ["jobs/1", "vault.json"], "the folder is no object"
    store.delete("vault.json")
    store.delete("jobs/1")
    assert not store.holds_something(), "nor does an empty one hold anything"


def test_a_put_over_a_file_leaves_one(store, fake):
    store.put("tracks/1", b"old")
    store.put("tracks/1", b"new")
    assert store.get("tracks/1") == b"new" and fake.named("tracks/1") == [b"new"]


def test_a_file_that_was_made_though_its_answer_was_lost_is_not_another_computers(store, fake):
    store.put("another", b"so the folder is there")
    answers = fake._shown
    lost = [True]

    def shown(id_):
        if lost and lost.pop():
            raise ConnectionAbortedError  # the file is there; nobody is told
        return answers(id_)

    fake._shown = shown
    fake.server.handle_error = lambda *a: None
    store.put("vault.json", b"mine", only_new=True)
    assert fake.named("vault.json") == [b"mine"]


def test_an_access_that_ran_out_is_renewed_and_one_withdrawn_is_told(store, fake):
    store.put("a", b"1")
    fake.tokens.append("the one we have is no longer good")
    assert store.get("a") == b"1"
    fake.REFRESH = "withdrawn"
    fake.tokens.append("nor is this")
    with pytest.raises(s3.BucketError) as e:
        store.get("a")
    assert e.value.why is s3.Why.NOT_ALLOWED


def test_a_full_drive_is_told_and_too_many_requests_are_tried_again(store, fake):
    fake.fail = lambda m, path, q: (403, "storageQuotaExceeded") if m == "POST" else None
    with pytest.raises(s3.BucketError) as e:
        store.put("a", b"1")
    assert e.value.why is s3.Why.FULL and "full" in e.value.words
    assert sum(m == "POST" and "/files" in path for m, path in fake.log) == 1, "asking again gives no room"
    busy = [(403, "userRateLimitExceeded"), (429, "rateLimitExceeded")]
    fake.fail = lambda m, path, q: busy.pop() if m == "POST" and busy else None
    store.put("a", b"1")
    assert store.get("a") == b"1" and not busy


def test_the_sign_in_is_in_no_repr(store):
    store.holds_something()
    assert store.refresh_token not in repr(store) and store._token not in repr(store)


PIECE = 256 << 10  # Google takes parts of a multiple of this


def test_a_large_file_goes_up_in_parts_and_comes_down_whole(store, fake, tmp_path, monkeypatch):
    monkeypatch.setattr(drive, "PART", PIECE)
    monkeypatch.setattr(drive, "WHOLE", PIECE)
    data, heard = bytes(range(256)) * 2500, []
    store.upload("evidence/a", data, tick=heard.append)
    assert all("parents" in f for f in fake.files.values() if f["name"] == "evidence/a")
    assert fake.named("evidence/a") == [data] and sum(heard) == len(data) and len(heard) == 3
    store.download("evidence/a", tmp_path / "b", len(data))
    assert (tmp_path / "b").read_bytes() == data
    with pytest.raises(s3.BucketError) as e:
        store.download("evidence/a", tmp_path / "c", 999)
    assert e.value.why is s3.Why.DAMAGED and not (tmp_path / "c").exists()


def test_a_part_that_arrived_though_its_answer_was_lost_is_not_sent_twice(store, fake, monkeypatch):
    monkeypatch.setattr(drive, "PART", PIECE)
    monkeypatch.setattr(drive, "WHOLE", PIECE)
    data, part, lost = bytes(range(256)) * 2500, fake._part, [True]

    def cut(h, uid, body):
        if lost and lost.pop():
            fake.uploads[uid]["data"] += body
            raise ConnectionAbortedError
        part(h, uid, body)

    fake._part = cut
    fake.server.handle_error = lambda *a: None
    store.upload("evidence/a", data)
    assert fake.named("evidence/a") == [data] and not lost


def test_an_upload_that_is_stopped_or_refused_leaves_nothing(store, fake, monkeypatch):
    monkeypatch.setattr(drive, "PART", PIECE)
    monkeypatch.setattr(drive, "WHOLE", PIECE)
    data, stop = b"z" * (PIECE * 2 + 5), threading.Event()
    with pytest.raises(Cancelled):
        store.upload("evidence/a", data, tick=lambda n: stop.set(), cancel=stop)
    assert not fake.named("evidence/a") and not fake.uploads
    fake.fail = lambda m, path, q: (403, "storageQuotaExceeded") if m == "PUT" else None
    with pytest.raises(s3.BucketError) as e:
        store.upload("evidence/a", data)
    assert e.value.why is s3.Why.FULL and not fake.named("evidence/a") and not fake.uploads


def test_an_upload_that_gets_nowhere_ends(store, fake, monkeypatch):
    monkeypatch.setattr(drive, "PART", PIECE)
    monkeypatch.setattr(drive, "WHOLE", PIECE)
    monkeypatch.setattr(fake, "_part", lambda h, uid, body: h._answer(308))  # "go on", with nothing kept
    heard = []
    with pytest.raises(s3.BucketError) as e:
        store.upload("evidence/a", b"z" * (PIECE + 1), tick=heard.append)
    assert e.value.why is s3.Why.OFFLINE and not heard and not fake.named("evidence/a")


def test_an_upload_is_sent_to_google_alone(store, fake, monkeypatch):
    """Google says where the parts go. An answer that names another address gets nothing of the file."""
    monkeypatch.setattr(drive, "PART", PIECE)
    monkeypatch.setattr(drive, "WHOLE", PIECE)
    fake.address = "http://127.0.0.1:9"
    with pytest.raises(s3.BucketError) as e:
        store.upload("evidence/a", b"z" * (PIECE + 1))
    assert e.value.why is s3.Why.SERVER


# ---------- a person's jobs, on every computer they sign in on ----------


@pytest.fixture
def account(fake, monkeypatch):
    monkeypatch.setattr(s3, "PAUSES_S", ())
    monkeypatch.setattr(vault, "SCRYPT_N", 1 << 10)
    monkeypatch.setattr(drive, "API", fake.address)
    monkeypatch.setattr(drive, "TOKEN_URL", f"{fake.address}/token")
    return drive.Account(fake.CLIENT, fake.REFRESH, fake.EMAIL)


def test_a_job_made_on_one_computer_can_be_traced_on_another_with_the_same_google_account(
    account, fake, tmp_path
):
    access, recovery = vault.create(account, "correct horse battery")
    pc = Computer(tmp_path / "pc", access)
    key_file = pc.job(name="Secret Film")
    assert pc.sync().saved == {key_file: vault.Saved.COMPLETE}

    mac = Computer(tmp_path / "mac", vault.sign_in(account, "correct horse battery"))
    (job,) = mac.sync().pulled
    assert Manifest.load(job.manifest).recipients == Manifest.load(key_file).recipients
    vault.fetch_evidence(mac.access, job.manifest)
    assert forensic.load(job.manifest).track.tolist() == forensic.load(key_file).track.tolist()

    there = b"".join(f["name"].encode() + f["data"] for f in fake.files.values())
    for secret in (b"Secret Film", b"Name One", Manifest.load(key_file).key, access.key):
        assert secret not in there, "Google cannot read it"
    assert vault.sign_in(account, recovery) == access


def test_two_computers_that_save_one_job_unseen_by_each_other_end_with_one_story(
    account, fake, tmp_path, monkeypatch
):
    """Google may list a new file late, so both hear that theirs is the one. The next sync finds out."""
    access, _ = vault.create(account, "correct horse battery")
    pc, mac = Computer(tmp_path / "pc", access), Computer(tmp_path / "mac", access)
    pc.job(evidence=False)
    mac.job()
    pc.sync()
    (first,) = [i for i, f in fake.files.items() if f["name"].startswith("jobs/")]
    with monkeypatch.context() as m:
        hides(fake, m, first)
        mac.sync()
        mac.sync()  # nor is it listed by now
    assert len([f for f in fake.files.values() if f["name"].endswith("/000001")]) == 2
    mac.sync()
    got = Computer(tmp_path / "third", access)
    (job,) = got.sync().pulled
    assert Manifest.load(job.manifest).evidence is not None, "what the second one saved is not lost"
    n = len(fake.log)
    mac.sync()
    mac.sync()
    assert not [p for m, p in fake.log[n:] if m != "GET" and "/files" in p], "and it is settled"


def test_a_new_vault_google_lists_late_is_not_called_gone(account, fake, tmp_path, monkeypatch):
    access, _ = vault.create(account, "correct horse battery")
    pc = Computer(tmp_path / "pc", access)
    path = pc.job()
    (file,) = [i for i, f in fake.files.items() if f["name"] == "vault.json"]
    with monkeypatch.context() as m:
        hides(fake, m, file)
        monkeypatch.setattr(vault, "sleep", lambda s: m.undo())
        assert pc.sync().saved == {path: vault.Saved.COMPLETE}


def test_leave_withdrawn_while_a_job_comes_down_ends_the_sync(account, fake, tmp_path):
    access, _ = vault.create(account, "correct horse battery")
    pc = Computer(tmp_path / "pc", access)
    checks_log(pc.job()).write_text('{"date": "1"}\n', encoding="utf-8")
    pc.sync()
    for part in ("tracks/", "checks/"):
        (id_,) = [i for i, f in fake.files.items() if f["name"].startswith(part)]
        fake.fail = lambda m, path, q, id_=id_: (401, "authError") if path.endswith(id_) else None
        with pytest.raises(s3.BucketError) as e:
            Computer(tmp_path / part, access).sync()
        assert e.value.why is s3.Why.NOT_ALLOWED


def test_a_vault_that_is_gone_or_another_is_said_and_gets_nothing(account, fake, tmp_path, monkeypatch):
    """The folder is among the person's own files: they may put it in the trash."""
    access, _ = vault.create(account, "correct horse battery")
    pc = Computer(tmp_path / "pc", access)
    pc.job()
    pc.sync()
    kept = dict(fake.files)
    fake.files.clear()
    monkeypatch.setattr(vault, "sleep", lambda s: None)
    with pytest.raises(vault.VaultError) as e:
        pc.sync()
    assert e.value.why is vault.Why.GONE and not fake.files, "a job there that nobody could open is no job"
    assert "trash" in vault.fault_words(e.value)
    assert set(vault.saved_here(pc.online).values()) == {vault.Saved.NOT_YET}, (
        "nor after a restart, or offline"
    )
    vault.create(account, "another passphrase")
    n = len(fake.files)
    with pytest.raises(vault.VaultError) as e:
        pc.sync()
    assert e.value.why is vault.Why.GONE and len(fake.files) == n
    fake.files = kept
    assert not pc.sync().problems, "put back, it goes on"
    assert set(vault.saved_here(pc.online).values()) == {vault.Saved.COMPLETE}


def test_a_sign_in_that_ran_out_is_said_once(account, fake, tmp_path, monkeypatch):
    access, _ = vault.create(account, "correct horse battery")
    pc = Computer(tmp_path / "pc", access)
    pc.job()
    pc.job(name="Second", key=b"2" * 32)
    fake.fail = lambda m, path, q: (401, "authError") if m == "POST" else None
    with pytest.raises(s3.BucketError) as e:
        pc.sync()
    assert e.value.why is s3.Why.NOT_ALLOWED


def test_a_computer_stays_signed_in_to_google_between_starts(account):
    access, _ = vault.create(account, "correct horse battery")
    assert vault.Access.loads(access.dumps()) == access
    assert account.refresh_token not in repr(access)


# ---------- Sign in with Google ----------


def test_signing_in_with_google_opens_their_page_and_gives_the_account(account, fake):
    got = drive.sign_in(fake.CLIENT, fake.browser)
    assert got == account
    assert fake.asked["scope"] == "https://www.googleapis.com/auth/drive.file", (
        "their other files stay theirs"
    )
    assert (
        fake.asked["redirect_uri"].startswith("http://127.0.0.1:") and fake.asked["response_type"] == "code"
    )
    assert fake.asked["prompt"] == "select_account consent", (
        "they choose the account, and each computer gets a lasting sign-in"
    )
    assert fake.asked["code_challenge_method"] == "S256" and fake.asked["access_type"] == "offline"
    fake.going.join(5)
    assert b"Go back to Underprint" in fake.shown[-1]


def test_a_person_who_says_no_to_google_is_not_signed_in(account, fake):
    with pytest.raises(s3.BucketError) as e:
        drive.sign_in(fake.CLIENT, lambda url: fake.browser(url, error="access_denied", state=_state(url)))
    assert e.value.why is s3.Why.NOT_ALLOWED


def test_an_answer_that_is_not_to_this_sign_in_is_not_taken(account, fake):
    """Another page in the browser could send one, to sign the person in to someone else's Drive."""
    stop = threading.Event()

    def stranger(url):
        fake.browser(url, code="the-code", state="guessed")
        fake.going.join(5)
        stop.set()

    with pytest.raises(Cancelled):
        drive.sign_in(fake.CLIENT, stranger, stop)
    assert not fake.tokens


def test_a_sign_in_without_leave_to_keep_files_is_not_one(account, fake):
    def unticked(url):
        fake.browser(url)
        fake.grants = "openid"

    with pytest.raises(s3.BucketError) as e:
        drive.sign_in(fake.CLIENT, unticked)
    assert e.value.why is s3.Why.NOT_ALLOWED


def _state(url: str) -> str:
    return parse_qs(urlsplit(url).query)["state"][0]
