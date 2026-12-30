"""What the trials of all factories have in common: a trial set, a verdict for each case, and the
runs in AMP with what they cost. `factory/trial_review.py` and `factory/trial_bug.py` have the two
kinds of cases, `factory/trial_result.py` keeps what came of a trial.

GitHub is not involved. A case is a folder, and no run gets more of it than the controller would
hand over in real work.
"""

import shutil
import tempfile
import time
from abc import ABC, abstractmethod
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Literal

from factory.amp import Amp, Run, UnansweredStartError
from factory.cost import NOT_STARTED, Cost, cost_of
from factory.digest import digest_of_files
from factory.documents import DocumentError
from factory.github import Subject
from factory.handover import Bundle, git
from factory.interrupt import stop_raising_again
from factory.judge import wrong_model
from factory.plan import Plan, Work
from factory.problem import Problem, RefusedError
from factory.record import Outputs
from factory.schema import violations
from factory.service import AnswerTooLargeError, RefusedRequestError, ServiceError
from factory.state import now

CASE_FILE = "case.yaml"
# What the workers are told. The repository does not exist.
_REPOSITORY = "example/trial"
# How many looks in a row AMP may leave without an answer.
_PATIENCE = 12


class TrialError(Exception):
    """The trial cannot be made at all."""


class NoResultError(Exception):
    """Nothing came of a run that could be judged. Says why."""


@dataclass(frozen=True)
class Case:
    folder: Path

    @property
    def name(self) -> str:
        return self.folder.name


@dataclass(frozen=True, kw_only=True)
class Verdict(ABC):
    """What came of one case."""

    case: Case
    # Why there is nothing that could be judged.
    failure: str = ""
    # Whether the case failed before, and this is its second and last try.
    is_repeated: bool = False

    @property
    def has_passed(self) -> bool:
        return not self.failure and self._holds

    @property
    @abstractmethod
    def _holds(self) -> bool:
        """Whether what was judged is as it has to be."""

    @abstractmethod
    def _details(self) -> Iterator[str]: ...

    def lines(self) -> Iterator[str]:
        again = ", repeated" if self.is_repeated else ""
        yield f"{self.case.name}{again}: {'passed' if self.has_passed else 'FAILED'}"
        yield from (f"  {line}" for line in self._details())
        if self.failure:
            yield f"  NO RESULT  {self.failure}"

    @staticmethod
    @abstractmethod
    def count(verdicts: Sequence["Verdict"]) -> list[str]:
        """What verdicts of this kind come to together."""


def summary(verdicts: Sequence[Verdict]) -> list[str]:
    lines = verdicts[0].count(verdicts) if verdicts else []
    if missing := sum(bool(verdict.failure) for verdict in verdicts):
        lines.append(f"cases without a result: {missing} of {len(verdicts)}")
    return lines


@dataclass(frozen=True)
class TrialSet[C: Case]:
    name: str
    # Over the files of all its cases, also of those that are left out here.
    digest: str
    cases: tuple[C, ...]
    # The names of those that are not to be tried.
    left_out: tuple[str, ...]


def read_set[C: Case](
    folder: Path, read: Callable[[Path], C], names: Sequence[str] = ()
) -> TrialSet[C]:
    """A trial set, of which only the cases with these names are to be tried, or all without any.
    `read` makes a case of its folder. Raises `RefusedError`."""
    cases = read_cases(folder, read, names)
    everything = _case_folders(folder)
    problems: list[Problem] = []
    files: list[str] = []
    for path in sorted(path for case in everything for path in (case, *case.rglob("*"))):
        name = path.relative_to(folder).as_posix()
        if path.is_symlink():
            problems.append(Problem(name, "", "symbolic links are not followed"))
        elif path.is_file():
            files.append(name)
    digest = digest_of_files(folder, files, problems)
    if problems:
        raise RefusedError(problems)
    tried = {case.name for case in cases}
    return TrialSet(
        name=folder.resolve().name,
        digest=digest,
        cases=tuple(cases),
        left_out=tuple(case.name for case in everything if case.name not in tried),
    )


def _case_folders(folder: Path) -> list[Path]:
    return sorted(file.parent for file in folder.glob(f"*/{CASE_FILE}"))


def read_cases[C: Case](
    folder: Path, read: Callable[[Path], C], names: Sequence[str] = ()
) -> list[C]:
    """The cases of this trial set, or those with these names. Raises `RefusedError`."""
    found = _case_folders(folder)
    chosen = [case for case in found if not names or case.name in names]
    problems = [Problem(name, "", "is no case") for name in names if (folder / name) not in chosen]
    if not found:
        problems.append(Problem(str(folder), "", f"no folder in it has a {CASE_FILE}"))
    cases: list[C] = []
    for case in chosen:
        try:
            cases.append(read(case))
        except DocumentError as error:
            problems.append(Problem(f"{case.name}/{CASE_FILE}", "", str(error)))
    if problems:
        raise RefusedError(problems)
    return cases


def stages_with_a_trial(plan: Plan) -> tuple[str, ...]:
    """The stages of this factory that its kind of case goes through, or none when there is no kind
    of case for it."""
    if plan.first.proof == "none":
        return (plan.first.name,)
    if plan.first.proof == "reproduced":
        fixes = {stage.name for stage in plan.stages if stage.proof == "fixed"}
        ways = [way.stage for way in plan.first.ways if way.stage in fixes]
        return (plan.first.name, ways[0]) if ways else ()
    return ()


# What answered. `unknown` when AMP cannot say it of every run.
type Model = Literal["real", "mock", "unknown"]


class Trial[C: Case](ABC):
    """Takes one case after the other through AMP."""

    def __init__(self, plan: Plan, amp: Amp, *, mock_model: bool, poll_seconds: float) -> None:
        self._plan = plan
        self._amp = amp
        self._mock_model = mock_model
        self._poll_seconds = poll_seconds
        # Every start, as `cost_of` wants it.
        self._runs: list[dict[str, Any]] = []
        # What answered in each run that could be judged, as `GET /v1/upstream` names it.
        self._upstreams: set[str | None] = set()

    @staticmethod
    @abstractmethod
    def read_case(folder: Path) -> C:
        """Raises `DocumentError`."""

    @property
    def cost(self) -> Cost | None:
        """What all runs cost so far, or None when AMP was asked for none or refused them."""
        if not self._runs:
            return None
        return cost_of(self._runs) or Cost(None, incomplete=True)

    @property
    def model(self) -> Model:
        if "mock" in self._upstreams:
            return "mock"
        return "real" if self._upstreams and None not in self._upstreams else "unknown"

    def check_model(self) -> None:
        """Raises `TrialError` when AMP would not answer with the real model."""
        upstream = self._amp.upstream()
        if upstream.is_switching or upstream.name is None:
            raise TrialError("AMP does not know for certain which model answers")
        if upstream.name == "mock" and not self._mock_model:
            raise TrialError("AMP answers with the mock model (--allow-mock-model)")

    def tries(self, case: C, say: Callable[[str], None], *, repeat: bool) -> Iterator[Verdict]:
        """What came of the case, and once more when it failed and may be repeated."""
        verdict = self.attempt(case, say)
        yield verdict
        if repeat and not verdict.has_passed:
            yield replace(self.attempt(case, say), is_repeated=True)

    def attempt(self, case: C, say: Callable[[str], None]) -> Verdict:
        """The runs in AMP for this case, awaited. The one that is going on is stopped when this is
        interrupted."""
        try:
            with tempfile.TemporaryDirectory(prefix="factory-") as scratch:
                return self._attempt(case, Path(scratch), say)
        except (ServiceError, NoResultError) as error:
            return self._without_result(case, str(error))

    @abstractmethod
    def _attempt(self, case: C, scratch: Path, say: Callable[[str], None]) -> Verdict:
        """Raises `NoResultError` or `ServiceError` when nothing can be judged."""

    @abstractmethod
    def _without_result(self, case: C, reason: str) -> Verdict: ...

    def _run(
        self, case: C, work: Work, bundle: Bundle, say: Callable[[str], None]
    ) -> tuple[str, Run]:
        """A run that ended well and that the right model answered, with its id."""
        repository_id = self._amp.hand_over(bundle.file)
        run_id, run = self._carry_out(case, bundle.commit, repository_id, work, say)
        if run.status != "succeeded":
            raise NoResultError(f"the run ended as {run.status}: {run.error}")
        if work.model is not None:
            ran = Outputs(factory_state=self._patiently(lambda: self._amp.factory_state(run_id)))
            self._upstreams.add(ran.model_upstream)
            if wrong := wrong_model(
                ran.models, ran.model_upstream, work.model, mock_model=self._mock_model
            ):
                raise NoResultError(" ".join(wrong))
        return run_id, run

    def _patch(self, run_id: str) -> bytes:
        return self._patiently(lambda: self._amp.patch(run_id))

    def _carry_out(
        self,
        case: C,
        commit: str,
        repository_id: str,
        work: Work,
        say: Callable[[str], None],
    ) -> tuple[str, Run]:
        """The run on this work and its id, once it is over. When this ends before, so does the
        run, or `say` is told that it may go on."""
        run_id = None
        # Until its end is seen, nobody knows what it cost.
        entry: dict[str, Any] = {"endedAt": now(), "status": NOT_STARTED, "usage": None}
        self._runs.append(entry)
        try:
            run_id = self._start(case, commit, repository_id, work, say)
            entry["status"] = "running"
            say(f"{case.name}: started run {run_id}")
            run = self._await(run_id)
            entry.update(endedAt=now(), status=run.status, usage=run.usage)
            return run_id, run
        except KeyboardInterrupt:
            stop_raising_again()  # or it would cut off the stop
            self._stop(case, run_id, repository_id, say)
            raise
        except Exception:
            if run_id is not None:  # else AMP started none, or `_start` has said that it may have
                self._stop(case, run_id, repository_id, say)
            raise

    def _start(
        self,
        case: C,
        commit: str,
        repository_id: str,
        work: Work,
        say: Callable[[str], None],
    ) -> str:
        try:
            return self._amp.start(work.agent, commit, repository_id, work.task)
        except RefusedRequestError:
            self._runs.pop()  # there is none, so it costs nothing
            raise
        except UnansweredStartError:
            try:
                run_id = self._patiently(lambda: self._amp.run_on(repository_id))
            except Exception:
                say(f"{case.name}: AMP did not answer the start: a run may go on")
                raise
            if run_id is None:
                raise
            return run_id

    def _stop(
        self, case: Case, run_id: str | None, repository_id: str, say: Callable[[str], None]
    ) -> None:
        """Without its id, AMP is asked for the run that got the repository."""
        try:
            run_id = run_id or self._amp.run_on(repository_id)
            if run_id is not None:
                self._amp.stop(run_id)
                return
            reason = "AMP was asked to start one and lists none yet"
        except KeyboardInterrupt:
            say(f"{_named(case, run_id)} may go on: this was interrupted again")
            raise
        except ServiceError as error:
            reason = str(error)
        say(f"{_named(case, run_id)} may go on: {reason}")

    def _await(self, run_id: str) -> Run:
        while (run := self._patiently(lambda: self._amp.run(run_id))).status == "running":
            time.sleep(self._poll_seconds)
        return run

    def _patiently[T](self, ask: Callable[[], T]) -> T:
        """The answer, also when AMP is silent for a moment: the run is paid for."""
        for _ in range(_PATIENCE - 1):
            try:
                return ask()
            except RefusedRequestError as error:
                if error.status < 500:
                    raise
            except AnswerTooLargeError:
                raise
            except ServiceError:
                pass
            time.sleep(self._poll_seconds)
        return ask()


def _named(case: Case, run_id: str | None) -> str:
    return f"{case.name}: {f'run {run_id}' if run_id else 'a run'}"


def check_case(document: dict[str, Any], schema: str) -> None:
    """Raises `DocumentError` for a case.yaml that does not follow the schema."""
    for place, reason in violations(document, schema):
        raise DocumentError(f"{'.'.join(map(str, place))}: {reason}")


def subject(kind: str, number: int, title: str, text: str, commit: str) -> Subject:
    """An issue or a pull request that is not on GitHub."""
    return Subject(
        kind=kind,
        repository=_REPOSITORY,
        number=number,
        title=title,
        text=text,
        labels=frozenset(),
        labelled=(),
        updated_at="",
        commit=commit,
    )


def committed(repository: Path, folder: Path, message: str) -> str:
    """The commit in `repository`, which is made when it is not there, with the files of `folder`
    on top of those of the commit before."""
    # `shutil.copy` gives each file a new time. With its old one, git could take a file for the one
    # of the same size that it replaces.
    shutil.copytree(folder, repository, copy_function=shutil.copy, dirs_exist_ok=True)
    git(repository, "init", "--quiet")
    git(repository, "add", "--all", "--force")
    git(repository, "commit", "--quiet", "--message", message)
    return git(repository, "rev-parse", "HEAD").decode().strip()
