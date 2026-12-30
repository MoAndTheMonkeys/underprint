"""Google Drive on this computer, for tests: what Underprint asks of it, no more, answered as Google documents
it (developers.google.com/workspace/drive/api). Unlike a bucket it takes two files of one name."""

import base64
import contextlib
import hashlib
import itertools
import json
import re
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlencode, urlsplit

from underprint_app.drive import Client


class FakeDrive:
    CLIENT, REFRESH = Client("test-client", "test-client-secret"), "test-refresh-token"
    EMAIL = "name.one@example.com"

    def __init__(self, page: int = 1000):
        self.files: dict[str, dict] = {}  # id: name, appProperties, createdTime, data
        self.uploads: dict[str, dict] = {}
        self.log: list[tuple[str, str]] = []
        self.fail = lambda method, path, query: None  # (HTTP status, Google's reason), or None
        self.unlisted = lambda id_: False  # a file it has and does not list yet
        self.tokens: list[str] = []  # the access tokens given out; only the last one is good
        self.page, self.ids = page, itertools.count(1)
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def _answer(self, code: int, body=b"", **headers):
                body = body if isinstance(body, bytes) else json.dumps(body).encode()
                self.send_response(code)
                for k, v in headers.items():
                    self.send_header(k.replace("_", "-"), v)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _error(self, code, reason):
                self._answer(code, {"error": {"code": code, "errors": [{"reason": reason}]}})

            def _handle(self):
                url = urlsplit(self.path)
                q = {k: v[0] for k, v in parse_qs(url.query, keep_blank_values=True).items()}
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                outer.log.append((self.command, self.path))
                if url.path == "/token":
                    return outer._token(self, {k: v[0] for k, v in parse_qs(body.decode()).items()})
                if not outer.tokens or self.headers.get("Authorization") != f"Bearer {outer.tokens[-1]}":
                    return self._error(401, "authError")
                if told := outer.fail(self.command, url.path, q):
                    return self._error(*told)
                outer._drive(self, url.path, q, body)

            do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = _handle

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.address = f"http://127.0.0.1:{self.server.server_port}"

    def browser(self, url: str, **answer: str) -> None:
        """The person's browser at Google's sign-in page: they allow it, or `answer` says otherwise."""
        self.asked = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
        self.grants = self.asked["scope"]
        said = answer or dict(code="the-code", state=self.asked["state"])
        self.shown = []

        def go():
            for q in ("/favicon.ico", f"/?{urlencode(said)}"):
                with contextlib.suppress(OSError):
                    self.shown.append(
                        urllib.request.urlopen(self.asked["redirect_uri"] + q, timeout=5).read()
                    )

        self.going = threading.Thread(target=go, daemon=True)
        self.going.start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    def add(self, key: str, data: bytes, at: str = "2026-12-30T10:00:00.000Z") -> str:
        """A file as another computer's Underprint leaves it."""
        return self._made({"name": key, "appProperties": {"underprint": key}}, data, at)

    def named(self, key: str) -> list[bytes]:
        return [f["data"] for f in self.files.values() if f["name"] == key]

    def _made(self, about: dict, data: bytes, at: str | None = None) -> str:
        n = next(self.ids)
        self.files[f"id{n}"] = about | {"createdTime": at or f"2026-12-30T12:00:{n:06.3f}Z", "data": data}
        return f"id{n}"

    def _shown(self, id_: str) -> dict:
        f = self.files[id_]
        about = {k: v for k, v in f.items() if k != "data"}
        return about | {"id": id_, "size": str(len(f["data"]))}  # Google writes a size as text

    def _token(self, h, form):
        if (
            "client_secret" not in form
        ):  # its documents call it optional; Google itself does not (30 Dec 2026)
            return h._answer(
                400, {"error": "invalid_request", "error_description": "client_secret is missing."}
            )
        if (form.get("client_id"), form["client_secret"]) != self.CLIENT:
            return h._answer(401, {"error": "invalid_client"})
        if form.get("grant_type") == "authorization_code":
            proof = base64.urlsafe_b64encode(hashlib.sha256(form["code_verifier"].encode()).digest())
            asked = self.asked
            if form["code"] != "the-code" or proof.decode().rstrip("=") != asked["code_challenge"]:
                return h._answer(400, {"error": "invalid_grant"})
            assert form["redirect_uri"] == asked["redirect_uri"], "Google compares the two"
            self.tokens.append("access-first")
            said = dict(access_token="access-first", expires_in=3599, token_type="Bearer")
            return h._answer(200, said | dict(refresh_token=self.REFRESH, scope=self.grants))
        if form.get("refresh_token") != self.REFRESH:
            return h._answer(400, {"error": "invalid_grant"})
        self.tokens.append(f"access-{len(self.tokens) + 1}")
        h._answer(200, {"access_token": self.tokens[-1], "expires_in": 3599, "token_type": "Bearer"})

    def _drive(self, h, path, q, body):
        if path == "/upload/drive/v3/files" and h.command == "POST":
            if q["uploadType"] == "multipart":
                edge = re.search(r"boundary=(\S+)", h.headers["Content-Type"])[1].encode()
                about, data = (p.partition(b"\r\n\r\n")[2] for p in body.split(b"--" + edge)[1:3])
                return h._answer(200, self._shown(self._made(json.loads(about), data[: -len(b"\r\n")])))
            uid = f"u{next(self.ids)}"
            self.uploads[uid] = {"about": json.loads(body), "data": b""}
            return h._answer(200, Location=f"{self.address}/upload/drive/v3/files?upload_id={uid}")
        if path == "/upload/drive/v3/files" and h.command == "PUT":
            return self._part(h, q["upload_id"], body)
        if path == "/upload/drive/v3/files" and h.command == "DELETE":
            self.uploads.pop(q["upload_id"], None)
            return h._answer(499)
        if path == "/drive/v3/about":
            return h._answer(200, {"user": {"emailAddress": self.EMAIL}})
        if path == "/drive/v3/files" and h.command == "GET":
            return self._list(h, q)
        if path == "/drive/v3/files" and h.command == "POST":  # a file with no content: a folder
            return h._answer(200, self._shown(self._made(json.loads(body), b"")))
        id_ = path.rpartition("/")[2]
        if id_ not in self.files:
            return h._error(404, "notFound")
        if h.command == "DELETE":
            del self.files[id_]
            return h._answer(204)
        data = self.files[id_]["data"]
        if m := re.fullmatch(r"bytes=(\d+)-(\d*)", h.headers.get("Range", "")):
            return h._answer(206, data[int(m[1]) : int(m[2]) + 1 if m[2] else None])
        return h._answer(200, data)

    def _part(self, h, uid, body):
        up = self.uploads[uid]
        if h.headers["Content-Range"].startswith("bytes */"):  # "how much of it do you have?"
            have = {"Range": f"bytes=0-{len(up['data']) - 1}"} if up["data"] else {}
            return h._answer(308, **have)
        start, end, size = map(
            int, re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)", h.headers["Content-Range"]).groups()
        )
        assert start == len(up["data"]) and end - start + 1 == len(body), "every byte once, in order"
        up["data"] += body
        if len(up["data"]) < size:
            assert len(body) % (256 << 10) == 0, "Google takes parts of a multiple of 256 KiB"
            return h._answer(308, Range=f"bytes=0-{end}")
        del self.uploads[uid]
        h._answer(200, self._shown(self._made(up["about"], up["data"])))

    def _list(self, h, q):
        assert "trashed = false" in q["q"], "a file in the bin is gone for its owner"
        m = re.search(r"appProperties has \{ key='([\w-]+)' and value='([^']+)' \}", q["q"])
        ids = [i for i, f in self.files.items() if not m or f["appProperties"].get(m[1]) == m[2]]
        ids = [i for i in ids if not self.unlisted(i)]
        start = int(q.get("pageToken", 0))
        more = {"nextPageToken": str(start + self.page)} if start + self.page < len(ids) else {}
        h._answer(200, {"files": [self._shown(i) for i in ids[start : start + self.page]]} | more)
