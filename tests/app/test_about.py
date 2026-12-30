"""About names the version the app runs (underprint.__version__, the one version)."""

import underprint
from underprint import former


def test_about_shows_the_version(window):
    w = window()
    sheet = w._about()
    assert sheet.title.text() == f"Underprint {underprint.__version__}"
    assert "GNU Affero General Public License, version 3" in sheet.text.text(), "its licence"
    assert "github.com/MoAndTheMonkeys/underprint" in sheet.text.text(), "and where its source is"
    assert "The Qt Company Ltd." in sheet.text.text() and "LGPL v3" in sheet.text.text(), "Qt's own notice"
    assert "Made by MO and The Monkeys" in sheet.text.text()
    sheet.dismiss()


def test_the_window_says_which_version_it_is(window, qapp):
    """The title bar said "underprint" and no version: which build was open could only be found
    under Help > About."""
    from PySide6.QtWidgets import QLabel

    from underprint_app.model import app_title

    w = window()
    assert app_title() == f"Underprint {underprint.__version__}" and w.windowTitle() == app_title()
    brand = w.page_bar.brand
    said = [brand.findChild(QLabel, n).text() for n in ("Wordmark", "Version")]
    assert " ".join(said) == app_title(), "and in the window itself, top left"


def test_no_file_holds_what_the_app_was_called_before():
    """underprint/former.py makes that name from its bytes, and the old key files kept for the tests
    have a stand-in for it: nothing in the repository spells it."""
    import re
    import subprocess
    from pathlib import Path

    root = Path(__file__).parents[2]
    was = former.FOLDER
    old = re.compile(rf"{was[:4]}[\W_]?{was[4:]}|\b{was[:4]}\b", re.IGNORECASE)
    names = subprocess.run(["git", "ls-files", "-z"], cwd=root, capture_output=True, check=True).stdout
    found = []
    for name in filter(None, names.decode().split("\0")):
        path = root / name
        if path.is_file() and (
            old.search(name) or old.search(path.read_bytes().decode("utf-8", errors="ignore"))
        ):
            found.append(name)
    assert not found, f"the former name is spelled in: {found}"


def test_what_a_copy_already_sent_needs_never_changes():
    """Changed by one letter, every copy sent so far could no longer be traced."""
    import hashlib

    parts = former.SCHEME.encode(), former.REFERENCE_MAGIC, former.REFERENCE_INFO, former.FOLDER.encode()
    assert hashlib.sha256(b"|".join(parts)).hexdigest() == (
        "5da8de45d8206f6eb615f969d69bda2ad8c41d9bb787cdb40307ef882e745859"
    )
