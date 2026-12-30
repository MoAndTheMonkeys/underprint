"""A person's own Google Drive as the online vault's storage: the requests `s3.Bucket` makes of a bucket, made of
Drive. The person signs in with Google and allows only `SCOPE`: files Underprint made itself, never another.

The files lie in one folder. An object is a file that carries its key in `appProperties`, so a person may rename or move it and lose nothing.
Drive takes two files of one name and has no "only if there is none". So of files with one key the first made is
the object, for every computer, and one that finds it was not the first takes its own away.
Plain Python, no Qt: it runs in the engine's process.
"""

from __future__ import annotations

import base64
import hashlib
import http.client
import http.server
import json
import os
import re
import secrets
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import ClassVar, NamedTuple
from urllib.parse import parse_qs, quote, urlencode, urlsplit

from underprint.progress import CancelToken, check

from . import update
from .s3 import LOOPBACK, SMALL, TIMEOUT_S, BucketError, NoRedirect, Object, Why, fetch, refusal, tried

SCOPE = "https://www.googleapis.com/auth/drive.file"
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
API, TOKEN_URL = "https://www.googleapis.com", "https://oauth2.googleapis.com/token"
FILES, UPLOAD = "/drive/v3/files", "/upload/drive/v3/files"
WHOLE = 5 << 20  # up to this many bytes in one request, as Google asks; more goes in parts
PART = 16 << 20  # bytes per part of a large file: a multiple of 256 KiB, as Google asks
ABOUT = "id,size,createdTime,appProperties"
FOLDER = "application/vnd.google-apps.folder"
FOLDER_NAME = "Underprint (your jobs, encrypted: keep this folder)"
CLIENT_ENV = "UNDERPRINT_GOOGLE_CLIENT"


def _age(f: dict) -> tuple[str, str]:
    """Every computer orders the files of one key by this; the first is the object."""
    return f["createdTime"], f["id"]


class Client(NamedTuple):
    """Underprint, as Google knows it. Its secret is none (developers.google.com/identity/protocols/oauth2:
    an installed app's "is obviously not treated as a secret"), but Google signs nobody in without it, though
    its documents call it optional. What protects a sign-in is its proof (S256) and its way back."""

    id: str
    secret: str = ""

    def form(self) -> dict[str, str]:
        return dict(client_id=self.id, client_secret=self.secret)


def client() -> Client | None:
    """Underprint's own client, "ID secret" in `CLIENT_ENV`; None in a build Google does not know, which then
    does not offer to sign in with Google."""
    said = os.environ.get(CLIENT_ENV, "").split()
    return Client(*said) if len(said) == 2 else None


def _denied(e: BucketError) -> BucketError:
    """What a bucket calls a wrong key is, at Google, a sign-in to make again."""
    return BucketError(Why.NOT_ALLOWED, str(e)) if e.why is Why.DENIED else e


def _refusal(e: urllib.error.HTTPError) -> BucketError:
    """What Google's error means: it answers 403 to a full Drive and to too many requests as well."""
    try:
        reason = str(json.loads(e.read(1 << 16))["error"]["errors"][0]["reason"])
    except (OSError, ValueError, KeyError, IndexError, TypeError, http.client.HTTPException):
        return _denied(refusal(e))
    if reason == "storageQuotaExceeded":
        return BucketError(Why.FULL, reason)
    if reason in ("rateLimitExceeded", "userRateLimitExceeded"):
        return BucketError(Why.SERVER, reason, again=True)
    return _denied(refusal(e))


@dataclass(frozen=True)
class Account:
    """A person's Google sign-in, as this computer keeps it: what `vault.Connection` is to a bucket."""

    client: Client = field(repr=False)
    refresh_token: str = field(repr=False)
    email: str = ""  # whose Drive it is, for the person to see

    def open(self) -> Drive:
        return Drive(self.client, self.refresh_token, API, TOKEN_URL)

    def to_raw(self) -> dict[str, str]:
        return dict(kind="google", **self.client.form(), refresh_token=self.refresh_token, email=self.email)

    @staticmethod
    def from_raw(d: dict) -> Account:
        client = Client(str(d["client_id"]), str(d["client_secret"]))
        return Account(client, str(d["refresh_token"]), str(d["email"]))


def _open(method: str, url: str, body: bytes = b"", **headers: str):
    roots = urllib.request.HTTPSHandler(context=update.tls())  # a packaged Mac app finds none by itself
    head = {k.replace("_", "-"): v for k, v in headers.items()} | {"User-Agent": "underprint"}
    req = urllib.request.Request(url, body or None, head, method=method)
    return urllib.request.build_opener(NoRedirect, roots).open(req, timeout=TIMEOUT_S)


def _token(url: str, **form: str) -> dict:
    """Google's answer to a request for access."""

    def once():
        with _open("POST", url, urlencode(form).encode()) as r:
            return json.loads(r.read(SMALL))

    def refused(e: urllib.error.HTTPError) -> BucketError:  # 400 "invalid_grant": withdrawn, or too old
        return BucketError(Why.NOT_ALLOWED, "invalid_grant") if e.code == 400 else _denied(refusal(e))

    return tried(once, read=refused)


# ---------- Sign in with Google ----------

DONE = "Google has answered. Go back to Underprint; you can close this page."
NOT_DONE = "Underprint was not allowed in. Go back to Underprint to try again."


def sign_in(client: Client, show: Callable[[str], object], cancel: CancelToken | None = None) -> Account:
    """Have the person sign in on Google's own page, which `show` opens in their browser, and wait for its
    answer, which comes to this computer alone (RFC 8252). Their password is never Underprint's to see."""
    state, verifier = secrets.token_urlsafe(24), secrets.token_urlsafe(48)
    answer: dict[str, str] = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        timeout = 5

        def log_message(self, *a):
            pass

        def do_GET(self):
            q = {k: v[0] for k, v in parse_qs(urlsplit(self.path).query).items()}
            ours = secrets.compare_digest(q.get("state", "").encode(), state.encode())
            if ours:
                answer.update(q)
            body = (DONE if "code" in q else NOT_DONE).encode() if ours else b""
            self.send_response(200 if ours else 404)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    with http.server.ThreadingHTTPServer((LOOPBACK, 0), Handler) as here:
        here.timeout = 0.2
        back = f"http://{LOOPBACK}:{here.server_port}"
        proof = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
        ask = dict(client_id=client.id, redirect_uri=back, response_type="code", scope=SCOPE, state=state)
        ask |= dict(code_challenge=proof, code_challenge_method="S256", access_type="offline")
        ask |= dict(
            prompt="select_account consent"
        )  # without "consent" a second computer may get no lasting one
        show(f"{AUTH_URL}?{urlencode(ask)}")
        while not answer:
            check(cancel)
            here.handle_request()
    if "code" not in answer:
        raise BucketError(Why.NOT_ALLOWED, answer.get("error", ""))
    form = client.form() | dict(code=answer["code"], code_verifier=verifier, redirect_uri=back)
    got = _token(TOKEN_URL, grant_type="authorization_code", **form)
    if SCOPE not in got.get("scope", "").split() or not got.get("refresh_token"):
        raise BucketError(Why.NOT_ALLOWED, "Underprint may not keep files there")
    account = Account(client, got["refresh_token"])
    return replace(account, email=account.open().whose())


@dataclass
class Drive:
    ONLY_NEW_IS_SURE: ClassVar[bool] = False  # Google may list a new file late: `vault` looks once more
    client: Client = field(repr=False)
    refresh_token: str = field(repr=False)
    api: str = API
    token_url: str = TOKEN_URL
    _token: str = field(default="", init=False, repr=False)
    _folder: str = field(default="", init=False)

    # ---------- one request ----------

    def _access(self) -> str:
        if not self._token:
            ask = self.client.form() | dict(grant_type="refresh_token", refresh_token=self.refresh_token)
            self._token = _token(self.token_url, **ask)["access_token"]
        return self._token

    def _allowed(self, method: str, url: str, body: bytes = b"", **headers: str):
        """The answer to a request made with the person's access, renewed when it ran out (after an hour)."""
        for last in (False, True):
            try:
                return _open(method, url, body, Authorization=f"Bearer {self._access()}", **headers)
            except urllib.error.HTTPError as e:
                if e.code != 401 or last:
                    raise
                e.close()
                self._token = ""
        raise AssertionError("the last try answers or raises")

    def _url(self, path: str, query: dict[str, str]) -> str:
        return f"{self.api}{path}?{urlencode(query, quote_via=quote)}"

    def _ask(self, method: str, path: str, query: dict[str, str], body: bytes = b"", **headers: str) -> bytes:
        def once():
            with self._allowed(method, self._url(path, query), body, **headers) as r:
                return r.read(SMALL + 1)

        data = tried(once, read=_refusal)
        if len(data) > SMALL:
            raise BucketError(Why.DAMAGED, "larger than anything Underprint keeps there")
        return data

    def whose(self) -> str:
        """The address of the person whose Drive it is."""
        said = self._ask("GET", "/drive/v3/about", {"fields": "user(emailAddress)"})
        return str(json.loads(said)["user"]["emailAddress"])

    # ---------- files ----------

    def _files(self, key: str | None = None) -> list[dict]:
        """Every file of Underprint's, or those that carry `key`, the first made first."""
        return [f for f in self._found("underprint", key) if "underprint" in f.get("appProperties", {})]

    def _found(self, name: str, value: str | None) -> list[dict]:
        """Every file whose property `name` is `value` (None: every file), the first made first."""
        q = "trashed = false"
        if value is not None:
            q += f" and appProperties has {{ key='{name}' and value='{value}' }}"
        ask, out = {"q": q, "fields": f"nextPageToken,files({ABOUT})", "pageSize": "1000"}, []
        while True:
            d = json.loads(self._ask("GET", FILES, ask))
            out += d["files"]
            if not d.get("nextPageToken"):
                return sorted(out, key=_age)
            ask["pageToken"] = d["nextPageToken"]

    def _file(self, key: str) -> dict:
        found = self._files(key)
        if not found:
            raise BucketError(Why.NOT_FOUND, key)
        return found[0]

    def holds_something(self) -> bool:
        return bool(self._files())

    def list(self, prefix: str) -> list[Object]:
        first: dict[str, Object] = {}
        for f in self._files():
            key = f["appProperties"]["underprint"]
            if key.startswith(prefix):
                first.setdefault(key, Object(key, int(f["size"]), f["id"]))
        return [*first.values()]

    def head(self, key: str) -> Object | None:
        return next((Object(key, int(f["size"]), f["id"]) for f in self._files(key)), None)

    def get(self, key: str) -> bytes:
        return self._read(self._file(key)["id"])

    def _read(self, id_: str) -> bytes:
        return self._ask("GET", f"{FILES}/{id_}", {"alt": "media"})

    def begins(self, key: str, n: int) -> bytes:
        """The first `n` bytes of an object of any size."""
        id_ = self._file(key)["id"]
        return self._ask("GET", f"{FILES}/{id_}", {"alt": "media"}, Range=f"bytes=0-{n - 1}")[:n]

    def put(self, key: str, data: bytes, only_new: bool = False) -> None:
        """Write an object. `only_new`: never over one that is there; `Why.CHANGED` then."""
        before = self._files(key)
        if only_new and before:
            raise BucketError(Why.CHANGED, key)
        made = self._make(key, data)
        if only_new and (first := min([made, *self._files(key)], key=_age)["id"]) != made["id"]:
            self._drop(made["id"])
            if self._read(first) != data:  # else it is this one's own, made by a try whose answer was lost
                raise BucketError(Why.CHANGED, key)
        for f in before:
            self._drop(f["id"])

    def _about(self, key: str) -> bytes:
        """What a new file is told to be: its name, its key, and the folder it lies in. Two computers may each
        make the folder: nothing is looked for by it, so either will do."""
        if not self._folder:
            mark = ("underprint-folder", "1")
            if found := self._found(*mark):
                self._folder = found[0]["id"]
            else:
                about = {"name": FOLDER_NAME, "mimeType": FOLDER, "appProperties": dict([mark])}
                kind = "application/json; charset=UTF-8"
                said = self._ask(
                    "POST", FILES, {"fields": "id"}, json.dumps(about).encode(), Content_Type=kind
                )
                self._folder = json.loads(said)["id"]
        return json.dumps(
            {"name": key, "appProperties": {"underprint": key}, "parents": [self._folder]}
        ).encode()

    def _make(self, key: str, data: bytes) -> dict:
        """A new file, as Google then describes it."""
        edge = f"underprint{os.urandom(12).hex()}"
        body = (
            f"--{edge}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n".encode() + self._about(key)
            + f"\r\n--{edge}\r\nContent-Type: application/octet-stream\r\n\r\n".encode() + data
            + f"\r\n--{edge}--".encode()
        )  # fmt: skip
        kind = f"multipart/related; boundary={edge}"
        said = self._ask(
            "POST", UPLOAD, {"uploadType": "multipart", "fields": ABOUT}, body, Content_Type=kind
        )
        return json.loads(said)

    def _drop(self, id_: str) -> None:
        try:
            self._ask("DELETE", f"{FILES}/{id_}", {})
        except BucketError as e:
            if e.why is not Why.NOT_FOUND:  # gone already: another computer's doing, or a lost answer's
                raise

    def delete(self, key: str) -> None:
        for f in self._files(key):
            self._drop(f["id"])

    # ---------- large files ----------

    def upload(
        self,
        key: str,
        data: bytes,
        tick: Callable[[int], None] = lambda n: None,
        cancel: CancelToken | None = None,
    ) -> None:
        """Send bytes in parts; the object appears whole or not at all. `tick` hears the bytes sent."""
        if len(data) <= WHOLE:
            self.put(key, data)
            tick(len(data))
            return
        before, to = self._files(key), self._begin(key, len(data))
        try:
            at = 0
            while at < len(data):
                check(cancel)
                now = self._send(to, data, at, cancel)
                tick(now - at)
                at = now
        except BaseException:
            self._give_up(to)
            raise
        for f in before:
            self._drop(f["id"])

    def _begin(self, key: str, size: int) -> str:
        """Where Google takes the parts of a new file."""
        about = self._about(key)

        def once():
            kind = {"Content_Type": "application/json; charset=UTF-8", "X_Upload_Content_Length": str(size)}
            url = self._url(UPLOAD, {"uploadType": "resumable", "fields": "id"})
            with self._allowed("POST", url, about, **kind) as r:
                return r.headers.get("Location") or ""

        to = tried(once, read=_refusal)
        if not to.startswith(f"{self.api}/"):
            raise BucketError(Why.SERVER, "it did not start the upload")
        return to

    def _send(self, to: str, data: bytes, at: int, cancel: CancelToken | None) -> int:
        """Send the part that begins at `at`; how many bytes Google then has."""
        size, again = len(data), False

        def ask(about: str, body: bytes = b"") -> int:
            try:
                with self._allowed("PUT", to, body, Content_Range=about):
                    return size  # the last part: the file is there
            except urllib.error.HTTPError as e:
                if e.code != 308:  # "go on"
                    raise
                with e:
                    have = re.fullmatch(r"bytes=0-(\d+)", e.headers.get("Range") or "")
                    return int(have[1]) + 1 if have else 0  # of the bytes, not of this part

        def once() -> int:
            nonlocal again
            if again and (have := ask(f"bytes */{size}")) > at:  # it arrived; only the answer was lost
                return have
            again = True
            part = data[at : at + PART]
            if (have := ask(f"bytes {at}-{at + len(part) - 1}/{size}", part)) <= at:
                raise http.client.HTTPException("the part did not arrive")
            return have

        return tried(once, cancel, _refusal)

    def _give_up(self, to: str) -> None:
        """Google drops an upload that ended by itself after a week; this only spares it the wait."""
        try:
            with self._allowed("DELETE", to):
                pass
        except (OSError, http.client.HTTPException, BucketError):
            return

    def download(
        self,
        key: str,
        to: Path,
        size: int,
        tick: Callable[[int], None] = lambda n: None,
        cancel: CancelToken | None = None,
    ) -> None:
        """Fetch an object of `size` bytes to the file `to`: `s3.fetch`. A file is never written over, so
        its id says it is the same one throughout."""
        url = self._url(f"{FILES}/{self._file(key)['id']}", {"alt": "media"})

        def part(at: int):
            return self._allowed("GET", url, **({"Range": f"bytes={at}-"} if at else {}))

        fetch(part, Path(to), size, tick, cancel, _refusal)
