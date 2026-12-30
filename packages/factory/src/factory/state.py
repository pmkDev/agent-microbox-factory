"""What the controller has to know after a restart, in one folder on its disk.

`state.json` holds the work items with their runs. It is written before each step that cannot be
taken twice. `stopped` is there while the operator has stopped everything. `records` holds the
evidence records (`factory/record.py`).
"""

import fcntl
import json
import os
from collections.abc import Callable, Iterator
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import IO, Any

from factory.criteria import Criterion, CriterionState
from factory.findings import file_of
from factory.foreman import Way, allowed_ways
from factory.patch import matching

_VERSION = 1


class StateError(Exception):
    """The state cannot be read, written or used. Without it, no limit would hold."""


# The stage before the blueprint's: the target repository's own checks, before anything is changed.
BASELINE = "baseline"
# The stage of a run that proposes the next step. The Open Factory Spec keeps this name free.
FOREMAN = "foreman"


@dataclass
class Attempt:
    """One run, or a start of which nobody knows yet whether it became one."""

    # The handed-over repository. AMP gives it to one run only, so it finds that run again.
    repository_id: str
    run_id: str | None = None
    over: bool = False
    # Its name in the blueprint, `BASELINE` or `FOREMAN`.
    stage: str = ""
    # For the evidence record: who works on it, on the commit that AMP got, since when.
    worker: str | None = None
    agent: str | None = None
    start_commit: str | None = None
    started_at: str | None = None
    # Of the controller that started it. An older state has none.
    controller_version: str | None = None


@dataclass(frozen=True)
class StageWork:
    """What a run at one stage is told, and where the blueprint leads from there."""

    worker: str
    agent: str
    model: str
    # Without the issue.
    prompt: str
    # What has to hold before the ways on are open.
    proof: str
    ways: list[Way]
    # The further files of its worker's skills, `packed`. An older state has none.
    skill_files: str = ""

    @property
    def is_solution(self) -> bool:
        """Its worker makes the tests pass that were proven before: a fix, or a feature."""
        return self.proof in ("fixed", "built")

    @property
    def is_test_review(self) -> bool:
        """Its worker judges what another one wrote, and changes nothing."""
        return self.proof == "agreed"

    @property
    def is_review(self) -> bool:
        """No run of this factory: the controller waits for a review of the draft."""
        return self.proof == "reviewed"


@dataclass(frozen=True)
class Foreman:
    worker: str
    agent: str
    model: str
    prompt: str
    # As in `StageWork`.
    skill_files: str = ""


@dataclass(frozen=True)
class StageResult:
    """What came of a run at a stage."""

    stage: str
    run_id: str
    # For people and for the foreman.
    text: str
    # The label that the issue gets when it ends with this.
    label: str
    proven: bool
    # Why the work ends without what the factory was to deliver, when it ends with this.
    aborted: str = ""
    # What the foreman wanted of this run.
    note: str = ""
    # Whether the run came as far as a judgement about its proof.
    judged: bool = False


@dataclass(frozen=True)
class ProvenPatch:
    """What a run changed, with the proof that its stage requires (`Outcome.patch`)."""

    run_id: str
    patch: str
    # Of the test in it.
    test_name: str = ""
    # Of a feature, where each criterion stands with these tests.
    criteria: list[CriterionState] = field(default_factory=list[CriterionState])
    # Of a feature, the files with tests that were there and are changed (`Outcome.changed_tests`).
    changed_tests: list[tuple[str, int]] = field(default_factory=list[tuple[str, int]])

    @classmethod
    def read(cls, kept: dict[str, Any]) -> "ProvenPatch":
        states = [
            CriterionState(
                Criterion(**one["criterion"]),
                one["state"],
                tuple((name, fails) for name, fails in one["tests"]),
            )
            for one in kept.get("criteria", [])
        ]
        fields = dict(kept)
        fields["criteria"] = states
        fields["changed_tests"] = [(file, one) for file, one in kept.get("changed_tests", [])]
        return cls(**fields)


@dataclass
class Assignment:
    """What is to be done about an issue, as it was when it was released and its work began, and
    how far that is.

    It is kept because the work takes several runs: a later edit of the issue or of the factory's
    files changes nothing of it.
    """

    # The one that is worked on, or was last.
    stage: str
    stages: dict[str, StageWork]
    foreman: Foreman
    # Its title, its text and the comments that count.
    issue: str
    test_paths: list[str]
    protected_paths: list[str]
    # What a person released with a ticket for a feature. A bug has none.
    criteria: list[Criterion] = field(default_factory=list[Criterion])
    # What the foreman wants of the run at this stage.
    note: str = ""
    results: list[StageResult] = field(default_factory=list[StageResult])
    # Whether the foreman is to choose what comes next, and why its last proposal was refused.
    is_asked: bool = False
    refusal: str = ""
    # The test that fails because of the bug, and then the fix on top of it. For a feature, the
    # tests of its criteria, and then the feature.
    test: ProvenPatch | None = None
    fix: ProvenPatch | None = None
    # Each builds on the one before. The draft has this many of them.
    reworks: list[ProvenPatch] = field(default_factory=list[ProvenPatch])
    pushed_reworks: int = 0
    # The commit on GitHub that the branch is about to be moved to.
    next_commit: str | None = None
    # How often a review of the draft sent the work back, how often one of the tests did, and what
    # the last one said must be fixed.
    rework_rounds: int = 0
    correction_rounds: int = 0
    findings: list[str] = field(default_factory=list[str])

    @property
    def proven_patches(self) -> list[ProvenPatch]:
        """In the order in which they build on each other."""
        return [*filter(None, [self.test, self.fix]), *self.reworks]

    @property
    def findings_for_rework(self) -> list[str]:
        """Those that the worker who gets them can act on: a rework may change no test."""
        if self.fix is None:
            return self.findings
        return [one for one in self.findings if not matching([file_of(one)], self.test_paths)]

    def patches_before(self, stage: str) -> list[str]:
        """What a run at this stage finds changed in its files. The foreman gets all that is proven
        to read, a fix is built on it, and another test is written without it. The tests of a
        feature are what their review reads, and what a correction starts from."""
        builds_on = stage == FOREMAN or (
            stage != BASELINE
            and (
                self.stages[stage].is_solution
                or self.stages[stage].is_test_review
                or self.is_correction(stage)
            )
        )
        if not builds_on:
            return []
        return [proven.patch for proven in self.proven_patches]

    @property
    def awaits_test_review(self) -> bool:
        """Whether the tests that the last run has proven are still to be reviewed."""
        ways = self.stages[self.results[-1].stage].ways
        return self.results[-1].proven and any(
            way.stage in self.stages and self.stages[way.stage].is_test_review for way in ways
        )

    def is_correction(self, stage: str) -> bool:
        """Whether a run at this stage goes on from tests that a review found wanting."""
        return self.stages[stage].proof == "specified" and self.correction_rounds > 0

    def prove(self, proven: ProvenPatch) -> None:
        """The run at the stage in work has proven what it had to. A review proves no patch."""
        if self.stages[self.stage].is_test_review:
            return
        if not self.stages[self.stage].is_solution:
            self.test = proven
        elif self.fix is None:
            self.fix = proven
        else:
            self.reworks.append(proven)

    @property
    def allowed_ways(self) -> tuple[Way, ...]:
        """Where the work can go on after its last result."""
        ways = self.stages[self.stage].ways
        return allowed_ways(self.stage, self.results[-1].proven, ways)

    @property
    def shown(self) -> StageResult | None:
        """The result that people get: the last one, but none makes an earlier proof undone. What a
        review of the tests says is shown next to them."""
        proven = [
            result
            for result in self.results
            if result.proven and not self.stages[result.stage].is_test_review
        ]
        return (proven or self.results or [None])[-1]

    def go_to(self, stage: str, note: str = "") -> None:
        self.stage, self.note = stage, note
        self.is_asked, self.refusal = False, ""

    @classmethod
    def read(cls, kept: dict[str, Any]) -> "Assignment":
        """From what `asdict` made of it."""
        if "stages" not in kept:
            raise StateError(
                "An issue is in work since an older version of the factory, and this one cannot go "
                "on with it. Let the older version finish it first."
            )
        fields = dict(kept)
        fields["foreman"] = Foreman(**kept["foreman"])
        fields["criteria"] = [Criterion(**one) for one in kept.get("criteria", [])]
        fields["results"] = [StageResult(**result) for result in kept["results"]]
        for name in ("test", "fix"):  # they came later, and an older state has none
            fields[name] = ProvenPatch.read(kept[name]) if kept.get(name) else None
        fields["reworks"] = [ProvenPatch.read(rework) for rework in kept.get("reworks", [])]
        fields["stages"] = {
            name: StageWork(ways=[Way(**way) for way in work.pop("ways")], **work)
            for name, work in kept["stages"].items()
        }
        return cls(**fields)


@dataclass
class Baseline:
    """What the checks came to on a commit as it is. One result serves every issue there."""

    ended_at: str
    # Why nothing can be proven on this commit, for people, or None when every check passed.
    broken: str | None = None
    # For the evidence record: the run of the checks, and why in short.
    run_id: str | None = None
    reason: str | None = None


@dataclass
class WorkItem:
    factory: str
    # `pull` or `issue`.
    kind: str
    repository: str
    number: int
    # The label event that released it: another release makes another work item.
    release: str
    released_by: str
    released_at: str
    # The commit its runs start from. Two commits of a pull request are two work items.
    commit: str
    # The one that has to answer in its last run.
    model: str
    attempts: list[Attempt] = field(default_factory=list[Attempt])
    # The UTC day of its first run.
    day: str | None = None
    # What is to be said on GitHub. It is kept until GitHub has it: a second run costs money.
    result: str | None = None
    done: bool = False
    # Of an issue, from the moment when work on it begins.
    assignment: Assignment | None = None
    # Of the factory whose instructions it gets, from the same moment. An older state has none.
    fingerprint: str = ""
    # Of the controller, from the same moment: `safe`, `free`, or empty when nobody said. Once free
    # mode had a part in it, it stays `free`.
    mode: str = ""
    # The label that says how it stands with an issue, and the last one that GitHub got.
    label: str | None = None
    labelled: str | None = None
    # Whether a draft with the fix of an issue is still to be opened.
    needs_draft: bool = False
    # The newest commit of its branch, known before the draft is asked for.
    draft_commit: str = ""
    # Those that it had before, and the number of the draft once it is open.
    earlier_commits: list[str] = field(default_factory=list[str])
    draft: int | None = None

    @property
    def key(self) -> str:
        what = f"{self.repository}#{self.number}"
        commit = f"@{self.commit}" if self.kind == "pull" else ""
        return f"{self.factory}: {self.kind} {what}{commit} {self.release}"

    @property
    def last(self) -> Attempt | None:
        return self.attempts[-1] if self.attempts else None

    @property
    def has_run(self) -> bool:
        """Whether a run goes on, or may go on."""
        return self.last is not None and not self.last.over

    @property
    def is_busy(self) -> bool:
        """Whether it has a run, or is an issue between two of them."""
        return self.has_run or (
            self.assignment is not None and self.result is None and not self.done
        )

    @property
    def in_work(self) -> bool:
        return not self.done and (self.is_busy or self.result is not None)

    def runs(self, stage: str) -> int:
        """How many of its runs count for the limit at this stage: the baseline has its own."""
        return sum((a.stage == BASELINE) == (stage == BASELINE) for a in self.attempts)

    def __str__(self) -> str:
        commit = f" at {self.commit[:10]}" if self.commit else ""
        return f"{self.repository}#{self.number}{commit}"


class StopMark:
    """The file that is there while the operator has stopped everything."""

    def __init__(self, folder: Path) -> None:
        self._file = folder / "stopped"
        # The last one that was lifted. It keeps the time at which it was set.
        self._lifted = folder / "stopped.last"

    @property
    def is_set(self) -> bool:
        return is_there(self._file)

    def last_set_at(self) -> str | None:
        """When the operator last stopped everything, also when work can start again since."""
        for file in (self._file, self._lifted):
            try:
                return as_time(datetime.fromtimestamp(file.stat().st_mtime, UTC))
            except OSError:
                continue
        return None

    def set(self) -> None:
        self._change(self._file.touch)

    def clear(self) -> None:
        if not self._file.parent.is_dir():
            raise StateError(f"{self._file.parent}: is not a directory")
        self._change(self._lift)

    def _lift(self) -> None:
        if self.is_set:
            self._file.replace(self._lifted)

    def _change(self, change: Callable[[], None]) -> None:
        try:
            change()
        except OSError as error:
            raise StateError(f"{self._file}: cannot be written: {error.strerror}") from error


class State:
    def __init__(self, folder: Path, *, to_write: bool) -> None:
        """`to_write` keeps every other controller off this state until the program ends."""
        self._folder = folder
        self._file = folder / "state.json"
        self.stop = StopMark(folder)
        self.items: dict[str, WorkItem] = {}
        # For each release of a stranger's pull request, the commit that was released.
        self.released_commits: dict[str, str] = {}
        # By repository and commit.
        self.baselines: dict[str, Baseline] = {}
        # What was said on GitHub and must not be said twice.
        self.said: list[str] = []
        if not folder.is_dir():
            raise StateError(f"{folder}: is not a directory")
        self._lock = self._locked() if to_write else None
        self._read()

    def _read(self) -> None:
        try:
            document: Any = json.loads(self._file.read_text())
        except FileNotFoundError:
            return
        except (OSError, ValueError) as error:
            raise StateError(f"{self._file}: cannot be read: {error}") from error
        try:
            if document["schemaVersion"] != _VERSION:
                raise StateError(f"{self._file}: is of another version of the factory")
            for entry in document["items"]:
                attempts = [Attempt(**attempt) for attempt in entry.pop("attempts")]
                assignment = entry.pop("assignment", None)
                item = WorkItem(
                    **entry,
                    attempts=attempts,
                    assignment=Assignment.read(assignment) if assignment else None,
                )
                self.items[item.key] = item
            self.released_commits = dict(document["releasedCommits"])
            # It came later, and an older state has none.
            baselines = document.get("baselines", {})
            self.baselines = {key: Baseline(**kept) for key, kept in baselines.items()}
            self.said = list(document["said"])
        except (KeyError, TypeError, AttributeError) as error:
            raise StateError(f"{self._file}: is not a state of the factory") from error

    def _locked(self) -> IO[str]:
        try:
            lock = (self._folder / "lock").open("w")
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise StateError(f"{self._folder}: another controller works with it") from error
        except OSError as error:
            raise StateError(f"{self._folder}: cannot be written: {error.strerror}") from error
        return lock

    def save(self) -> None:
        document = {
            "schemaVersion": _VERSION,
            "items": [asdict(item) for item in self.items.values()],
            "releasedCommits": self.released_commits,
            "baselines": {key: asdict(kept) for key, kept in self.baselines.items()},
            "said": self.said,
        }
        write_json(self._file, document)

    def with_runs(self) -> Iterator[WorkItem]:
        return (item for item in self.items.values() if item.has_run)

    def baseline(self, item: WorkItem) -> Baseline | None:
        """The one on the commit of this work item."""
        return self.baselines.get(f"{item.repository}@{item.commit}")

    def keep_baseline(self, item: WorkItem, baseline: Baseline) -> None:
        self.baselines[f"{item.repository}@{item.commit}"] = baseline

    def busy(self, factory: str) -> int:
        """A result that GitHub does not take keeps no other work from starting."""
        return sum(item.factory == factory and item.is_busy for item in self.items.values())

    def baseline_goes_on(self, repository: str, commit: str) -> bool:
        return any(
            (item.repository, item.commit) == (repository, commit)
            and item.last is not None
            and item.last.stage == BASELINE
            for item in self.with_runs()
        )

    def started_today(self, factory: str) -> int:
        day = today()
        return sum(item.factory == factory and item.day == day for item in self.items.values())


def is_there(file: Path) -> bool:
    """`Path.exists` says no, too, when it could not look (since Python 3.14). Then work would start
    after a stop, and a record would begin again."""
    try:
        file.stat()
    except FileNotFoundError:
        return False
    except OSError as error:
        raise StateError(f"{file}: cannot be looked up: {error.strerror}") from error
    return True


def write_json(file: Path, document: Any) -> None:
    """Writes the whole file or, whatever happens meanwhile, leaves the old one."""
    new = file.with_name(f"{file.name}.new")
    try:
        with new.open("w") as content:
            json.dump(document, content, indent=1)
            content.flush()
            os.fsync(content.fileno())
        new.replace(file)
    except OSError as error:
        raise StateError(f"{file}: cannot be written: {error.strerror}") from error


def now() -> str:
    return as_time(datetime.now(UTC))


def as_time(moment: datetime) -> str:
    """As GitHub writes a time."""
    return f"{moment.astimezone(UTC):%Y-%m-%dT%H:%M:%SZ}"


def today() -> str:
    return f"{datetime.now(UTC):%Y-%m-%d}"
