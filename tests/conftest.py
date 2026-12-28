"""Hypothesis profiles. `mutants` (tools/mutants.py) neither reads nor writes saved examples and draws
the same cases every run, so a mutant is caught by the property itself, never by a replayed failure."""

import os
import tempfile

import pytest
from hypothesis import settings

settings.register_profile("mutants", database=None, derandomize=True)


@pytest.fixture(scope="session", autouse=True)
def own_temp_folder(tmp_path_factory):
    """What the code under test, and each process it starts, leaves in the temporary folder (the lock of a
    key file, engine logs, icons) goes with the test run's own files."""
    before = {k: os.environ.get(k) for k in ("TMPDIR", "TEMP", "TMP")}
    folder, was = str(tmp_path_factory.mktemp("temp")), tempfile.tempdir
    os.environ.update(dict.fromkeys(before, folder))
    tempfile.tempdir = folder
    yield
    tempfile.tempdir = was
    for k, v in before.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v
