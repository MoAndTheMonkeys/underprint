"""How a job's own files are sealed under its key (`sealed`): the format gives back exactly what went in,
and refuses, by name, anything changed, cut short, reordered or opened with another job's key."""

import io
import os

import pytest

from underprint import sealed
from underprint.sealed import Damaged

KEY = bytes(range(32))
OTHER = bytes(range(1, 33))
KIND = sealed.Kind(b"A-BOX\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x01", b"a test's key", "box")
HEADER = len(KIND.magic) + sealed.SALT


def seal(data: bytes, key: bytes = KEY) -> bytes:
    out = io.BytesIO()
    n = sealed.seal(KIND, [data[i : i + 300_000] for i in range(0, len(data), 300_000)], out, key)
    assert n == len(out.getvalue())
    return out.getvalue()


def unseal(blob: bytes, key: bytes = KEY) -> bytes:
    return b"".join(sealed.unseal(KIND, io.BytesIO(blob), key))


@pytest.mark.parametrize(
    "size",
    [0, 1, sealed.CHUNK - 1, sealed.CHUNK, sealed.CHUNK + 1, 3 * sealed.CHUNK, 2 * sealed.CHUNK + 12345],
)
def test_what_is_sealed_opens_to_the_very_same_bytes(size):
    data = os.urandom(size)
    blob = seal(data)
    assert unseal(blob) == data
    assert size < 16 or data[:64] not in blob


def test_two_seals_of_the_same_bytes_differ_salt_and_nonces_are_fresh():
    data = os.urandom(5000)
    a, b = seal(data), seal(data)
    assert a != b and unseal(a) == unseal(b) == data


def records(blob: bytes) -> tuple[bytes, list[bytes]]:
    head, rest = blob[:HEADER], blob[HEADER:]
    step = sealed.NONCE + sealed.CHUNK + sealed.TAG
    return head, [rest[i : i + step] for i in range(0, len(rest), step)]


def test_a_flipped_byte_anywhere_fails_closed():
    blob = bytearray(seal(os.urandom(2 * sealed.CHUNK + 999)))
    for at in (3, HEADER - 1, HEADER + 5, HEADER + sealed.CHUNK, len(blob) - 1):
        bad = bytearray(blob)
        bad[at] ^= 0x01
        with pytest.raises(Damaged):
            unseal(bytes(bad))


def test_a_missing_last_chunk_fails_closed():
    head, recs = records(seal(os.urandom(3 * sealed.CHUNK)))
    assert len(recs) == 3
    with pytest.raises(Damaged):
        unseal(head + b"".join(recs[:2]))
    with pytest.raises(Damaged):
        unseal(head + b"".join(recs[:-1]) + recs[-1][:100])  # the last cut short
    with pytest.raises(Damaged):
        unseal(head)  # no chunk at all


def test_swapped_or_repeated_chunks_fail_closed():
    head, recs = records(seal(os.urandom(3 * sealed.CHUNK)))
    for order in ([1, 0, 2], [0, 0, 2], [0, 1, 1, 2], [0, 2, 1]):
        with pytest.raises(Damaged):
            unseal(head + b"".join(recs[i] for i in order))


def test_a_chunk_from_another_file_of_the_same_job_fails_closed():
    data = os.urandom(2 * sealed.CHUNK)
    head_a, recs_a = records(seal(data))
    _, recs_b = records(seal(data))
    with pytest.raises(Damaged):
        unseal(head_a + recs_a[0] + recs_b[1])


def test_another_jobs_key_cannot_open_it():
    blob = seal(os.urandom(4000))
    with pytest.raises(Damaged, match="key"):
        unseal(blob, OTHER)


def test_a_file_of_another_kind_is_named_as_such():
    with pytest.raises(Damaged, match="not a box"):
        unseal(b"something else, just some bytes" * 10)


def test_the_damage_is_found_before_anything_after_it_is_given_out():
    """A reader takes a chunk only once it is proven: a damaged second chunk stops the stream before
    any of the second chunk's bytes are handed over."""
    data = os.urandom(2 * sealed.CHUNK + 10)
    blob = bytearray(seal(data))
    blob[HEADER + sealed.NONCE + sealed.CHUNK + sealed.TAG + sealed.NONCE + 7] ^= 0x80
    got = []
    with pytest.raises(Damaged):
        for part in sealed.unseal(KIND, io.BytesIO(bytes(blob)), KEY):
            got.append(part)
    assert b"".join(got) == data[: sealed.CHUNK]


def test_a_later_version_of_the_file_says_so_and_another_kind_never_opens():
    blob = seal(b"x" * 100)
    later = sealed.Kind(KIND.magic[:12] + b"\x00\x00\x00\x02", KIND.info, KIND.name)
    out = io.BytesIO()
    sealed.seal(later, [b"x"], out, KEY)
    with pytest.raises(Damaged, match="later version"):
        unseal(out.getvalue())
    other = sealed.Kind(KIND.magic, b"another use of the job's key", KIND.name)
    with pytest.raises(Damaged):
        b"".join(sealed.unseal(other, io.BytesIO(blob), KEY))
