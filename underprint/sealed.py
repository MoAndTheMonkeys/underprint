"""How a job's own files are encrypted beside its key file: in chunks, under a key made from the job's.

    header   magic (16 bytes: the kind of file and its version) | salt (16 random bytes)
    chunks   nonce (12 random bytes) | AES-256-GCM of up to CHUNK bytes | tag (16 bytes)

Every chunk but the last holds exactly CHUNK bytes. The key is HKDF-SHA256 of the job's key with the
file's salt and an info string of its kind, so each file has its own key and a job's key opens no other
job's file. Each chunk's associated data is the header, the chunk's number and whether it is the last,
so a changed byte, a chunk moved, repeated or taken from another file, and a file cut short at any point
(even between chunks) all fail with `Damaged`. A chunk is handed out only once it is proven."""

from __future__ import annotations

import io
import os
import struct
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

SALT, NONCE, TAG = 16, 12, 16
CHUNK = 1 << 20  # bytes of the content per sealed chunk
FIRST = (
    16 + SALT + NONCE + CHUNK + TAG + 1
)  # bytes that show whose a file is: its first chunk, and if more follows


class Damaged(Exception):
    """The file does not open as what it should be; the words end a sentence about it."""


@dataclass(frozen=True)
class Kind:
    """One kind of sealed file: its first 16 bytes (the last 4 are its version), what its key is made
    with, and what a person calls it."""

    magic: bytes
    info: bytes
    name: str


def _key(job_key: bytes, salt: bytes, kind: Kind) -> bytes:
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF

    return HKDF(algorithm=hashes.SHA256(), length=32, salt=salt, info=kind.info).derive(job_key)


def _aad(header: bytes, index: int, last: bool) -> bytes:
    return header + struct.pack(">QB", index, 1 if last else 0)


def seal(
    kind: Kind,
    parts: Iterable[bytes],
    out: BinaryIO,
    job_key: bytes,
    between: Callable[[], None] | None = None,
) -> int:
    """Encrypt the bytes `parts` gives, in order, to `out`; return the bytes written. Streamed: at most
    two chunks are held. `between` runs once per part read (a cancel check, progress)."""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    header = kind.magic + os.urandom(SALT)
    aes = AESGCM(_key(job_key, header[len(kind.magic) :], kind))
    out.write(header)
    written, index, buf = len(header), 0, bytearray()

    def put(data: bytes, last: bool) -> int:
        nonce = os.urandom(NONCE)
        sealed = nonce + aes.encrypt(nonce, data, _aad(header, index, last))
        out.write(sealed)
        return len(sealed)

    for part in parts:
        if between:
            between()
        buf += part
        while len(buf) > CHUNK:  # strictly more: the chunk that ends the content is sealed last
            written += put(bytes(buf[:CHUNK]), False)
            del buf[:CHUNK]
            index += 1
    written += put(bytes(buf), True)
    return written


def opens(kind: Kind, path: Path, job_key: bytes) -> bool:
    """Whether a file is of this kind and this job's own. Asked before a file is deleted or replaced,
    since a key file can be edited to name any file beside it."""
    try:
        with open(path, "rb") as f:
            return begins(kind, f.read(FIRST), job_key)
    except OSError:
        return False


def begins(kind: Kind, first: bytes, job_key: bytes) -> bool:
    """`opens`, of a file's first FIRST bytes: its first chunk opens with the job's key."""
    try:
        next(unseal(kind, io.BytesIO(first), job_key))
        return True
    except Damaged:
        return False


def unseal(kind: Kind, src: BinaryIO, job_key: bytes) -> Iterator[bytes]:
    """The content, chunk by chunk, each given out only once proven. `Damaged` for a file that is not
    of this kind, was changed, cut short or reordered, or is not this job's."""
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    header = src.read(len(kind.magic) + SALT)
    if len(header) < len(kind.magic) + SALT or not header.startswith(kind.magic[:12]):
        raise Damaged(f"it is not a {kind.name}")
    if not header.startswith(kind.magic):
        raise Damaged("it was saved by a later version of Underprint")
    aes = AESGCM(_key(job_key, header[len(kind.magic) :], kind))
    step = NONCE + CHUNK + TAG
    index, record = 0, src.read(step)
    while True:
        if len(record) < NONCE + TAG:
            raise Damaged("it is cut short")
        nxt = src.read(step) if len(record) == step else b""
        last = not nxt
        try:
            data = aes.decrypt(record[:NONCE], record[NONCE:], _aad(header, index, last))
        except InvalidTag:
            raise Damaged(
                "it was changed or cut short since it was saved, or it is another job's "
                "(its key does not open it)"
                if index == 0
                else "it was changed or cut short since it was saved"
            ) from None
        yield data
        if last:
            return
        index, record = index + 1, nxt
