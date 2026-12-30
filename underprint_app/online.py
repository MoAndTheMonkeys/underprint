"""Jobs online in the window: signing in and out, and the sync that runs by itself while signed in. What
is sent and how it is locked is vault.py's; the work runs in an engine process (runner.py)."""

from __future__ import annotations

import json
import shutil
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import datetime
from functools import partial
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QHBoxLayout,
    QLineEdit,
    QPlainTextEdit,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from . import credentials, drive
from .driver import RunDriver
from .model import Browse, Failed, Finished, Phase
from .runner import EngineProcess, run_google_sign_in, run_open_vault, run_sync
from .s3 import BucketError
from .s3 import Why as Fault
from .search import TRACKS
from .vault import (
    SHORTEST,
    Access,
    LocalJob,
    Saved,
    Synced,
    SyncRequest,
    VaultError,
    Why,
    fault_words,
    fetch_evidence,
    saved_here,
)
from .widgets import InlineMessage, Segmented, Sheet, button, form, label

EVERY_MS = 10 * 60 * 1000  # how often other computers' jobs are looked for while Underprint is open


@dataclass(frozen=True)
class Account:
    """What this computer keeps while signed in."""

    access: Access
    code: str = field(repr=False)  # the sign-in code: locked with the passphrase, which is not kept

    def dumps(self) -> str:
        return json.dumps(dict(access=self.access.dumps(), code=self.code))

    @staticmethod
    def loads(text: str) -> Account:
        d = json.loads(text)
        return Account(Access.loads(d["access"]), str(d["code"]))


class Online(QObject):
    """The signed-in account, and one sync at a time. `changed` fires when what is shown may differ;
    `pulled` brings jobs made on other computers."""

    changed = Signal()
    pulled = Signal(object)  # tuple[LocalJob, ...]
    signing_out = Signal()  # before the jobs that came from online are removed

    def __init__(
        self, data_dir: Path, cache_dir: Path, jobs: Callable[[], tuple[LocalJob, ...]], parent=None
    ):
        super().__init__(parent)
        self.place, self.folder, self.cache_dir = data_dir / "online.key", data_dir / "online", cache_dir
        self._jobs = jobs
        self.in_use: Callable[[], bool] = lambda: False  # a trace, or another engine run, reads the jobs
        self.account: Account | None = None
        self.last: datetime | None = None  # when a sync last ended well
        self.trouble = ""  # why the last one did not, or what it could not save
        self.driver = RunDriver(self)
        self.driver.changed.connect(self._ran)
        self._again = False
        self.timer = QTimer(self)
        self.timer.setInterval(EVERY_MS)
        self.timer.timeout.connect(self.sync)
        text = credentials.load(self.place)
        if text:
            try:
                self.account = Account.loads(text)
                self.timer.start()
            except (ValueError, KeyError, TypeError):  # from a version that kept something else
                self.trouble = "Underprint could not read its online sign-in. Sign in again."
        self._saved = saved_here(self.folder) if self.account else {}

    @property
    def signed_in(self) -> bool:
        return self.account is not None

    @property
    def fetch(self) -> Callable[..., None] | None:
        """How a search brings evidence that is online (SearchRequest.fetch)."""
        return partial(fetch_evidence, self.account.access) if self.account else None

    def saved(self, manifest: Path) -> Saved | None:
        """What of a job is online, as the last sync found it; None when not signed in."""
        return self._saved.get(manifest, Saved.NOT_YET) if self.account else None

    def words(self) -> str:
        """One line on how things stand."""
        if not self.account:
            return self.trouble or "Not signed in"
        if self.driver.busy:
            return f"{self.driver.run.message or 'Looking at what is online'}… {self.driver.run.done:.0%}"
        if self.trouble:
            return self.trouble
        return f"Everything is online. Last looked at {self.last:%H:%M}." if self.last else "Signed in"

    def sign_in(self, account: Account) -> str:
        """Keep the account and sync. Why it is not kept for the next launch, if it is not."""
        try:
            credentials.keep(self.place, account.dumps())
            note = ""
        except (credentials.CannotKeep, OSError) as e:
            note = f"Underprint will ask you to sign in again next time: {e}."
        self.account, self.trouble, self.last = account, "", None
        self._saved = saved_here(self.folder)
        self.timer.start()
        self.sync()
        return note

    def renew(self, google: drive.Account) -> str:
        """Go on with a new Google sign-in. What is here stays, and what waited goes online, once the sync
        has found the same vault there."""
        access = replace(self.account.access, connection=google)
        self.driver.stop_now()
        return self.sign_in(replace(self.account, access=access))

    def sign_out(self) -> bool:
        """Forget the account and remove the jobs that came from online. Nothing online changes, and the
        jobs made on this computer stay. False, with nothing done, while a trace reads them."""
        if self.in_use():
            return False
        self.signing_out.emit()
        self.timer.stop()
        self._again = False
        self.driver.stop_now()
        self.account, self.trouble, self.last, self._saved = None, "", None, {}
        credentials.forget(self.place)
        shutil.rmtree(self.folder, ignore_errors=True)
        shutil.rmtree(self.cache_dir / TRACKS, ignore_errors=True)  # taken again from the evidence here
        if self.folder.exists():
            self.trouble = f"Signed out, but some files are in use and were left. Delete {self.folder}."
        self.changed.emit()
        return True

    def sync(self) -> None:
        """Send what is new and fetch what other computers made; again after the one running, if any."""
        if not self.account:
            return
        if self.driver.busy:
            self._again = True
            return
        self._again = False
        req = SyncRequest(self.account.access, self._jobs(), self.cache_dir, self.folder)
        try:
            self.driver.start(EngineProcess(run_sync, req))
        except OSError as e:
            self.trouble = f"Your jobs could not be saved online: {e}"
            self.changed.emit()

    def _ran(self, run, ev) -> None:
        if isinstance(ev, Finished):
            got: Synced = ev.outcome
            self.last = datetime.now()
            self.trouble = " ".join(got.problems[:3])
            self._saved = saved_here(self.folder) | got.saved
            if got.pulled:
                self.pulled.emit(got.pulled)
                self._again = True  # the next sync sees them in the library, and notes it
        elif isinstance(ev, Failed):
            self.trouble = ev.problem.message
            self._saved = saved_here(self.folder)
        self.changed.emit()
        if run.phase in (Phase.DONE, Phase.FAILED) and self._again:
            QTimer.singleShot(0, self.sync)

    def stop(self) -> None:
        """The app closes: an upload under way goes on, from its start, the next time it opens."""
        self.timer.stop()
        self._again = False
        self.driver.stop_now()


# ---------- the dialog ----------


@dataclass(frozen=True)
class OpenRequest:
    """What the sign-in form holds: the storage's own details, a Google account, or a sign-in code."""

    passphrase: str = field(repr=False)
    details: tuple[str, str, str, str] | None = field(default=None, repr=False)
    code: str = field(default="", repr=False)
    google: drive.Account | None = field(default=None, repr=False)
    new: bool = False  # they were told that this Google Drive holds no jobs, and want to start there


def browse(url: str) -> None:
    """Open Google's sign-in page, and no other, in the person's browser."""
    if url.startswith(f"{drive.AUTH_URL}?"):
        QDesktopServices.openUrl(QUrl(url, QUrl.ParsingMode.StrictMode))


GOOGLE, BUCKET, CODE = "Google Drive", "Cloudflare R2", "Sign-in code"  # the ways to sign in


class OnlineDialog(QDialog):
    """Sign in with a Google account, with a bucket's details, or with a code from a computer that is signed
    in to a bucket; once signed in, how things stand, the way for the next computer, and Sign Out."""

    def __init__(self, online: Online, parent: QWidget | None = None):
        super().__init__(parent)
        self.online = online
        self.setWindowTitle("Jobs Online")
        self.setModal(True)
        self.resize(560, 520)
        self.driver = RunDriver(self)
        self.driver.changed.connect(self._opened)
        self.client = drive.client()
        self._google: drive.Account | None = None  # allowed on Google's page; the passphrase may yet be wrong
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.pages = QStackedWidget()
        self.renew_btn = button("Sign In to Google Again", "primary", None, self.ask_google)
        self.renew_msg = InlineMessage()
        for page in (self._sign_in_page(), self._recovery_page(), self._account_page()):
            self.pages.addWidget(page)
        root.addWidget(self.pages, 1)
        online.changed.connect(self._say)
        self._show()

    def _page(self, title: str, *parts: QWidget) -> tuple[QWidget, QHBoxLayout]:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        t = label(title, name="PrefsTitle")
        t.setContentsMargins(20, 18, 20, 0)
        lay.addWidget(t)
        for p in parts:
            lay.addWidget(p)
        lay.addStretch(1)
        foot = QWidget()
        foot.setObjectName("ActionBar")
        foot.setFixedHeight(50)
        row = QHBoxLayout(foot)
        row.setContentsMargins(16, 0, 16, 0)
        lay.addWidget(foot)
        return page, row

    @staticmethod
    def _field(secret: bool = False, hint: str = "") -> QLineEdit:
        e = QLineEdit()
        e.setPlaceholderText(hint)
        if secret:
            e.setEchoMode(QLineEdit.EchoMode.Password)
        return e

    # ---------- signing in ----------

    def _sign_in_page(self) -> QWidget:
        self.which = Segmented([*([GOOGLE] if self.client else []), BUCKET, CODE])
        self.which.currentIndexChanged.connect(lambda i: self._way())
        self.address = self._field(hint="https://….r2.cloudflarestorage.com")
        self.bucket = self._field(hint="underprint")
        self.key_id = self._field()
        self.secret = self._field(secret=True)
        self.passphrase = self._field(secret=True, hint=f"At least {SHORTEST} characters: a few words, say")
        self.again = self._field(secret=True)
        google = form(
            [
                label(
                    "Your jobs are kept in your own Google Drive, in a folder of their own. Google opens in your "
                    "browser and asks you to allow it. Underprint can reach only the files it puts there itself, "
                    "and never sees your Google password.",
                    "hint",
                    wrap=True,
                ),
            ],
            margins=(20, 6, 20, 6),
            label_w=90,
        )
        bucket = form(
            [
                label(
                    "Your jobs are kept in a Cloudflare R2 bucket of your own: make an empty "
                    "bucket there, and an access key that may read and write that bucket alone.",
                    "hint",
                    wrap=True,
                ),
                ("Address", self.address),
                ("Bucket", self.bucket),
                ("Access key ID", self.key_id),
                ("Secret key", self.secret),
            ],
            margins=(20, 6, 20, 6),
            label_w=90,
        )
        self.lock_note = label("", "hint", wrap=True)
        self.lock = form(
            [
                ("Passphrase", self.passphrase),
                ("Again", self.again),
                self.lock_note,
            ],
            margins=(20, 0, 20, 6),
            label_w=90,
        )
        self.code = QPlainTextEdit()
        self.code.setPlaceholderText("UNDERPRINT-online-1:…")
        self.code.setFixedHeight(90)
        self.code_pass = self._field(secret=True)
        other = form(
            [
                label(
                    "On a computer that is signed in to your bucket, open Jobs Online and choose Copy Sign-in "
                    "Code.",
                    "hint",
                    wrap=True,
                ),
                ("Sign-in code", self.code),
                ("Passphrase", self.code_pass),
            ],
            margins=(20, 6, 20, 6),
            label_w=90,
        )
        self.ways = {GOOGLE: google, BUCKET: bucket, CODE: other}
        self.forms = QWidget()
        lay = QVBoxLayout(self.forms)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        for f in (google, bucket, self.lock, other):
            lay.addWidget(f)
        for e in (
            self.address,
            self.bucket,
            self.key_id,
            self.secret,
            self.passphrase,
            self.again,
            self.code_pass,
        ):
            e.textChanged.connect(self._ready)
        self.code.textChanged.connect(self._ready)
        top = form([self.which], margins=(20, 12, 20, 4))
        self.msg = InlineMessage()
        under = form([self.msg], margins=(20, 0, 20, 8))
        page, row = self._page("Jobs Online", top, self.forms, under)
        row.addStretch(1)
        row.addWidget(button("Cancel", None, None, self.reject))
        self.go = button("Sign In", "primary", None, self.start)
        self.go.setDefault(True)
        row.addWidget(self.go)
        self._way()
        return page

    def _way(self) -> None:
        """Show the form of the way chosen."""
        self._google = None
        self.msg.clear()
        way = self.which.currentText()
        for name, f in self.ways.items():
            f.setVisible(name == way)
        self.lock.setVisible(way != CODE)
        self.lock_note.setText(
            "Everything is locked with the passphrase before it leaves this computer: nobody else, "
            f"{'Google' if way == GOOGLE else 'Cloudflare'} included, can read it. On your next computer use the "
            "same one: jobs already there open with theirs, or with their recovery key."
        )
        self.go.setText("Sign In with Google" if way == GOOGLE else "Sign In")
        self._ready()

    def request(self) -> OpenRequest | None:
        """The form as filled, or None while something is missing."""
        way = self.which.currentText()
        if way == CODE:
            code, said = self.code.toPlainText().strip(), self.code_pass.text()
            return OpenRequest(said, code=code) if code and said else None
        said = self.passphrase.text()
        if way == GOOGLE:
            return OpenRequest(said, google=self._google) if said and said == self.again.text() else None
        details = tuple(e.text().strip() for e in (self.address, self.bucket, self.key_id, self.secret))
        details = (details[0].rstrip("/").removesuffix(f"/{details[1]}"), *details[1:])  # as R2 shows it
        return OpenRequest(said, details) if all(details) and said and said == self.again.text() else None

    def _ready(self) -> None:
        busy = self.driver.busy
        self.go.setEnabled(self.request() is not None and not busy)
        self.which.setEnabled(not busy)
        self.forms.setEnabled(not busy)
        self.renew_btn.setEnabled(not busy)

    def start(self, new: bool = False) -> None:
        req = self.request()
        if req is None or self.driver.busy:
            return
        req = replace(req, new=new)
        if self.which.currentText() == GOOGLE and req.google is None:
            if len(req.passphrase.strip()) < SHORTEST:
                self.msg.show_message(fault_words(VaultError(Why.WEAK)))
            else:
                self.ask_google()
            return
        self._run(run_open_vault, req, "Opening your jobs online…")

    def ask_google(self) -> None:
        self._google = None
        self._run(run_google_sign_in, self.client, "Asking Google…")

    def _run(self, target: Callable, req: object, words: str) -> None:
        self._told().show_message(words, "info")
        try:
            self.driver.start(EngineProcess(target, req))
        except OSError as e:
            self._told().show_message(f"Can't sign in: {e}")
        self._ready()

    def _told(self) -> InlineMessage:
        """Where the page in view says things."""
        return self.renew_msg if self.online.signed_in else self.msg

    def _failed(self, words: str) -> None:
        """Say it. A Google account stays chosen only while its passphrase may have been mistyped."""
        google, self._google = self._google, None
        if google and words == fault_words(VaultError(Why.NO_VAULT)):
            empty = f"The Google Drive of {google.email} holds no Underprint jobs yet."
            ways = f"{empty} Start there, or sign in again to choose another account."

            def start_there() -> None:
                if self.request() is None:
                    words = f"{empty} To start there, type the passphrase in both fields."
                    self.msg.show_message(words, "info", ("Start There", start_there))
                    return
                self._google = google
                self.start(new=True)

            self.msg.show_message(ways, "info", ("Start There", start_there))
        elif google and words == fault_words(VaultError(Why.WRONG_PASSPHRASE)):
            self._google = google
            self.msg.show_message(
                f"That passphrase does not open the jobs of {google.email}.",
                action=("Use Another Account", self.ask_google),
            )
        else:
            self._told().show_message(words)

    def _opened(self, run, ev) -> None:
        if isinstance(ev, Failed):
            self._failed(ev.problem.message)
        elif isinstance(ev, Browse):
            self._told().show_message(
                "Google has opened in your browser. Choose your account there and allow Underprint.",
                "info",
                ("Open Again", lambda: browse(ev.url)),
            )
            browse(ev.url)
        elif isinstance(ev, Finished) and isinstance(ev.outcome, drive.Account):
            if self.online.signed_in:
                self.renew_msg.clear()
                self._note = self.online.renew(ev.outcome)
                self._say()
            else:
                self._google = ev.outcome
                QTimer.singleShot(0, self, self._go_on)  # once this run's driver is free
        elif isinstance(ev, Finished):
            self._google = None
            access, code, recovery = ev.outcome
            for e in (self.secret, self.passphrase, self.again, self.code_pass):
                e.clear()
            self._note = self.online.sign_in(Account(access, code))
            if recovery:
                self.recovery.setText(recovery)
                self.pages.setCurrentIndex(1)
            else:
                self._show()
        self._ready()

    def _go_on(self) -> None:
        if self.isVisible() and self.request() is not None:  # not cancelled meanwhile
            self.start()
        elif self._google:
            self.msg.show_message(
                f"Google let you in as {self._google.email}. Type the passphrase in both fields.", "info"
            )

    # ---------- the recovery key, shown once ----------

    def _recovery_page(self) -> QWidget:
        self.recovery = label("", name="SheetTitle", wrap=True)
        self.recovery.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.kept = QCheckBox("I have saved the recovery key")
        self.kept.toggled.connect(lambda on: self.done_btn.setEnabled(on))
        body = form(
            [
                label(
                    "This opens your jobs if the passphrase is ever lost. It is shown this once and kept "
                    "nowhere. Without the passphrase and this key, nobody can open them, Underprint included.",
                    wrap=True,
                ),
                self.recovery,
                button("Copy", None, None, lambda: QGuiApplication.clipboard().setText(self.recovery.text())),
                label(
                    "Keep it in a password manager or on paper, with how you signed in.",
                    "hint",
                    wrap=True,
                ),
                self.kept,
            ],
            margins=(20, 12, 20, 12),
            gap=12,
        )
        page, row = self._page("Your Recovery Key", body)
        row.addStretch(1)
        self.done_btn = button("Done", "primary", None, self._recovery_kept)
        self.done_btn.setEnabled(False)
        row.addWidget(self.done_btn)
        return page

    def _recovery_kept(self) -> None:
        self.recovery.clear()
        self._show()

    def reject(self) -> None:
        """Esc and the close button: the recovery key is not passed by unread."""
        if self.pages.currentIndex() == 1 and not self.kept.isChecked():
            return
        super().reject()

    def done(self, result: int) -> None:
        """Closed, whichever way: nothing goes on waiting for Google."""
        self.driver.stop_now()
        self._google = None
        super().done(result)

    # ---------- signed in ----------

    def _account_page(self) -> QWidget:
        self._note = ""
        self.where = label("", wrap=True)
        self.state = label("", wrap=True)
        self.keep_note = label("", "hint", wrap=True)
        self.sync_btn = button("Sync Now", None, "online", self.online.sync)
        self.next_note = label("", "hint", wrap=True)
        self.code_btn = button("Copy Sign-in Code", None, "key", self.copy_code)
        body = form(
            [
                self.where,
                self.state,
                self.renew_btn,
                self.renew_msg,
                self.sync_btn,
                label(
                    "Each new job goes online by itself: its key, its names and its evidence (numbers measured "
                    "from the film), encrypted on this computer first. No film and no copy is ever sent.",
                    "hint",
                    wrap=True,
                ),
                self.code_btn,
                self.next_note,
                self.keep_note,
            ],
            margins=(20, 12, 20, 12),
            gap=10,
        )
        page, row = self._page("Jobs Online", body)
        row.addWidget(button("Sign Out…", "flat", None, self.ask_sign_out))
        row.addStretch(1)
        row.addWidget(button("Close", "primary", None, self.accept))
        return page

    def _show(self) -> None:
        self.msg.clear()
        self.renew_msg.clear()
        self.pages.setCurrentIndex(2 if self.online.signed_in else 0)
        self._ready()
        self._say()

    def _say(self) -> None:
        if (a := self.online.account) is not None:
            google = isinstance(a.access.connection, drive.Account)
            self.where.setText(
                f"Signed in to the Google Drive of {a.access.connection.email}."
                if google
                else f"Signed in to the bucket “{a.access.connection.bucket}”."
            )
            self.code_btn.setVisible(not google)
            again = self.online.trouble in (
                BucketError(Fault.NOT_ALLOWED).words,
                fault_words(VaultError(Why.GONE)),
            )
            self.renew_btn.setVisible(google and again and self.client is not None)
            self.next_note.setText(
                "On your next computer sign in with the same Google account and the same passphrase."
                if google
                else f"On your next computer choose {CODE}, paste the code and type your passphrase. The code "
                "opens nothing without it."
            )
        self.state.setText(self.online.words())
        self.keep_note.setText(self._note)
        self.sync_btn.setEnabled(not self.online.driver.busy)

    def copy_code(self) -> None:
        QGuiApplication.clipboard().setText(self.online.account.code)
        self.code_btn.setText("Copied")
        QTimer.singleShot(2000, self, lambda: self.code_btn.setText("Copy Sign-in Code"))

    def _held(self) -> bool:
        if not self.online.in_use():
            return False
        self.state.setText("A trace, or other work on a job, is running. Sign out when it has ended.")
        return True

    def ask_sign_out(self) -> None:
        if self._held():
            return
        behind = self.online.trouble or self.online.driver.busy
        Sheet(
            self,
            "Sign out on this computer?",
            "Jobs that came from online leave this computer. Those made here stay, and nothing online changes."
            + (
                " The last sync did not finish: what it had not sent is not online, and a check made here of a job "
                "from online is lost."
                if behind
                else ""
            ),
            [("Cancel", None), ("Sign Out", self._sign_out, "danger")],
        )

    def _sign_out(self) -> None:
        if self._held() or not self.online.sign_out():
            return
        self.driver.stop_now()
        self._show()
        if self.online.trouble:
            self.msg.show_message(self.online.trouble)
