"""Jobs online as the window shows them: sign in, jobs that come and go up by themselves, sign out, and
copies removed only when a trace no longer needs anything of them."""

import hashlib
import threading
from dataclasses import replace
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from conftest import InlineEngine
from fake_bucket import FakeBucket
from fake_drive import FakeDrive
from PySide6.QtCore import QFile, QSize, Qt
from stand_in import Computer, save_evidence

from underprint.checks import checks_log
from underprint.embed import Manifest, Recipient
from underprint_app import credentials, drive, engine, online, s3, vault
from underprint_app.jobs_page import recent_checks
from underprint_app.model import Phase
from underprint_app.search import Job
from underprint_app.vault import Saved
from underprint_app.widgets import Sheet

PASS = "correct horse battery"


@pytest.fixture
def fake():
    b = FakeBucket()
    yield b
    b.close()


@pytest.fixture
def kept(monkeypatch):
    """The system's credential store, one per place, in memory."""
    store: dict[Path, str] = {}
    monkeypatch.setattr(credentials, "keep", store.__setitem__)
    monkeypatch.setattr(credentials, "load", store.get)
    monkeypatch.setattr(credentials, "forget", lambda p: store.pop(p, None))
    return store


def make_job(root: Path, name: str = "Film", key: bytes = b"k" * 32):
    keys, out = root / "keys", root / "copies"
    keys.mkdir(parents=True, exist_ok=True)
    out.mkdir(exist_ok=True)
    (out / f"{name}_r001_NameOne.mp4").write_bytes(b"the copy")
    m = Manifest(
        2, name, key.hex(), str(root / "film.mp4"), "a" * 64, 1280, 720, "24", 240, 24, 900, [], {},
        [Recipient("r001", "Name One", f"{name}_r001_NameOne.mp4", hashlib.sha256(b"the copy").hexdigest())],
        chain="fps=24/1",
    )  # fmt: skip
    path = keys / f"{name}.manifest.json"
    m.save(path)
    save_evidence(path)
    return engine.entry_from_manifest(path, out)


def idle(qtbot, w):
    qtbot.waitUntil(lambda: not w.online.driver.busy and w.online.last is not None, timeout=120_000)


def fill(dlg, fake):
    for e, text in (
        (dlg.address, fake.endpoint),
        (dlg.bucket, fake.NAME),
        (dlg.key_id, fake.KEY_ID),
        (dlg.secret, fake.SECRET),
        (dlg.passphrase, PASS),
        (dlg.again, PASS),
    ):
        e.setText(text)


@pytest.fixture
def signed_in(window, make_store, tmp_path, fake, kept, qtbot):
    """A window signed in, with one job of its own, already online."""
    w = window(make_store("pc"))
    entry = make_job(tmp_path / "pc")
    w._job_made(entry)
    access, _ = vault.create(vault.Connection(fake.endpoint, fake.NAME, fake.KEY_ID, fake.SECRET), PASS)
    w.online.sign_in(online.Account(access, "code"))
    idle(qtbot, w)
    return w, entry


def test_the_whole_way_from_a_first_computer_to_a_second(
    window, make_store, tmp_path, fake, kept, qtbot, qapp
):
    pc = window(make_store("pc"))
    pc._job_made(make_job(tmp_path / "pc"))
    dlg = pc.open_online()
    assert not dlg.go.isEnabled()
    fill(dlg, fake)
    dlg.again.setText("something else")
    assert not dlg.go.isEnabled(), "the two passphrases must be the same"
    dlg.again.setText(PASS)
    dlg.start()
    qtbot.waitUntil(lambda: dlg.pages.currentIndex() == 1, timeout=120_000)
    recovery = dlg.recovery.text()
    dlg.reject()
    assert dlg.isVisible() and not dlg.done_btn.isEnabled(), "the recovery key is not passed by unread"
    dlg.kept.setChecked(True)
    dlg.done_btn.click()
    assert dlg.pages.currentIndex() == 2 and recovery not in dlg.recovery.text()
    idle(qtbot, pc)
    dlg.copy_code()
    code = qapp.clipboard().text()
    dlg.accept()
    assert PASS not in repr(kept) and fake.SECRET not in code

    mac = window(make_store("mac"))
    assert not mac.library.entries
    dlg = mac.open_online()
    dlg.which.setCurrentIndex(1)
    dlg.code.setPlainText(code)
    dlg.code_pass.setText("not the passphrase")
    dlg.start()
    qtbot.waitUntil(lambda: "does not open it" in dlg.msg.text.text(), timeout=120_000)
    dlg.code_pass.setText(PASS)
    dlg.start()
    qtbot.waitUntil(lambda: bool(mac.library.entries), timeout=120_000)
    (e,) = mac.library.entries
    assert e.job == "Film" and e.recipients == ("Name One",) and e.created == pc.library.entries[0].created
    assert e.manifest in {j.manifest for j in mac.trace.jobs()}, "a trace searches it"
    assert mac.jobs.model.data(mac.jobs.model.index(0, 8)) == "online" and mac.trace.fetch is not None
    dlg.accept()


# ---------- Sign in with Google ----------


@pytest.fixture
def google(monkeypatch):
    """A person's Google account: its Drive, and their browser, which allows Underprint."""
    d = FakeDrive()
    monkeypatch.setenv(drive.CLIENT_ENV, " ".join(d.CLIENT))
    monkeypatch.setattr(drive, "API", d.address)
    monkeypatch.setattr(drive, "TOKEN_URL", f"{d.address}/token")
    monkeypatch.setattr(vault, "SCRYPT_N", 1 << 10)
    monkeypatch.setattr(s3, "PAUSES_S", ())
    monkeypatch.setattr(online, "EngineProcess", InlineEngine)  # it sees the stand-in too
    d.opened = []
    monkeypatch.setattr(online, "browse", lambda url: (d.opened.append(url), d.browser(url)))
    yield d
    d.close()


def with_google(dlg, said: str = PASS):
    assert dlg.which.currentText() == "Google Drive", "the way that needs nothing set up comes first"
    dlg.passphrase.setText(said)
    dlg.again.setText(said)
    dlg.start()


def test_with_a_google_account_a_job_goes_from_one_computer_to_another(
    window, make_store, tmp_path, google, kept, qtbot
):
    pc = window(make_store("pc"))
    pc._job_made(make_job(tmp_path / "pc"))
    dlg = pc.open_online()
    assert dlg.passphrase.isVisible() and not dlg.address.isVisible()
    with_google(dlg)
    qtbot.waitUntil(lambda: "no Underprint jobs yet" in dlg.msg.text.text(), timeout=30_000)
    assert google.EMAIL in dlg.msg.text.text() and not google.named("vault.json"), (
        "it may be the wrong account"
    )
    dlg.again.setText("half typed")
    dlg.msg.action.click()
    assert "both" in dlg.msg.text.text() and not dlg.driver.busy
    dlg.again.setText(PASS)
    dlg.msg.action.click()
    qtbot.waitUntil(lambda: dlg.pages.currentIndex() == 1, timeout=30_000)
    dlg.kept.setChecked(True)
    dlg.done_btn.click()
    idle(qtbot, pc)
    assert google.EMAIL in dlg.where.text() and not dlg.code_btn.isVisible(), "there is no code to carry"
    assert PASS not in repr(kept) and len(google.opened) == 1
    dlg.accept()

    mac = window(make_store("mac"))
    dlg = mac.open_online()
    with_google(dlg, "not the passphrase")
    qtbot.waitUntil(lambda: "does not open" in dlg.msg.text.text(), timeout=30_000)
    assert google.EMAIL in dlg.msg.text.text() and dlg.msg.action.text() == "Use Another Account"
    with_google(dlg)
    qtbot.waitUntil(lambda: bool(mac.library.entries), timeout=30_000)
    (e,) = mac.library.entries
    assert e.job == "Film" and e.recipients == ("Name One",)
    assert len(google.opened) == 2, "a mistyped passphrase does not send them to Google again"
    dlg.accept()


def test_a_short_passphrase_is_said_before_google_is_asked(window, make_store, google, kept):
    dlg = window(make_store("pc")).open_online()
    with_google(dlg, "short")
    assert "at least" in dlg.msg.text.text() and not google.opened and not dlg.driver.busy


def test_a_person_who_says_no_to_google_hears_what_to_do(
    window, make_store, google, kept, qtbot, monkeypatch
):
    dlg = window(make_store("pc")).open_online()
    monkeypatch.setattr(
        online, "browse", lambda url: google.browser(url, error="access_denied", state=state(url))
    )
    with_google(dlg)
    qtbot.waitUntil(lambda: "Google did not let" in dlg.msg.text.text(), timeout=30_000)
    assert "bucket" not in dlg.msg.text.text() and dlg.go.isEnabled()


def test_another_account_can_be_chosen_after_the_wrong_one(window, make_store, google, kept, qtbot):
    vault.create(drive.Account(google.CLIENT, google.REFRESH), "somebody else's words")
    dlg = window(make_store("pc")).open_online()
    with_google(dlg)
    qtbot.waitUntil(lambda: "does not open" in dlg.msg.text.text(), timeout=30_000)
    dlg.again.setText("half typed")
    dlg.msg.action.click()
    qtbot.waitUntil(lambda: len(google.opened) == 2, timeout=30_000)
    qtbot.waitUntil(lambda: dlg.passphrase.isEnabled() and "both" in dlg.msg.text.text(), timeout=30_000)
    dlg.again.setText(PASS)
    dlg.go.click()
    qtbot.waitUntil(lambda: "does not open" in dlg.msg.text.text(), timeout=30_000)
    assert len(google.opened) == 2, "they had signed in"
    dlg.which.buttons[2].click()
    assert dlg._google is None and not dlg.msg.isVisible(), "a code has nothing to do with that account"


def test_a_google_sign_in_that_ran_out_is_renewed_and_nothing_here_is_lost(
    window, make_store, tmp_path, google, kept, qtbot, monkeypatch
):
    access, _ = vault.create(drive.Account(google.CLIENT, google.REFRESH, google.EMAIL), PASS)
    pc = Computer(tmp_path / "pc", access)
    pc.job()
    pc.sync()
    w = window(make_store("mac"))
    w.online.sign_in(online.Account(access, ""))
    qtbot.waitUntil(lambda: bool(w.library.entries) and not w.online.driver.busy, timeout=30_000)
    monkeypatch.setattr(vault, "sleep", lambda s: None)
    google.REFRESH = "a new one"  # the old one ran out
    checks_log(w.library.entries[0].manifest).write_text('{"date": "1"}\n', encoding="utf-8")
    w.online.sync()
    qtbot.waitUntil(lambda: "Google did not let" in w.online.trouble, timeout=30_000)
    dlg = w.open_online()
    assert dlg.renew_btn.isVisible() and "sign out" not in w.online.trouble.lower()
    kept_there, google.files = google.files, {}  # they choose another account first
    dlg.renew_btn.click()
    qtbot.waitUntil(lambda: "another Google account" in w.online.trouble, timeout=30_000)
    assert w.online.saved(w.library.entries[0].manifest) is Saved.NOT_YET, "it is not there"
    assert dlg.renew_btn.isVisible() and dlg.renew_btn.isEnabled()
    google.files = kept_there
    dlg.renew_btn.click()
    qtbot.waitUntil(lambda: not w.online.trouble and w.online.last is not None, timeout=30_000)
    qtbot.waitUntil(lambda: not w.online.driver.busy, timeout=30_000)
    assert [k for k in (f["name"] for f in google.files.values()) if k.startswith("checks/")]
    assert "a new one" in kept[w.online.place] and not dlg.renew_btn.isVisible()
    w.online.trouble = s3.BucketError(s3.Why.OFFLINE).words
    dlg._say()
    assert not dlg.renew_btn.isVisible(), "a new sign-in brings no connection"


def test_while_google_is_asked_the_page_can_be_opened_again_and_the_wait_ended(
    window, make_store, google, kept, qtbot, monkeypatch
):
    w = window(make_store("pc"))
    dlg = w.open_online()
    monkeypatch.setattr(online, "browse", google.opened.append)  # they close the page
    with_google(dlg)
    qtbot.waitUntil(lambda: bool(google.opened), timeout=30_000)
    assert not dlg.passphrase.isEnabled() and "browser" in dlg.msg.text.text()
    dlg.msg.action.click()
    assert google.opened == [google.opened[0]] * 2
    dlg.reject()
    assert not dlg.driver.busy and not w.online.signed_in
    done = [t for t in threading.enumerate() if t.name.endswith("(run_google_sign_in)")]
    qtbot.waitUntil(lambda: not any(t.is_alive() for t in done), timeout=5_000)


def test_only_googles_own_page_is_opened(monkeypatch):
    opened = []
    monkeypatch.setattr(
        "underprint_app.online.QDesktopServices.openUrl", lambda u: opened.append(u.toString())
    )
    online.browse(f"{drive.AUTH_URL}?a=1")
    for url in ("https://example.com/", f"{drive.AUTH_URL}.example.com/", "file:///c:/x.exe"):
        online.browse(url)
    assert opened == [f"{drive.AUTH_URL}?a=1"]


def test_a_build_google_does_not_know_does_not_offer_it(window, make_store, kept, monkeypatch):
    monkeypatch.delenv(drive.CLIENT_ENV, raising=False)
    dlg = window(make_store("pc")).open_online()
    assert [b.text() for b in dlg.which.buttons] == ["Cloudflare R2", "Sign-in code"]


def state(url: str) -> str:
    return parse_qs(urlsplit(url).query)["state"][0]


def test_a_new_job_goes_online_by_itself(signed_in, tmp_path, fake, qtbot):
    w, entry = signed_in
    assert w.online.saved(entry.manifest) is Saved.COMPLETE
    n = sum(k.startswith("jobs/") for k in fake.objects)
    w.online.last = None
    w._job_made(make_job(tmp_path / "pc", "Second", b"2" * 32))
    idle(qtbot, w)
    assert sum(k.startswith("jobs/") for k in fake.objects) == n + 1


def test_the_sign_in_is_remembered_and_signing_out_leaves_only_this_computers_jobs(
    signed_in, window, make_store, tmp_path, fake, kept, qtbot
):
    pc, _ = signed_in
    mac = window(make_store("mac"))
    mac.online.sign_in(pc.online.account)
    qtbot.waitUntil(lambda: bool(mac.library.entries), timeout=120_000)
    own = make_job(tmp_path / "mac", "Own", b"3" * 32)
    mac._job_made(own)
    pulled = next(e for e in mac.library.entries if e.job == "Film")
    qtbot.waitUntil(lambda: not mac.online.driver.busy, timeout=120_000)
    again = window(make_store("mac"))
    assert again.online.signed_in and again.online.saved(pulled.manifest) is Saved.COMPLETE
    before = dict(fake.objects)
    again.online.sign_out()
    assert [e.job for e in again.library.entries] == ["Own"] and not pulled.manifest.exists()
    assert not list(again.online.cache_dir.rglob("*.npy")), "nor what was kept of their films' motion"
    assert own.manifest.exists() and not kept.get(again.online.place) and again.trace.fetch is None
    assert all(fake.objects[k] == v for k, v in before.items())


def test_storage_out_of_reach_is_said_and_stops_nothing(signed_in, fake, qtbot):
    w, entry = signed_in
    fake.fail = lambda m, k, q: 403
    w.online.last = None
    w.online.sync()
    qtbot.waitUntil(lambda: bool(w.online.trouble), timeout=120_000)
    assert "refused Underprint's key" in w.online.words() and w.library.entries == (entry,)
    assert w.online.saved(entry.manifest) is Saved.COMPLETE, "what was found there last still holds"


def sheet_of(w) -> Sheet | None:
    return next((s for s in w.findChildren(Sheet) if s.isVisible()), None)


@pytest.fixture
def bin_(monkeypatch):
    gone = []
    monkeypatch.setattr(QFile, "moveToTrash", lambda p: (gone.append(Path(p).name), Path(p).unlink()))
    return gone


def test_copies_are_removed_once_the_job_is_online_and_after_a_yes(signed_in, bin_, qtbot):
    w, entry = signed_in
    copy = entry.copies_dir / "Film_r001_NameOne.mp4"
    w.jobs.remove_copies()
    qtbot.waitUntil(lambda: sheet_of(w) is not None, timeout=120_000)
    s = sheet_of(w)
    assert copy.exists() and "1 copy" in s.title.text() and "from any computer" in s.text.text()
    s.buttons["Remove Copies"].click()
    assert bin_ == [copy.name] and not copy.exists() and entry.manifest.exists()


def test_copies_are_not_offered_while_the_job_is_not_yet_online(signed_in, bin_, tmp_path, fake, qtbot):
    w, _ = signed_in
    fake.fail = lambda m, k, q: 403
    second = make_job(tmp_path / "pc", "Second", b"2" * 32)
    w._job_made(second)
    qtbot.waitUntil(lambda: bool(w.online.trouble), timeout=120_000)
    w.jobs.table.selectRow(0)
    assert w.jobs.selected() == second
    w.jobs.remove_copies()
    assert sheet_of(w) is None and "not online yet" in w.jobs.msg.text.text() and not bin_


def test_signed_out_copies_can_go_too_and_the_key_is_said_to_be_only_here(
    window, make_store, tmp_path, kept, bin_, qtbot
):
    w = window(make_store("pc"))
    entry = make_job(tmp_path / "pc")
    w._job_made(entry)
    w.jobs.remove_copies()
    qtbot.waitUntil(lambda: sheet_of(w) is not None, timeout=120_000)
    assert "only on this computer" in sheet_of(w).text.text()
    sheet_of(w).buttons["Cancel"].click()
    assert not bin_ and len(list(entry.copies_dir.iterdir())) == 1


def test_a_job_whose_evidence_does_not_open_keeps_its_copies(window, make_store, tmp_path, kept, bin_, qtbot):
    w = window(make_store("pc"))
    entry = make_job(tmp_path / "pc")
    file = entry.manifest.parent / "Film.evidence"
    data = file.read_bytes()
    file.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))  # changed whatever it was
    w._job_made(entry)
    w.jobs.remove_copies()
    qtbot.waitUntil(lambda: "not removed" in w.jobs.msg.text.text(), timeout=120_000)
    assert sheet_of(w) is None and not bin_


def test_in_the_smallest_window_every_tool_name_is_whole_or_an_icon(window, make_store, tmp_path, kept, qapp):
    w = window(make_store("pc"))
    w.show_page(2)
    for size, icons_alone in ((w.minimumSize(), True), (QSize(1920, 1000), False)):
        w.resize(size)
        qapp.processEvents()
        page = w.jobs
        tools = [
            page.reveal_btn,
            page.trace_btn,
            page.keys_btn,
            page.make_evidence_btn,
            page.copies_btn,
            page.online_btn,
        ]
        assert all(t.width() >= t.sizeHint().width() for t in tools)
        assert (page.keys_btn.toolButtonStyle() is Qt.ToolButtonStyle.ToolButtonIconOnly) is icons_alone


def test_checks_are_listed_newest_first_whichever_computer_made_them(tmp_path):
    entry = make_job(tmp_path)
    lines = [
        f'{{"date": "2026-12-{d}T10:00:00", "suspect": "{d}.mp4", "verdict": "match"}}' for d in (20, 25, 22)
    ]
    checks_log(entry.manifest).write_text("\n".join(lines) + "\n", encoding="utf-8")
    assert [ln.split()[2] for ln in recent_checks(entry)] == ["25.mp4", "22.mp4", "20.mp4"]


def test_signing_out_waits_for_a_trace(signed_in, monkeypatch):
    w, _ = signed_in
    dlg = w.open_online()
    monkeypatch.setattr(w.trace.driver, "run", replace(w.trace.driver.run, phase=Phase.RUNNING))
    dlg.ask_sign_out()
    assert sheet_of(dlg) is None and "trace" in dlg.state.text()
    dlg._sign_out()  # a trace that began while the question was open
    assert w.online.signed_in
    monkeypatch.undo()


def test_an_address_as_cloudflare_shows_it_is_taken_and_a_wrong_one_is_said(
    window, make_store, fake, kept, qtbot
):
    dlg = window(make_store("pc")).open_online()
    fill(dlg, fake)
    dlg.address.setText(f"{fake.endpoint}/{fake.NAME}")
    assert dlg.request().details[0] == fake.endpoint
    dlg.address.setText("my bucket")
    dlg.start()
    qtbot.waitUntil(lambda: "https://" in dlg.msg.text.text(), timeout=120_000)


def _reading(tmp_path, fetch):
    from underprint_app.search import DiskMemo, _Evidence, _Loaded, _Steps

    entry = make_job(tmp_path)
    j = _Loaded(Job(entry.manifest), Manifest.load(entry.manifest), tmp_path / "gone.mp4")
    file = entry.manifest.parent / "Film.evidence"
    memo = DiskMemo(tmp_path / "cache")
    return j, file, _Evidence(memo, _Steps(None, None), fetch, False, None, lambda s: None)


def test_older_evidence_is_fetched_again_when_the_job_has_a_new_one(tmp_path):
    j, file, evidence = _reading(tmp_path, lambda *a: None)
    assert not evidence.online(j)
    file.write_bytes(b"an older one")
    assert evidence.online(j)


def test_evidence_that_does_not_open_is_fetched_once_more(tmp_path):
    j, file, evidence = _reading(tmp_path, lambda *a: file.write_bytes(good))
    good = file.read_bytes()
    file.write_bytes(good[:-1] + bytes([good[-1] ^ 1]))
    assert evidence.open(j) is not None and j.problem is None


def test_a_sync_leaves_the_chosen_job_chosen(signed_in, tmp_path):
    w, entry = signed_in
    w._job_made(make_job(tmp_path / "pc", "Second", b"2" * 32))
    w.jobs.table.selectRow(1)
    assert w.jobs.selected() == entry
    w.jobs.online_changed()
    assert w.jobs.selected() == entry


def test_signing_out_puts_away_the_evidence_drawn_from_an_online_job(signed_in, monkeypatch):
    w, _ = signed_in
    left = []
    monkeypatch.setattr(w.trace, "left", lambda: left.append(w.online.folder.exists()))
    w.online.sign_out()
    assert left
