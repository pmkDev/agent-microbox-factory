"""Has a bugfix factory reproduce and fix planted bugs, and says whether each is really gone.

A case (trials/bugfix/README.md) is a repository with one bug, the issue that reports it, and a
held-out test. The worker gets the tasks and files that the controller would hand over, and the
controller's own proof decides. The foreman and the review of the draft are not part of it. No
worker gets the held-out test: a run without a model tries it on the fix at the end.
"""

import tempfile
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

from factory.amp import Amp, Run
from factory.documents import DocumentError, read_yaml
from factory.handover import Bundle, UnusablePatchError, bundle_commit, git, rewritten
from factory.plan import CHECKS, Plan, next_run
from factory.proof import (
    FIX,
    Outcome,
    broken_baseline,
    has_ended,
    judge_reproduction,
    judge_solution,
)
from factory.state import Assignment, ProvenPatch
from factory.trial import (
    CASE_FILE,
    Case,
    NoResultError,
    Trial,
    TrialError,
    Verdict,
    check_case,
    committed,
    subject,
)

_SCHEMA = "trial-bug.schema.json"
_REPOSITORY = "repository"
_HELD_OUT = "held-out"


@dataclass(frozen=True)
class BugCase(Case):
    # The title and the text of the issue.
    issue: tuple[str, str]


def _read_case(folder: Path) -> BugCase:
    document = read_yaml(folder / CASE_FILE)
    for part in (_REPOSITORY, _HELD_OUT):
        if not (folder / part).is_dir():
            raise DocumentError(f"the folder {part}/ is missing next to it")
    check_case(document, _SCHEMA)
    held_out = [p.relative_to(folder / _HELD_OUT) for p in (folder / _HELD_OUT).rglob("*")]
    files = [path for path in held_out if (folder / _HELD_OUT / path).is_file()]
    if not files:
        raise DocumentError(f"the folder {_HELD_OUT}/ is empty")
    # Python writes one next to a test that it runs. Git would hide it, and a worker would see it.
    if left := next((folder / _REPOSITORY).rglob("__pycache__"), None):
        raise DocumentError(f"{left.relative_to(folder)} is there: it may hold the held-out test")
    for file in files:
        if (folder / _REPOSITORY / file).exists():
            raise DocumentError(f"{_HELD_OUT}/{file} is in {_REPOSITORY}/ too")
    return BugCase(folder, (document["issue"]["title"], document["issue"]["text"]))


@dataclass(frozen=True, kw_only=True)
class BugVerdict(Verdict):
    case: BugCase
    # The name of the test that fails because of the bug, once that is proven.
    test: str = ""
    # Whether the fix is proven by that test and the repository's checks.
    is_fixed: bool = False
    # Whether the held-out test passes too.
    is_gone: bool = False
    # Why it went no further.
    reason: str = ""

    @property
    def _holds(self) -> bool:
        return self.is_gone

    def _details(self) -> Iterator[str]:
        if self.test:
            yield f"reproduced  {' '.join(self.test.split())}"
        if self.is_fixed:
            yield "fixed       every check passes, also with that test"
        if self.is_gone:
            yield "held out    the test that no worker saw passes too"
        if self.reason:
            what = "NOT GONE" if self.is_fixed else "NOT FIXED" if self.test else "NOT SHOWN"
            yield f"{what:<10}  {self.reason}"

    @staticmethod
    def count(verdicts: Sequence[Verdict]) -> list[str]:
        bugs = [verdict for verdict in verdicts if isinstance(verdict, BugVerdict)]
        return [
            f"bugs reproduced: {sum(bool(bug.test) for bug in bugs)} of {len(bugs)}",
            f"bugs gone: {sum(bug.is_gone for bug in bugs)} of {len(bugs)}",
        ]


class BugTrial(Trial[BugCase]):
    def __init__(self, plan: Plan, amp: Amp, *, mock_model: bool, poll_seconds: float) -> None:
        super().__init__(plan, amp, mock_model=mock_model, poll_seconds=poll_seconds)
        fixes = {stage.name for stage in plan.stages if stage.proof == "fixed"}
        next_stages = [way.stage for way in plan.first.ways if way.stage in fixes]
        if plan.first.proof != "reproduced" or not next_stages:
            raise TrialError(f"{plan.name}: does not reproduce a bug and then fix it")
        self._fix = next_stages[0]
        self._prompt = next(trigger.prompt for trigger in plan.triggers if trigger.kind == "issue")

    @staticmethod
    def read_case(folder: Path) -> BugCase:
        return _read_case(folder)

    def _without_result(self, case: BugCase, reason: str) -> Verdict:
        return BugVerdict(case=case, failure=reason)

    def _attempt(self, case: BugCase, scratch: Path, say: Callable[[str], None]) -> Verdict:
        start = _Start.of(case, scratch)
        issue = subject("issue", 1, *case.issue, start.commit)
        assignment = self._plan.assignment(issue, start.commit, self._prompt, [])
        if assignment is None:
            raise NoResultError("it is too large for one task")
        run_id, run = self._check(case, start.bundle(), say)
        if broken := broken_baseline(run.checks, self._printed(run_id, run)):
            raise NoResultError(broken.partition("\n\n")[0])

        test = self._stage(case, assignment, start, say)
        if not test.is_proven:
            return BugVerdict(case=case, reason=test.aborted)
        assignment.go_to(self._fix)
        fix = self._stage(case, assignment, start, say)
        if not fix.is_proven:
            return BugVerdict(case=case, test=test.test_name, reason=fix.aborted)

        everything = [*(proven.patch for proven in assignment.proven_patches), start.held_out]
        try:
            bundle = start.bundle(everything)
        except UnusablePatchError as error:
            raise NoResultError(f"the held-out test cannot be added: {error}") from error
        _, run = self._check(case, bundle, say)
        if not run.checks or not all(map(has_ended, run.checks)):
            raise NoResultError("with the held-out test, the checks did not come to an end")
        failed = [check.name for check in run.checks if check.result == "failed"]
        reason = f"the held-out test fails: {', '.join(failed)}" if failed else ""
        return BugVerdict(
            case=case, test=test.test_name, is_fixed=True, is_gone=not failed, reason=reason
        )

    def _check(self, case: BugCase, bundle: Bundle, say: Callable[[str], None]) -> tuple[str, Run]:
        """A run of the repository's checks, without a model."""
        run_id, run = self._run(case, CHECKS, bundle, say)
        if not run.has_patch:
            # AMP runs them on a patch only, and .gitignore can hide the file that makes one.
            raise NoResultError("the repository's checks did not run: does it ignore .factory/?")
        return run_id, run

    def _stage(
        self, case: BugCase, assignment: Assignment, start: "_Start", say: Callable[[str], None]
    ) -> Outcome:
        """The run at the stage in work, judged as the controller does. What it proves is kept."""
        work = next_run(assignment)
        if work is None:
            raise NoResultError("the next task is too large")
        before = assignment.patches_before(work.stage)
        run_id, run = self._run(case, work, start.bundle(before), say)
        try:
            patch = start.rewritten(self._patch(run_id), before) if run.has_patch else b""
        except UnusablePatchError as error:
            return Outcome("", aborted=f"The patch of the run cannot be used: {error}")
        ran = patch, run.checks, self._printed(run_id, run)
        paths = assignment.test_paths, assignment.protected_paths
        if assignment.stages[work.stage].is_solution:
            outcome = judge_solution(FIX, *ran, *paths)
        else:
            outcome = judge_reproduction(*ran, *paths)
        if outcome.is_proven:
            assignment.prove(ProvenPatch(run_id, outcome.patch, outcome.test_name))
        return outcome

    def _printed(self, run_id: str, run: Run) -> dict[str, str]:
        return self._patiently(lambda: self._amp.check_outputs(run_id)) if run.checks else {}


@dataclass(frozen=True)
class _Start:
    """The repository of a case, as the runs find it."""

    url: str
    commit: str
    # What adds the held-out test to it.
    held_out: str
    scratch: Path

    @classmethod
    def of(cls, case: BugCase, scratch: Path) -> "_Start":
        repository = scratch / "case"
        commit = committed(repository, case.folder / _REPOSITORY, "Start")
        with_test = committed(repository, case.folder / _HELD_OUT, "The held-out test")
        held_out = git(repository, "diff", "--binary", commit, with_test)
        return cls(repository.as_uri(), commit, held_out.decode(errors="surrogateescape"), scratch)

    def bundle(self, patches: Sequence[str] = ()) -> Bundle:
        """Its commit alone, so that nothing in it leads to the held-out test."""
        folder = self._folder()
        return bundle_commit(self.url, None, self.commit, folder, configs=True, patches=patches)

    def rewritten(self, patch: bytes, before: Sequence[str]) -> bytes:
        return rewritten(self.url, None, self.commit, self._folder(), patch, before=before)

    def _folder(self) -> Path:
        return Path(tempfile.mkdtemp(dir=self.scratch))
