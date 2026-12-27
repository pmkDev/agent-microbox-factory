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

_VERSION = 1


class StateError(Exception):
    """The state cannot be read, written or used. Without it, no limit would hold."""


# The stage before the blueprint's: the target repository's own checks, before anything is changed.
BASELINE = "baseline"


@dataclass
class Attempt:
    """One run, or a start of which nobody knows yet whether it became one."""

    # The handed-over repository. AMP gives it to one run only, so it finds that run again.
    repository_id: str
    run_id: str | None = None
    over: bool = False
    # Its name in the blueprint, or `BASELINE`.
    stage: str = ""
    # For the evidence record: who works on it, on the commit that AMP got, since when.
    worker: str | None = None
    agent: str | None = None
    start_commit: str | None = None
    started_at: str | None = None


@dataclass
class Assignment:
    """What is to be done about an issue, as it was when it was released and its work began.

    It is kept because the work takes several runs: a later edit of the issue or of the factory's
    files changes nothing of it.
    """

    stage: str
    agent: str
    task: str
    test_paths: list[str]
    protected_paths: list[str]
    # For the evidence record.
    worker: str | None = None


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
    # The one that has to answer.
    model: str
    attempts: list[Attempt] = field(default_factory=list[Attempt])
    # The UTC day of its first run.
    day: str | None = None
    # What is to be said on GitHub. It is kept until GitHub has it: a second run costs money.
    result: str | None = None
    done: bool = False
    # Of an issue, from the moment when work on it begins.
    assignment: Assignment | None = None
    # The label that says how it stands with an issue, and the last one that GitHub got.
    label: str | None = None
    labelled: str | None = None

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
        return self._file.exists()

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
                    assignment=Assignment(**assignment) if assignment else None,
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
