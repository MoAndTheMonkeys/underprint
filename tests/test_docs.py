"""What the documents say about phone recordings of a screen is what was measured, the same in each:
one real recording traced, every other test simulated; simulated recordings of a feature film were
named from 10 seconds up, and one of the short bench excerpt was named (a match)."""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
DOCS = ["docs/DETAILS.md", "docs/QUICKSTART.md"]


def phone_text(doc: str) -> str:
    """Every sentence about phone recordings of a screen in a document."""
    text = (ROOT / doc).read_text(encoding="utf-8")
    text = text.replace("\n", " ")
    return " ".join(
        s
        for s in re.split(r"(?<=[.!?])\s+", text)
        if re.search(r"phone recording", s, re.I) and "portrait phone clips" not in s
    )


@pytest.mark.parametrize("doc", DOCS)
def test_phone_recordings_are_described_as_measured(doc):
    said = phone_text(doc).lower()
    assert "simulated" in said, doc
    assert "nobody named" in said and "feature film" in said, f"{doc}: the feature's result"
    assert "10 seconds" in said, f"{doc}: how short a recording was named"
    assert "one real" in said, f"{doc}: one real recording, the rest simulated"
    assert "short" in said and "excerpt" in said and "match" in said, f"{doc}: the bench excerpt's result"
    for stronger in (
        "are not caught",
        "is not traced",
        "not caught.",
        "never traced",
        "are always traced",
        "is always traced",
        "proven in the field for",
    ):
        assert stronger not in said, f"{doc}: {stronger!r} claims more than was measured"
