"""Find whose copy a file is, across every job this computer knows, fastest test first.

1. Exact copy: the file's SHA-256 against every issued copy's in every manifest, and each job's
   source. The suspect is read whole every search. A file that is a job's source is a fact about
   that job: the other jobs are still searched (it may be another job's copy), and it answers only
   when no mark is found in them.
2. Same film: the file's activity over a few stretches, lined up with each job's film (the track
   in its evidence) and then checked as pictures. Jobs of other films are left out.
3. Hidden mark: detect against each job left, the one the file name points to first. The error
   chance is split over every job planned for reading (Bonferroni), so the chance of naming anyone
   who did not leak stays within it however many jobs are read; the search stops at the first job
   whose mark names someone (a mark that names nobody is kept, and the next job is read). Each read
   is recorded in that job's checks log.

No film is needed: a job's evidence (`underprint.forensic`) stands for it. It is beside the key file, or
online and downloaded when its job's turn comes. A job an older version made has none until its film is
measured, once: by the first search that finds the film, or the small copy that version saved.

The file name only orders the search; it is never evidence. Steps 1 and 2 never look at a key or
a codeword, so choosing which jobs to read cannot bias a verdict.
"""

from __future__ import annotations

import hashlib
import os
import re
import traceback
from collections.abc import Callable
from dataclasses import dataclass, replace
from fractions import Fraction
from pathlib import Path

import cv2
import numpy as np

from underprint import film, forensic
from underprint.checks import checks_log, checks_of, record_check
from underprint.detect import activity_track, detect, exact_result
from underprint.embed import Manifest, sha256
from underprint.errors import EngineError, EvidenceDamaged, TooShort
from underprint.progress import Cancelled, CancelToken, Meter, Progress, Reporter
from underprint.video import probe

from . import engine
from .model import (
    ORIGINAL_GAPS,
    Answer,
    ByHash,
    Film,
    Library,
    LibraryEntry,
    Problem,
    ProblemKind,
    SearchOutcome,
    SearchRequest,
    Tried,
    Verdict,
    not_read,
    original_gap,
    size_text,
    unchecked,
)
from .s3 import BucketError

SHARES = {"exact": 12, "film": 18, "mark": 70}  # rough share of a search's time per step


# ---------- what the search keeps between runs ----------


def _write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{os.urandom(3).hex()}.tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


TRACKS = "tracks-v3"  # v3: from the evidence; tracks kept by older versions are never used


class DiskMemo:
    """What a search keeps: films' activity tracks by content (the film's SHA-256 and the chain it was read
    through), one small file each, so engine processes share the folder without a lock, and so a job whose
    evidence is online is told from another film's without downloading it. The suspect's own digest and
    track are kept for the one search only."""

    def __init__(self, root: Path, log: Callable[[str], None] = lambda s: None):
        self.root, self._log = root, log
        self._digests: dict[Path, str] = {}
        self._tracks: dict[tuple, np.ndarray] = {}
        self.alignments: dict = {}  # detect's time maps and frame registrations, shared by
        self.registrations: dict = {}  # the jobs of one film in this search

    def sha256(self, path: Path, tick: Callable[[float], None] | None = None) -> str:
        """Read from the file's bytes, once in this search."""
        path = Path(path).resolve()
        if path not in self._digests:
            self._digests[path] = sha256(path, tick)
        return self._digests[path]

    def track(self, path: Path, chain: str, tick: Callable[[float], None]) -> np.ndarray:
        k = (Path(path).resolve(), chain)
        if k not in self._tracks:
            self._tracks[k] = activity_track(path, chain, tick)
        return self._tracks[k]

    def _keep(self, path: Path, data: bytes) -> None:
        """Write a cache file. The cache only saves time: a write that fails (a full drive, a file
        where the folder should be) is said in the log and the search goes on without it."""
        try:
            _write(path, data)
        except OSError as e:
            self._log(f"Could not keep {path.name} in the search's cache at {self.root}: {e}")

    def _track_path(self, sha: str, chain: str) -> Path:
        return self.root / TRACKS / f"{sha[:32]}_{hashlib.sha1(chain.encode('utf-8')).hexdigest()[:12]}.npy"

    def known_track(self, sha: str, chain: str) -> np.ndarray | None:
        try:
            with open(self._track_path(sha, chain), "rb") as f:
                return np.load(f, allow_pickle=False)
        except (OSError, ValueError):
            return None

    def put_track(self, sha: str, chain: str, track: np.ndarray) -> None:
        import io

        buf = io.BytesIO()
        np.save(buf, track, allow_pickle=False)
        self._keep(self._track_path(sha, chain), buf.getvalue())


# ---------- the jobs ----------


@dataclass(frozen=True)
class Job:
    """A job the search may read: its manifest, and its original if it was relinked."""

    manifest: Path
    original: Path | None = None


def known_jobs(library: Library, keys_dir: Path | None) -> tuple[Job, ...]:
    """Every job this computer knows: the library's (found or not: a key file on an unplugged drive
    is still a job, which the search lists as not checked), then manifests in the keys folder that
    are not in it (made with the command line, or before the library), newest first."""
    jobs = [Job(e.manifest, e.original) for e in library.entries]
    seen = {j.manifest.resolve() for j in jobs}
    try:
        found = sorted(Path(keys_dir).glob("*.manifest.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    except (OSError, TypeError):
        found = []
    jobs += [Job(p.resolve()) for p in found if p.resolve() not in seen]
    return tuple(jobs)


def relink_plan(
    library: Library, jobs: tuple[Job, ...], tried: tuple[Tried, ...], manifest: Path, path: Path
) -> tuple[LibraryEntry, ...]:
    """The library entries to keep after pointing `manifest`'s job at the film `path`: that job, and
    every other job made from the same film (the same source SHA-256 in its key file, wherever its
    source was) whose original the last search could not use (missing, not the same file, or
    unreadable) or is not there. A job known only from the keys folder joins the library, so its
    new original is kept. A wrong pick and then the right one leaves them all on the right one."""

    def source_sha(m: Path) -> str | None:
        try:
            return Manifest.load(m).source_sha256
        except Exception:
            return None

    def entry(m: Path) -> LibraryEntry | None:
        try:
            return (
                library.find(m)
                or next((e for e in library.entries if e.manifest.resolve() == m.resolve()), None)
                or engine.entry_from_manifest(m, None)
            )
        except Exception:
            return None

    film_sha = source_sha(manifest)
    gaps = {t.manifest.resolve() for t in tried if original_gap(t)}
    target = Path(manifest).resolve()
    out = []
    for m in dict.fromkeys([Path(manifest)] + [j.manifest for j in jobs]):
        e = entry(m)
        if e is None:
            continue
        if m.resolve() != target:
            if film_sha is None or source_sha(m) != film_sha:
                continue
            if m.resolve() not in gaps and e.original_path.exists():
                continue
        out.append(replace(e, original=None if path.resolve() == e.source else path.resolve()))
    return tuple(out)


def named_in(file_name: str, job: str) -> bool:
    """Whether a file name reads like one of this job's copies (`<job>_r001_...`)."""
    return re.match(rf"{re.escape(job)}_r\d{{3,}}(?:[_.]|$)", file_name) is not None


@dataclass
class _Loaded:
    job: Job
    m: Manifest
    original: Path
    film: forensic.Film | None = None  # its evidence, opened in this search
    problem: Problem | None = None  # why it has none to open
    differs: bool = False  # measured from an original that is not the one its copies were made from
    unseen: tuple[Fraction, film.Lineup] | None = None  # its best moments, their pictures not checked yet

    @property
    def track_key(self) -> tuple[str, str]:
        return self.m.source_sha256, self.m.chain


class _Evidence:
    """The jobs' evidence, each opened once in a search."""

    def __init__(
        self,
        memo: DiskMemo,
        steps: _Steps,
        fetch: Callable[..., None] | None,
        force: bool,
        cancel: CancelToken | None,
        log: Callable[[str], None],
    ):
        self._memo, self._steps, self._fetch, self._force = memo, steps, fetch, force
        self._cancel, self._log = cancel, log
        self._last: _Loaded | None = None  # the one job whose evidence stays in memory

    def online(self, j: _Loaded) -> bool:
        """Whether opening this job's evidence means downloading it first."""
        if self._fetch is None or j.m.evidence is None or j.film is not None:
            return False
        try:
            return self._file(j).stat().st_size != j.m.evidence["size"]
        except OSError:
            return True

    @staticmethod
    def _file(j: _Loaded) -> Path:
        return j.job.manifest.parent / j.m.evidence["file"]

    def _bring(self, j: _Loaded) -> None:
        size, got = j.m.evidence["size"], [0]

        def tick(n: int) -> None:
            got[0] += n
            self._steps.now(
                f"Downloading the evidence of {j.m.job}: {size_text(got[0])} of {size_text(size)}"
            )

        tick(0)
        self._fetch(j.job.manifest, tick, self._cancel)

    def _saved(self, j: _Loaded) -> forensic.Film:
        if self.online(j):
            self._bring(j)
        try:
            film = forensic.load(j.job.manifest, j.m)
            forensic.drop_small_copy(j.job.manifest)
            return film
        except EvidenceDamaged:
            if self._fetch is None:
                raise
            self._bring(j)
            return forensic.load(j.job.manifest, j.m)

    def _measured(self, j: _Loaded) -> forensic.Film:
        """An older job's film, read once: its evidence is saved beside its key file, or used for this
        search only when it cannot be (a read-only folder, an original that differs)."""

        def heard(p: Progress) -> None:
            self._steps.now(f"Measuring the film of {j.m.job}, only once: {p.done:.0%}")

        self._steps.now(f"Measuring the film of {j.m.job}, only once")
        film, own = forensic.measured(
            j.job.manifest, j.job.original, self._force, heard, self._log, self._cancel
        )
        j.m, j.differs = Manifest.load(j.job.manifest), not own
        return film

    def open(self, j: _Loaded) -> forensic.Film | None:
        """This job's evidence; None when it cannot be had (`j.problem` then says why)."""
        if j.film is not None or j.problem is not None:
            return j.film
        if self._last is not None and self._last.m.evidence is not None and not self._last.differs:
            self._last.film = None  # a film's evidence is large, and is beside its key file
        self._last = j
        why, offline = "", False
        if j.m.evidence is not None:
            try:
                j.film = self._saved(j)
            except BucketError as e:
                why, offline = (
                    f"its evidence is online and could not be downloaded. {e.words}".rstrip("."),
                    True,
                )
            except FAILURES as e:
                why = engine.evidence_words(e)
            if j.film is None and offline and not j.original.exists():
                j.problem = Problem(ProblemKind.GENERAL, f"{j.m.job} can't be read: {why}.")
                return None
            if j.film is None and not j.original.exists():
                j.problem = Problem(
                    ProblemKind.MISSING_ORIGINAL,
                    f"{j.m.job} can't be read: {why}. Put the file back from your backup of the keys folder, "
                    "or relink the original film to measure it again.",
                    path=j.original,
                )
                return None
        if j.film is None:
            try:
                j.film = self._measured(j)
            except FAILURES as e:
                j.problem = _original_problem(j, e)
                self._log(f"{j.m.job}: {type(e).__name__}: {e}")
                return None
        if not j.differs:
            self._memo.put_track(*j.track_key, j.film.track)
        return j.film

    def track(self, j: _Loaded) -> np.ndarray | None:
        """Its film's track: kept from an earlier search or sync, else from its evidence."""
        known = self._memo.known_track(*j.track_key) if j.film is None and j.m.evidence is not None else None
        if known is not None:
            return known
        film_ = self.open(j)
        return film_.track if film_ is not None else None


# ---------- progress ----------


class _Steps:
    """The search's progress: each step's share of the time, and one line saying what is happening
    now, carried on every report so the window always shows it."""

    def __init__(self, progress: Reporter | None, cancel: CancelToken | None):
        self.stage, self.text = "exact", ""
        self._out = progress
        self.meter = Meter(SHARES, self._emit, cancel)

    def _emit(self, p: Progress) -> None:
        if self._out:
            self._out(Progress(p.stage, p.done, p.message or self.text))

    def now(self, text: str) -> None:
        """What is happening, with the step and how far it is left as they are."""
        self.say(self.stage, text)

    def say(self, stage: str, text: str, frac: float = 0.0) -> None:
        self.stage, self.text = stage, text
        self.meter.at(stage, frac, text)


# ---------- the search ----------


def search(
    req: SearchRequest,
    progress: Reporter | None = None,
    cancel: CancelToken | None = None,
    log: Callable[[str], None] = lambda s: None,
) -> SearchOutcome:
    """Which copy of which job the file is (see the module's words)."""
    return _search(req, progress, cancel, log, DiskMemo(req.cache_dir, log))


def _search(
    req: SearchRequest,
    progress: Reporter | None,
    cancel: CancelToken | None,
    log: Callable[[str], None],
    memo: DiskMemo,
) -> SearchOutcome:
    steps = _Steps(progress, cancel)
    evidence = _Evidence(memo, steps, req.fetch, req.force, cancel, log)
    suspect = Path(req.suspect)
    info = probe(suspect)  # not a video: stop before reading it whole

    loaded, unread = [], []
    for job in req.jobs:
        try:  # every field checked as it loads: a damaged key file is this job's problem only
            m = Manifest.load(job.manifest)
            loaded.append(_Loaded(job, m, Path(job.original or m.source)))
        except Exception as e:
            unread.append(
                Tried(
                    job.manifest,
                    job.manifest.name.replace(".manifest.json", ""),
                    problem=_key_problem(job.manifest, e),
                )
            )

    # 1. exact copy
    size = suspect.stat().st_size
    steps.say("exact", f"Looking for an exact copy: reading the file ({size_text(size)})")
    h = memo.sha256(suspect, steps.meter.counter("exact", size))
    if not loaded:
        steps.meter.finish()
        return SearchOutcome(decide(tuple(unread))[0], tuple(unread), 0, req.epsilon, suspect_sha256=h)
    first = Path(req.first).resolve() if req.first else None
    loaded.sort(key=lambda j: (j.job.manifest.resolve() != first, not named_in(suspect.name, j.m.job)))
    exact = _exact(loaded, h, req, suspect)  # every job's issued copies, whichever job comes first
    if exact is not None:
        steps.meter.finish()
        return replace(exact, tried=exact.tried + tuple(unread), suspect_sha256=h)
    log("No issued copy has this file's SHA-256.")
    # The untouched source of a job: a fact about that job, which is not searched. It may still be
    # another job's copy (re-encoded, then used as a source), so the others are.
    sources = tuple(
        Tried(j.job.manifest, j.m.job, by_hash=ByHash.SOURCE) for j in loaded if j.m.source_sha256 == h
    )
    if sources:
        log(
            f"This file is the source of {', '.join(t.job for t in sources)}; the other jobs are still searched."
        )
    loaded = [j for j in loaded if j.m.source_sha256 != h]

    # 2. same film
    tried = _films(loaded, suspect, info.duration, steps, evidence) if loaded else {}
    log("Film: " + "; ".join(f"{j.m.job}: {tried[id(j)].film.value}" for j in loaded))

    # 3. hidden mark
    plan = [j for j in loaded if tried[id(j)].film in (Film.SAME, Film.UNKNOWN)]
    for j in plan:
        # Evidence still online is downloaded only when its job's turn to be read comes: the search may
        # have named someone before.
        if tried[id(j)].problem is None and not evidence.online(j) and evidence.open(j) is None:
            tried[id(j)] = replace(tried[id(j)], problem=j.problem)
    plan = [j for j in plan if tried[id(j)].problem is None]
    plan.sort(
        key=lambda j: (
            j.job.manifest.resolve() != first,
            not named_in(suspect.name, j.m.job),
            -tried[id(j)].seconds,
        )
    )
    k = len(plan)
    outcomes, warnings = {}, ()

    for i, j in enumerate(plan):
        t = tried[id(j)]
        steps.say("mark", f"Reading the hidden mark: job {i + 1} of {k}, {j.m.job}", i / k)
        if evidence.open(j) is None:  # it was online, and could not be downloaded or opened
            tried[id(j)] = replace(t, problem=j.problem)
            continue
        t = replace(t, differs=j.differs)
        if j.unseen is not None and _same_picture(suspect, j, *j.unseen):
            t = replace(t, film=Film.SAME)
        steps.say("mark", f"Reading the hidden mark: job {i + 1} of {k}, {j.m.job}", i / k)
        try:
            res = detect(
                j.job.manifest,
                suspect,
                epsilon=req.epsilon,
                tests=k,
                log=log,
                progress=lambda p, i=i: steps.meter.at("mark", (i + p.done) / k),
                cancel=cancel,
                memo=memo,
                film=j.film,
            )
        except TooShort:
            tried[id(j)] = replace(t, verdict=Verdict.NOT_ENOUGH)
            continue
        except FAILURES as e:  # this job only: the others are still read
            tried[id(j)] = replace(t, problem=engine.explain(e))
            log(f"{j.m.job}: {type(e).__name__}: {e}")
            continue
        except Cancelled:
            raise
        except Exception as e:  # a fault nobody foresaw: still this job's only, kept whole in the log
            tried[id(j)] = replace(t, problem=engine.explain(e))
            log(f"{j.m.job}: {''.join(traceback.format_exception(e)).rstrip()}")
            continue
        outcomes[id(j)], warning = _outcome(j, res, req, suspect, h)
        warnings += (warning,) if warning else ()
        tried[id(j)] = replace(t, verdict=Verdict(res.verdict))
        if res.verdict == "match":  # a mark that names nobody is kept, and the next job read
            break
    order = plan + [j for j in loaded if j not in plan]
    rows = sources + tuple(tried[id(j)] for j in order) + tuple(unread)
    answer, by = decide(rows)
    steps.meter.finish()
    source_file = by is not None and by.by_hash is ByHash.SOURCE
    deciding = next((j for j in loaded if by is not None and j.job.manifest == by.manifest), None)
    return SearchOutcome(
        answer,
        rows,
        k,
        req.epsilon,
        by.manifest if source_file else deciding.job.manifest if deciding else None,
        outcomes.get(id(deciding)) if deciding else None,
        source_file=source_file,
        suspect_sha256=h,
        warnings=warnings,
        duration_s=info.duration,
    )


def _by_hash(j: _Loaded, h: str, film: str | None = None) -> ByHash | None:
    """What the file's hash says about this job: its source, or another job's copy of its film."""
    if j.m.source_sha256 == h:
        return ByHash.SOURCE
    return ByHash.SAME_SOURCE if film is not None and j.m.source_sha256 == film else None


def _exact(loaded: list[_Loaded], h: str, req: SearchRequest, suspect: Path) -> SearchOutcome | None:
    """The answer the file's SHA-256 alone gives, if any: an issued copy. Every job's issued copies
    are compared, so the order of the jobs never decides; identical bytes recorded for different
    people are said to be so, and nobody is named. (A job's source answers only once the other jobs
    are searched: `search`.)"""
    hits = [(j, r) for j in loaded for r in j.m.recipients if r.sha256 == h]
    people = list(dict.fromkeys(r.name for _, r in hits))
    hit_jobs = {id(j) for j, _ in hits}
    if len(people) > 1:
        rows = tuple(
            Tried(j.job.manifest, j.m.job, verdict=Verdict.EXACT)
            if id(j) in hit_jobs
            else Tried(j.job.manifest, j.m.job, by_hash=_by_hash(j, h))
            for j in loaded
        )
        same = tuple(sorted((j.m.job, r.name, r.file) for j, r in hits))
        return SearchOutcome(Answer.IDENTICAL, rows, 0, req.epsilon, same_bytes=same)
    if hits:
        j, r = hits[0]
        rows = tuple(
            Tried(x.job.manifest, x.m.job, verdict=Verdict.EXACT)
            if id(x) in hit_jobs
            else Tried(x.job.manifest, x.m.job, by_hash=_by_hash(x, h, j.m.source_sha256))
            for x in [j] + [x for x in loaded if x is not j]
        )
        out, warning = _outcome(j, exact_result(j.m, r, req.epsilon), req, suspect, h)
        return SearchOutcome(
            Answer.EXACT, rows, 0, req.epsilon, j.job.manifest, out, warnings=(warning,) if warning else ()
        )
    return None


def _films(
    loaded: list[_Loaded], suspect: Path, duration: float, steps: _Steps, evidence: _Evidence
) -> dict[int, Tried]:
    """For each job, whether the suspect is its film: its film's activity track lined up with a few
    stretches of the suspect, then the best moments checked as pictures, or left for when the job's
    evidence is here (`_Loaded.unseen`)."""
    steps.say("film", "Looking up the films of your jobs")
    tracks = {id(j): evidence.track(j) for j in loaded}
    rates = {Fraction(j.m.fps) for j in loaded if tracks[id(j)] is not None}
    tick = steps.meter.counter("film", max(1.0, sum(film.looked_at(duration) * float(r) for r in rates)))
    n = len(loaded)
    steps.say("film", f"Comparing the picture with {n} {'job' if n == 1 else 'jobs'}")
    looks = {r: film.look(suspect, r, duration, tick) for r in rates}
    telling: dict[Fraction, bool] = {}
    lineups: dict[tuple, film.Lineup] = {}  # one line-up per film (track and clock), shared by its jobs
    pictures: dict[tuple, bool] = {}  # one picture check per film and line-up
    out = {}
    for j in loaded:
        base, track = Tried(j.job.manifest, j.m.job, differs=j.differs), tracks[id(j)]
        if track is None:
            # Only a gap an original fills asks for one; any other reason is said in its own words.
            gap = j.problem.kind in ORIGINAL_GAPS
            out[id(j)] = replace(base, film=Film.NO_ORIGINAL if gap else Film.UNKNOWN, problem=j.problem)
            continue
        seen = looks[Fraction(j.m.fps)]
        if not seen.tracks:
            out[id(j)] = replace(base, film=Film.UNKNOWN)
            continue
        film_key = (*j.track_key, j.differs, seen.fps)
        if film_key not in lineups:
            lineups[film_key] = film.lined_up(track, seen)
        lineup = lineups[film_key]
        base = replace(base, seconds=lineup.seconds)
        if film.enough(lineup, seen) or film.partial(lineup):
            # The motion lines up (or one stretch of it does). Pictures that confirm it make it the
            # same film; pictures that do not (a fade, a dark scene, a crop) say nothing: the mark is
            # read. Never "another film". Evidence still online is not downloaded to look.
            if film_key not in pictures and evidence.online(j):
                j.unseen = seen.fps, lineup
            elif film_key not in pictures and evidence.open(j) is not None:
                pictures[film_key] = _same_picture(suspect, j, seen.fps, lineup)
            out[id(j)] = replace(base, film=Film.SAME if pictures.get(film_key) else Film.UNKNOWN)
            continue
        if lineup.ambiguous:  # it fits this film at more than one moment: never another film
            out[id(j)] = replace(base, film=Film.UNKNOWN)
            continue
        if seen.fps not in telling:  # asked only when a job does not line up
            telling[seen.fps] = film.telling(seen)
        out[id(j)] = replace(base, film=Film.OTHER if telling[seen.fps] else Film.UNKNOWN)
    return out


def _same_picture(suspect: Path, j: _Loaded, fps: Fraction, lineup: film.Lineup) -> bool:
    try:
        return film.same_picture(suspect, j.film, fps, lineup)
    except FAILURES:
        return False


def _outcome(j: _Loaded, res, req: SearchRequest, suspect: Path, h: str):
    """The check as the card shows it, recorded in the job's checks log. A log that cannot be
    written (a read-only keys folder) leaves the verdict as it is, and the answer says so; one that
    cannot be read (damaged) only says its earlier checks could not be read."""
    relinked = j.job.original if j.job.original and j.job.original != Path(j.m.source) else None
    unread = False
    try:
        earlier = tuple(checks_of(j.job.manifest, h))  # this file's checks before this one
    except FileNotFoundError:
        earlier = ()  # no check of this job yet
    except Exception:
        earlier, unread = (), True
    try:
        record, n = record_check(j.job.manifest, suspect, res, relinked, req.force, suspect_sha256=h)
    except OSError as e:
        return engine.trace_outcome(res, {}, 0, earlier, unread), (
            f"Could not record this check in {checks_log(j.job.manifest)}: {e.strerror or e}. The answer stands; "
            "make the keys folder writable so later checks are counted."
        )
    return engine.trace_outcome(res, record, n, earlier, unread), None


# One job's failure, never the whole search's.
FAILURES = (EngineError, OSError, RuntimeError, ValueError, cv2.error)


def _original_problem(j: _Loaded, e: BaseException) -> Problem:
    """Why this job's film could not be measured. A named engine failure that is not about the film (a
    filter this ffmpeg lacks, no ffmpeg) keeps its own sentence: relinking would not help."""
    p = engine.explain(e, original=j.original)
    about = getattr(e, "path", None) or getattr(e, "filename", None)
    if p.kind is ProblemKind.MISSING_ORIGINAL:
        return replace(
            p,
            message=f"{j.m.job} was made by an older version of Underprint and its film has not been measured "
            f"yet. The original is not at {j.original}: relink it once, and it is not needed again.",
        )
    if p.kind is ProblemKind.WRONG_ORIGINAL or (
        isinstance(e, EngineError) and (about is None or Path(about) != j.original)
    ):
        return p
    return Problem(
        ProblemKind.BAD_ORIGINAL,
        f"The original video at {j.original} can't be read as this job's film. "
        "Relink it to trace against this job.",
        p.detail,
        j.original,
    )


def _key_problem(manifest: Path, e: Exception) -> Problem:
    if isinstance(e, FileNotFoundError):
        return Problem(
            ProblemKind.MISSING_KEY,
            f"Its key file was not found at {manifest}. Plug in the drive that "
            "holds it and trace again, or remove the job on the Jobs page.",
            str(e),
            manifest,
        )
    if isinstance(
        e, OSError
    ):  # there, but not to be read (no permission, a failing drive): never "can't write"
        return Problem(
            ProblemKind.INPUT,
            f"Its key file at {manifest} could not be opened "
            f"({e.strerror or type(e).__name__}). Check that you may read it and that its drive is "
            "connected, then trace again.",
            str(e),
            manifest,
        )
    return engine.explain(e)


def decide(tried: tuple[Tried, ...]) -> tuple[Answer, Tried | None]:
    """The answer, strongest first, and the job it comes from. Once nothing is found, a job the
    search could not check rules out every answer that would clear it."""
    for answer, verdict in (
        (Answer.EXACT, Verdict.EXACT),
        (Answer.MATCH, Verdict.MATCH),
        (Answer.MIXED, Verdict.NO_MATCH),
    ):
        hit = next((t for t in tried if t.verdict is verdict), None)
        if hit:
            return answer, hit
    # The file is a job's untouched source, and no other job's mark was found in it.
    source = next((t for t in tried if t.by_hash is ByHash.SOURCE), None)
    if source:
        return Answer.NOT_OURS, source
    blocked = next((t for t in tried if t.film in (Film.SAME, Film.UNKNOWN) and original_gap(t)), None)
    if blocked:
        return Answer.NEEDS_ORIGINAL, blocked
    missing = next((t for t in tried if original_gap(t)), None)
    if missing:
        return Answer.NEEDS_ORIGINAL, missing
    if any(unchecked(t) for t in tried):
        return Answer.INCOMPLETE, None
    # Too little read says "too damaged" only of our film, its pictures confirmed; of a file whose
    # motion merely lined up it says nothing (no mark of ours found, nobody cleared).
    damaged = next((t for t in tried if t.film is Film.SAME and t.verdict is Verdict.NOT_ENOUGH), None)
    if damaged:
        return Answer.DAMAGED, damaged
    compared = [t for t in tried if t.film in (Film.SAME, Film.OTHER, Film.UNKNOWN)]
    clean = next((t for t in tried if t.film is Film.SAME and t.verdict is Verdict.NOT_FOUND), None)
    if clean:
        return Answer.NOT_OURS, clean
    read = next((t for t in tried if t.verdict is Verdict.NOT_ENOUGH), None) or next(
        (t for t in tried if t.verdict is not None), None
    )
    if read:
        return Answer.UNMARKED, read
    if any(not_read(t) for t in tried):  # its film lined up, its mark was never read: not checked
        return Answer.INCOMPLETE, None
    return (Answer.OTHER_FILM if compared else Answer.NO_JOBS), None
