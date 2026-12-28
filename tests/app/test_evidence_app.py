"""A job's evidence in the app: made with every render, said on the Jobs page (and made there for an older
job), and all a trace, its pictures and its report need: no film."""

import json
import os
from fractions import Fraction
from pathlib import Path

import fake_engine
import pytest
from conftest import InlineEngine

from underprint.detect import Evidence
from underprint_app import jobs_page, mark_page, model, trace_page
from underprint_app.model import (
    Answer,
    ClipFacts,
    Finished,
    Library,
    LibraryEntry,
    Phase,
    Progressed,
    RecipientRow,
    RenderOutcome,
    RowStatus,
    Run,
    SearchOutcome,
    Started,
    TraceOutcome,
    Tried,
    Verdict,
    job_from_raw,
    job_to_raw,
    rows_for_progress,
)
from underprint_app.runner import evidence_note, run_files

KEY = bytes(range(32))
JOB = {  # a key file as Underprint 0.13 wrote it: no reference
    "version": 2,
    "job": "oldjob",
    "key_hex": KEY.hex(),
    "source": "",
    "source_sha256": "ab" * 32,
    "width": 1920,
    "height": 1080,
    "fps": "24/1",
    "n_frames": 240,
    "seg_frames": 24,
    "n_bits": 40,
    "exclude": [],
    "settings": {"alpha": 1.2},
    "recipients": [{"id": "r001", "name": "Name One", "file": "f.mp4", "sha256": ""}],
    "scheme": __import__("underprint.keys", fromlist=["SCHEME"]).SCHEME,
    "chain": "fps=24/1",
}
FIELD = {"file": "oldjob.evidence", "sha256": "ef" * 32, "size": 6}
SMALL = {  # the small copy of the film 0.14 and 0.15 saved
    "file": "oldjob.reference",
    "sha256": "ef" * 32,
    "size": 6,
    "plain_sha256": "01" * 32,
    "chain": "setpts=PTS-STARTPTS,fps=24/1",
    "width": 640,
    "height": 360,
}


# ---------- the Mark page ----------


def test_nothing_on_the_mark_page_asks_to_keep_the_film(window, fake_source, tmp_path):
    """The evidence is always made: there is no switch for it, and a job queued by 0.15 with its old
    switch still loads."""
    m = window().mark
    assert m.load_source(fake_source())
    m.add_names(["Name One"])
    raw = job_to_raw(m.current_job())
    assert not any("reference" in k for k in raw)
    assert job_from_raw({**raw, "save_reference": False}) == job_from_raw(raw)


def test_the_rows_stay_made_while_the_film_is_measured():
    rows = (RecipientRow("Name One"), RecipientRow("Name Two"))
    after = rows_for_progress(rows, Progressed("evidence", 0.97))
    assert all(r.status is RowStatus.DONE and r.progress == 1.0 for r in after)
    assert model.STAGE_WORDS["evidence"] == "Measuring the film for its evidence"


def renders_without_evidence(job, q, cancel, key=None) -> None:
    q.put(Started(os.getpid()))
    out = __import__("underprint_app.engine", fromlist=["x"]).expected_outputs(job)
    q.put(
        Finished(
            RenderOutcome(
                out[-1],
                tuple(out[:-1]),
                evidence_note(
                    "The evidence could not be saved: the drive holding K is full: 3 MB free. "
                    "The copies and the key are made."
                ),
            )
        )
    )


def test_evidence_that_could_not_be_saved_is_said_after_the_render(window, fake_source, monkeypatch, qtbot):
    monkeypatch.setattr(mark_page, "EngineProcess", InlineEngine)
    monkeypatch.setattr(mark_page, "run_render", renders_without_evidence)
    w = window()
    m = w.mark
    assert m.load_source(fake_source())
    m.add_names(["Name One"])
    m.render()
    qtbot.waitUntil(lambda: not m.driver.busy, timeout=10_000)
    text = m.rows_msg.text.text()
    assert "1 copy ready" in text and "could not be saved" in text and "drive holding K is full" in text
    assert "Keep the film until you have used Make Evidence on the Jobs page" in text


def test_the_engines_words_become_the_note_and_nothing_else_does():
    assert evidence_note("Encoding copies") == ""
    said = evidence_note("The evidence could not be saved: ffmpeg stopped. The copies and the key are made.")
    assert said.startswith("The evidence could not be saved") and "Make Evidence" in said


def test_a_killed_render_leaves_its_half_saved_evidence_to_be_removed(tmp_path):
    keys, copies = tmp_path / "keys", tmp_path / "copies"
    keys.mkdir()
    copies.mkdir()
    mine = keys / "job.evidence.abcd1234.tmp"
    mine.write_bytes(b"half")
    other = keys / "job.evidence.99999999.tmp"
    other.write_bytes(b"another run's")
    assert list(run_files("job", copies, keys, ["job_r001_A.mp4"], "abcd1234")) == [mine]


# ---------- the Jobs page ----------


def job_entry(tmp_path, evidence=False, original=True, small=False) -> LibraryEntry:
    keys = tmp_path / "keys"
    keys.mkdir(exist_ok=True)
    src = tmp_path / "film.mov"
    if original:
        src.write_bytes(b"the film")
    d = {**JOB, "source": str(src)}
    if evidence:
        d["evidence"] = FIELD
        (keys / FIELD["file"]).write_bytes(b"sealed")
    if small:
        d["reference"] = SMALL
        (keys / SMALL["file"]).write_bytes(b"sealed")
    man = keys / "oldjob.manifest.json"
    man.write_text(json.dumps(d), encoding="utf-8")
    return LibraryEntry(man, "oldjob", "2026-12-01T10:00:00", src, ("Name One",), None)


def jobs_window(window, entry):
    w = window()
    w.jobs.set_library(Library((entry,)))
    w.jobs.table.selectRow(0)
    return w, w.jobs


def test_each_job_says_whether_it_has_its_evidence(window, tmp_path):
    _, page = jobs_window(window, job_entry(tmp_path, evidence=True, original=False))
    assert page.details.values["Evidence"].text() == "saved"
    assert page.model.data(page.model.index(0, page.model.HEAD.index("Evidence"))) == "saved"
    assert not page.make_evidence_btn.isEnabled(), "a job with it needs nothing more, its film neither"
    (tmp_path / "keys" / FIELD["file"]).unlink()
    page.set_library(page.library)
    page.table.selectRow(0)
    assert page.details.values["Evidence"].text() == "missing"


@pytest.mark.parametrize("at_hand", ["original", "small"])
def test_an_older_job_offers_make_evidence_while_its_film_can_be_read(
    window, tmp_path, monkeypatch, qtbot, at_hand
):
    entry = job_entry(tmp_path, original=at_hand == "original", small=at_hand == "small")
    _, page = jobs_window(window, entry)
    assert page.details.values["Evidence"].text() == "not made"
    assert page.make_evidence_btn.isEnabled()
    monkeypatch.setattr(jobs_page, "EngineProcess", InlineEngine)
    monkeypatch.setattr(jobs_page, "run_make_evidence", fake_engine.makes_evidence)
    page.make_evidence_btn.click()
    qtbot.waitUntil(lambda: not page.evidence_driver.busy, timeout=10_000)
    assert page.details.values["Evidence"].text() == "saved"
    assert "neither its film nor its copies" in page.msg.text.text() and "oldjob" in page.msg.text.text()


def test_make_evidence_can_be_cancelled(window, tmp_path, monkeypatch, qtbot):
    entry = job_entry(tmp_path)
    _, page = jobs_window(window, entry)
    monkeypatch.setattr(jobs_page, "EngineProcess", InlineEngine)
    monkeypatch.setattr(jobs_page, "run_make_evidence", fake_engine.waits)
    page.make_evidence_btn.click()
    qtbot.waitUntil(lambda: page.evidence_driver.busy, timeout=5_000)
    assert page.make_evidence_btn.text() == "Cancel Evidence"
    page.make_evidence_btn.click()
    qtbot.waitUntil(lambda: not page.evidence_driver.busy, timeout=10_000)
    assert page.make_evidence_btn.text() == "Make Evidence" and "cancelled" in page.msg.text.text().lower()
    assert "evidence" not in json.loads(entry.manifest.read_text(encoding="utf-8"))


def test_without_its_film_an_older_job_cannot_make_it_and_says_why(window, tmp_path):
    _, page = jobs_window(window, job_entry(tmp_path, original=False))
    assert not page.make_evidence_btn.isEnabled()
    assert "original" in page.make_evidence_btn.toolTip().lower()


# ---------- the answer, the report and the evidence ----------


def test_the_report_of_a_film_that_is_gone_says_it_was_not_needed(tmp_path):
    import html

    from underprint_app import report

    man = tmp_path / "jobR.manifest.json"
    o = match(man)
    e = LibraryEntry(
        man, "jobR", "2026-12-01T10:00:00", tmp_path / "gone.mov", ("Name One", "Name Two"), None
    )
    text = html.unescape(report.report_html(report.Report(o, e, leak_facts(tmp_path))))
    assert "(not on this computer, and not needed)" in text and "reference" not in text.lower()


def test_the_app_removes_a_film_an_older_version_left_unencrypted(window, tmp_path, monkeypatch):
    import tempfile

    from underprint import reference

    root = tmp_path / "temp"
    root.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(root))
    left = root / f"{reference.PREFIX}crashed"
    left.mkdir()
    (left / reference.OWNER).write_text("999999999", encoding="ascii")
    (left / "reference.mkv").write_bytes(b"the film, unencrypted")
    window()
    assert not left.exists()


def leak_facts(tmp_path) -> ClipFacts:
    return ClipFacts(
        tmp_path / "leak.mp4", 640, 360, Fraction(24), 10.0, 240, False, None, False, 1000, "fps=24/1"
    )


def match(man: Path, evidence=None) -> SearchOutcome:
    rows = (model.ScoreRow("r002", "Name Two", 9.0, 0.9, -12.0, True),)
    t = TraceOutcome(
        Verdict.MATCH, ("Name Two",), rows, 9.0, 800, 900, 400, 1.0, 1e-6, 1, {}, 1, evidence=evidence
    )
    return SearchOutcome(Answer.MATCH, (Tried(man, "jobR", verdict=Verdict.MATCH),), 1, 1e-6, man, t)


def with_evidence(t, monkeypatch, tmp_path):
    """A finished answer in view with its evidence (as a trace gives it), the pictures' drawing left out."""
    man = tmp_path / "jobR.manifest.json"
    man.write_text(json.dumps({**JOB, "job": "jobR", "source": str(tmp_path / "Film.mp4")}))
    ev = Evidence(
        "24/1", 24, 240, 240, [[0, 0]], [24] * 10, [6] * 10, [1.0] * 10, {"r002": [0.1] * 10}, [[0, 0]]
    )
    o = match(man, ev)
    monkeypatch.setattr(type(t), "run", property(lambda self: Run(Phase.DONE, outcome=o)))
    t.shown = trace_page.Suspect(leak_facts(tmp_path))
    drawn = []
    monkeypatch.setattr(t.pair, "set_trace", lambda *a: drawn.append(a))
    return o, drawn


def test_show_evidence_opens_with_no_film_on_this_computer(window, monkeypatch, tmp_path):
    t = window().trace
    _, drawn = with_evidence(t, monkeypatch, tmp_path)
    t.card.evidence_btn.setEnabled(True)
    t.card.evidence_btn.setChecked(True)
    assert drawn[0][0].film_here is False


@pytest.mark.parametrize("damage", ["gone", "damaged"])
def test_show_evidence_with_a_key_file_gone_or_damaged_says_why(window, monkeypatch, tmp_path, damage):
    """A key file removed or damaged after the trace: Show Evidence raised in the window's code (nothing
    on screen in a packaged app), and the evidence was marked as made, so it stayed blank."""
    t = window().trace
    o, drawn = with_evidence(t, monkeypatch, tmp_path)
    if damage == "gone":
        o.manifest.unlink()
    if damage == "damaged":
        o.manifest.write_text("{not json", encoding="utf-8")
    t.card.evidence_btn.setEnabled(True)
    t.card.evidence_btn.setChecked(True)
    assert t._evidence_for is None and drawn == []
    said = t.result_msg.text.text()
    assert said.startswith("The pictures can't be shown:") and "key file" in said, said


def test_export_pdf_with_a_damaged_key_file_writes_the_report_without_its_pictures(
    window, monkeypatch, tmp_path
):
    from underprint_app import report

    t = window().trace
    o, _drawn = with_evidence(t, monkeypatch, tmp_path)
    o.manifest.write_text("{not json", encoding="utf-8")
    facts = leak_facts(tmp_path)
    monkeypatch.setattr(trace_page.TracePage, "result", property(lambda self: report.Report(o, None, facts)))
    written = []
    monkeypatch.setattr(
        report, "write_pdf", lambda path, r: written.append(r) or Path(path).write_bytes(b"%PDF")
    )
    assert t.export_pdf(tmp_path / "r.pdf") == tmp_path / "r.pdf"
    assert written and written[0].pictures is None
    said = t.result_msg.text.text()
    assert "Report saved" in said and "without its pictures" in said and "key file" in said, said
