"""Has a review factory review pull requests with planted bugs, and says which it found and whether
it passed. `factory/trial_result.py` keeps that.

GitHub is not involved. A case of a trial set is a folder (trials/review/README.md): the files of a
repository, those that the pull request changes, and a `case.yaml` that says what is wrong with
them. The reviewer gets the task and the files that the controller would hand over, and nothing of
`case.yaml` but the titles and the issue.
"""

import shutil
import tempfile
import time
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Literal

from factory.amp import Amp, Run, UnansweredStartError
from factory.answer import NoAnswerError
from factory.cost import NOT_STARTED, Cost, cost_of
from factory.digest import digest_of_files
from factory.documents import DocumentError, read_text, read_yaml
from factory.findings import Finding, read_findings
from factory.github import LinkedIssue, Subject
from factory.handover import bundle_commit, git
from factory.interrupt import stop_raising_again
from factory.judge import wrong_model
from factory.plan import RULES_FILES, Plan, Work
from factory.problem import Problem, RefusedError
from factory.record import Outputs
from factory.schema import violations
from factory.service import AnswerTooLargeError, RefusedRequestError, ServiceError
from factory.state import now

CASE_FILE = "case.yaml"
_SCHEMA = "trial.schema.json"
# What the reviewer is told. The repository does not exist.
_REPOSITORY = "example/trial"
# How many looks in a row AMP may leave without an answer.
_PATIENCE = 12


class TrialError(Exception):
    """The trial cannot be made at all."""


@dataclass(frozen=True)
class Place:
    file: str
    first: int
    last: int

    def holds(self, finding: Finding) -> bool:
        return finding.file.removeprefix("./") == self.file and (
            self.first <= finding.line <= self.last
        )


@dataclass(frozen=True)
class Planted:
    bug: str
    places: tuple[Place, ...]


@dataclass(frozen=True)
class Case:
    folder: Path
    title: str
    issue: tuple[str, str] | None
    planted: tuple[Planted, ...]

    @property
    def name(self) -> str:
        return self.folder.name


@dataclass(frozen=True)
class TrialSet:
    name: str
    # Over the files of all its cases, also of those that are left out here.
    digest: str
    cases: tuple[Case, ...]
    # The names of those that are not to be tried.
    left_out: tuple[str, ...]


def read_set(folder: Path, names: Sequence[str] = ()) -> TrialSet:
    """A trial set, of which only the cases with these names are to be tried, or all without any.
    Raises `RefusedError`."""
    cases = read_cases(folder, names)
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


def read_cases(folder: Path, names: Sequence[str] = ()) -> list[Case]:
    """The cases of this trial set, or those with these names. Raises `RefusedError`."""
    found = _case_folders(folder)
    chosen = [case for case in found if not names or case.name in names]
    problems = [Problem(name, "", "is no case") for name in names if (folder / name) not in chosen]
    if not found:
        problems.append(Problem(str(folder), "", f"no folder in it has a {CASE_FILE}"))
    cases: list[Case] = []
    for case in chosen:
        try:
            cases.append(_read_case(case))
        except DocumentError as error:
            problems.append(Problem(f"{case.name}/{CASE_FILE}", "", str(error)))
    if problems:
        raise RefusedError(problems)
    return cases


def _read_case(folder: Path) -> Case:
    document = read_yaml(folder / CASE_FILE)
    for part in ("base", "pull"):
        if not (folder / part).is_dir():
            raise DocumentError(f"the folder {part}/ is missing next to it")
    for place, reason in violations(document, _SCHEMA):
        raise DocumentError(f"{'.'.join(map(str, place))}: {reason}")
    issue = document.get("issue")
    return Case(
        folder=folder,
        title=document["title"],
        issue=(issue["title"], issue["text"]) if issue else None,
        planted=tuple(
            Planted(
                bug=planted["bug"],
                places=tuple(
                    _place(folder, p["file"], p["first"], p["last"]) for p in planted["places"]
                ),
            )
            for planted in document["planted"]
        ),
    )


def _place(folder: Path, name: str, first: str, last: str) -> Place:
    file = folder / "pull" / name
    lines = read_text(file if file.is_file() else folder / "base" / name).split("\n")
    numbers: list[int] = []
    for text in (first, last):
        found = [number for number, line in enumerate(lines, 1) if text in line]
        if len(found) != 1:
            raise DocumentError(f"{name}: {len(found)} lines hold {text!r}, and it must be one")
        numbers += found
    if numbers[0] > numbers[1]:
        raise DocumentError(f"{name}: {last!r} stands before {first!r}")
    return Place(name, *numbers)


@dataclass(frozen=True)
class Verdict:
    """What came of one case."""

    case: Case
    # Each planted bug with the findings that mean it.
    found: tuple[tuple[Planted, tuple[Finding, ...]], ...] = ()
    others: tuple[Finding, ...] = ()
    # Why there are no findings that could be compared.
    failure: str = ""
    # Whether the case failed before, and this is its second and last try.
    is_repeated: bool = False

    @property
    def has_passed(self) -> bool:
        """Each planted bug is found. Where none is, nothing must be fixed."""
        if self.failure:
            return False
        if not self.case.planted:
            return not any(finding.must_fix for finding in self.others)
        return all(findings for _, findings in self.found)

    def lines(self) -> Iterator[str]:
        again = ", repeated" if self.is_repeated else ""
        yield f"{self.case.name}{again}: {'passed' if self.has_passed else 'FAILED'}"
        if self.failure:
            yield f"  NO RESULT  {self.failure}"
        for planted, findings in self.found:
            yield f"  {'found ' if findings else 'MISSED'}     {planted.bug}"
            yield from (f"             {_shown(finding)}" for finding in findings)
        yield from (f"  other      {_shown(finding)}" for finding in self.others)


def compare(case: Case, findings: Sequence[Finding]) -> Verdict:
    def mean(planted: Planted) -> tuple[Finding, ...]:
        return tuple(f for f in findings if any(place.holds(f) for place in planted.places))

    found = tuple((planted, mean(planted)) for planted in case.planted)
    meant = [finding for _, some in found for finding in some]
    return Verdict(case, found, tuple(f for f in findings if f not in meant))


def _shown(finding: Finding) -> str:
    weight = "must fix" if finding.must_fix else "optional"
    problem = " ".join(finding.problem.split())
    return f"{finding.file}:{finding.line} ({weight}) {problem}"


def summary(verdicts: Sequence[Verdict]) -> list[str]:
    judged = [verdict for verdict in verdicts if not verdict.failure]
    planted = [findings for verdict in judged for _, findings in verdict.found]
    others = [finding for verdict in judged for finding in verdict.others]
    urgent = sum(finding.must_fix for finding in others)
    lines = [
        f"planted bugs found: {sum(map(bool, planted))} of {len(planted)}",
        f"other findings: {len(others)}, of which must fix: {urgent}",
    ]
    if missing := len(verdicts) - len(judged):
        lines.append(f"cases without a result: {missing} of {len(verdicts)}")
    return lines


# What answered. `unknown` when AMP cannot say it of every run.
type Model = Literal["real", "mock", "unknown"]


class Trial:
    def __init__(self, plan: Plan, amp: Amp, *, mock_model: bool, poll_seconds: float) -> None:
        triggers = [trigger for trigger in plan.triggers if trigger.kind == "pull"]
        if not triggers:
            raise TrialError(f"{plan.name}: reviews no pull requests")
        self._plan = plan
        # That of a label before that for the factory's own drafts, which are all bug fixes.
        self._prompt = min(triggers, key=lambda trigger: not trigger.labels).prompt
        self._amp = amp
        self._mock_model = mock_model
        self._poll_seconds = poll_seconds
        # Every start, as `cost_of` wants it.
        self._runs: list[dict[str, Any]] = []
        # What answered in each run that could be judged, as `GET /v1/upstream` names it.
        self._upstreams: set[str | None] = set()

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

    def tries(self, case: Case, say: Callable[[str], None], *, repeat: bool) -> Iterator[Verdict]:
        """What came of the case, and once more when it failed and may be repeated."""
        verdict = self.review(case, say)
        yield verdict
        if repeat and not verdict.has_passed:
            yield replace(self.review(case, say), is_repeated=True)

    def review(self, case: Case, say: Callable[[str], None]) -> Verdict:
        """One run in AMP, awaited. It is stopped when this is interrupted."""
        try:
            return self._review(case, say)
        except ServiceError as error:
            return Verdict(case, failure=str(error))

    def _review(self, case: Case, say: Callable[[str], None]) -> Verdict:
        with tempfile.TemporaryDirectory(prefix="factory-") as scratch:
            repository = Path(scratch) / "case"
            commit, patch = _commit(case, repository)
            work = self._plan.review(
                Subject(
                    kind="pull",
                    repository=_REPOSITORY,
                    number=2,
                    title=case.title,
                    text="",
                    labels=frozenset(),
                    labelled=(),
                    updated_at="",
                    commit=commit,
                ),
                self._prompt,
                patch,
                [LinkedIssue(1, *case.issue)] if case.issue else [],
                _rules(case),
            )
            if work is None:
                return Verdict(case, failure="it is too large for one task")
            bundle = bundle_commit(repository.as_uri(), None, commit, Path(scratch), configs=False)
            repository_id = self._amp.hand_over(bundle.file)
        run_id, run = self._carry_out(case, bundle.commit, repository_id, work, say)
        if run.status != "succeeded":
            return Verdict(case, failure=f"the run ended as {run.status}: {run.error}")
        ran = Outputs(factory_state=self._patiently(lambda: self._amp.factory_state(run_id)))
        self._upstreams.add(ran.model_upstream)
        if wrong := wrong_model(
            ran.models, ran.model_upstream, self._plan.first.model, mock_model=self._mock_model
        ):
            return Verdict(case, failure=" ".join(wrong))
        if not run.has_patch:
            return Verdict(case, failure="the run changed no file")
        patch = self._patiently(lambda: self._amp.patch(run_id))
        try:
            return compare(case, read_findings(patch.decode(errors="replace")))
        except NoAnswerError as error:
            return Verdict(case, failure=str(error))

    def _carry_out(
        self,
        case: Case,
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
        case: Case,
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


def _commit(case: Case, repository: Path) -> tuple[str, str]:
    """Makes a repository with the pull request in it. Its commit and its patch."""
    # `shutil.copy` gives each file a new time. With its old one, git could take a file of `pull/`
    # for the one of the same size that it replaces.
    shutil.copytree(case.folder / "base", repository, copy_function=shutil.copy)
    git(repository, "init", "--quiet")
    for message in ("Start", case.title):
        if message == case.title:
            shutil.copytree(
                case.folder / "pull", repository, copy_function=shutil.copy, dirs_exist_ok=True
            )
        git(repository, "add", "--all", "--force")
        git(repository, "commit", "--quiet", "--message", message)
    commit = git(repository, "rev-parse", "HEAD").decode().strip()
    return commit, git(repository, "diff", "HEAD~1", "HEAD").decode(errors="replace")


def _rules(case: Case) -> str:
    for name in RULES_FILES:
        file = case.folder / "base" / name
        if file.is_file():
            return read_text(file)
    return ""
