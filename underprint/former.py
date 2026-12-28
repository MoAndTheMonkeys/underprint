"""The app's former name, kept so that older copies can be traced and older folders are found. It is
written here as its bytes and nowhere else, because the app no longer goes by it; it is not a secret.

A copy already sent is traced with what was written into its key file and mark then, so none of these
values may ever change (tests/app/test_about.py holds them)."""

_NAME = bytes.fromhex("73656c616d61726b").decode("ascii")

SCHEME = f"{_NAME}-v2"  # drawn into every mark ever made (keys.py)
REFERENCE_MAGIC = (
    f"{_NAME.upper()}-REF".encode() + b"\x00\x00\x00\x01"
)  # begins a film's small copy (0.14, 0.15)
REFERENCE_INFO = f"{_NAME} saved reference v1".encode()  # and what its key is made with

FOLDER = _NAME.upper()  # the copies' and reports' folders then: a person who has them keeps them
