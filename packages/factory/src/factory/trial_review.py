"""Has a review factory review pull requests with planted bugs, and says which it found.

A case (trials/review/README.md) is the files of a repository, those that the pull request changes,
and a `case.yaml` that says what is wrong with them. The reviewer gets the task and the files that
the controller would hand over, and nothing of `case.yaml` but the titles and the issue.
"""

from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

from factory.amp import Amp
from factory.answer import NoAnswerError
from factory.documents import DocumentError, read_text, read_yaml
from factory.findings import Finding, read_findings
from factory.github import LinkedIssue
from factory.handover import bundle_commit, git
from factory.plan import RULES_FILES, Plan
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

_SCHEMA = "trial.schema.json"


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
class ReviewCase(Case):
    title: str
    issue: tuple[str, str] | None
    planted: tuple[Planted, ...]


def _read_case(folder: Path) -> ReviewCase:
    document = read_yaml(folder / CASE_FILE)
    for part in ("base", "pull"):
        if not (folder / part).is_dir():
            raise DocumentError(f"the folder {part}/ is missing next to it")
    check_case(document, _SCHEMA)
    issue = document.get("issue")
    return ReviewCase(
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


@dataclass(frozen=True, kw_only=True)
class ReviewVerdict(Verdict):
    case: ReviewCase
    # Each planted bug with the findings that mean it.
    found: tuple[tuple[Planted, tuple[Finding, ...]], ...] = ()
    others: tuple[Finding, ...] = ()

    @property
    def _holds(self) -> bool:
        """Each planted bug is found. Where none is, nothing must be fixed."""
        if not self.case.planted:
            return not any(finding.must_fix for finding in self.others)
        return all(findings for _, findings in self.found)

    def _details(self) -> Iterator[str]:
        for planted, findings in self.found:
            yield f"{'found ' if findings else 'MISSED'}     {planted.bug}"
            yield from (f"           {_shown(finding)}" for finding in findings)
        yield from (f"other      {_shown(finding)}" for finding in self.others)

    @staticmethod
    def count(verdicts: Sequence[Verdict]) -> list[str]:
        judged = [v for v in verdicts if isinstance(v, ReviewVerdict) and not v.failure]
        planted = [findings for verdict in judged for _, findings in verdict.found]
        others = [finding for verdict in judged for finding in verdict.others]
        urgent = sum(finding.must_fix for finding in others)
        return [
            f"planted bugs found: {sum(map(bool, planted))} of {len(planted)}",
            f"other findings: {len(others)}, of which must fix: {urgent}",
        ]


def compare(case: ReviewCase, findings: Sequence[Finding]) -> ReviewVerdict:
    def mean(planted: Planted) -> tuple[Finding, ...]:
        return tuple(f for f in findings if any(place.holds(f) for place in planted.places))

    found = tuple((planted, mean(planted)) for planted in case.planted)
    meant = [finding for _, some in found for finding in some]
    others = tuple(finding for finding in findings if finding not in meant)
    return ReviewVerdict(case=case, found=found, others=others)


def _shown(finding: Finding) -> str:
    weight = "must fix" if finding.must_fix else "optional"
    problem = " ".join(finding.problem.split())
    return f"{finding.file}:{finding.line} ({weight}) {problem}"


class ReviewTrial(Trial[ReviewCase]):
    def __init__(self, plan: Plan, amp: Amp, *, mock_model: bool, poll_seconds: float) -> None:
        super().__init__(plan, amp, mock_model=mock_model, poll_seconds=poll_seconds)
        triggers = [trigger for trigger in plan.triggers if trigger.kind == "pull"]
        if not triggers:
            raise TrialError(f"{plan.name}: there is no kind of case for a factory like this")
        # That of a label before that for the factory's own drafts, which are all bug fixes.
        self._prompt = min(triggers, key=lambda trigger: not trigger.labels).prompt

    @staticmethod
    def read_case(folder: Path) -> ReviewCase:
        return _read_case(folder)

    def _without_result(self, case: ReviewCase, reason: str) -> Verdict:
        return ReviewVerdict(case=case, failure=reason)

    def _attempt(self, case: ReviewCase, scratch: Path, say: Callable[[str], None]) -> Verdict:
        repository = scratch / "case"
        committed(repository, case.folder / "base", "Start")
        commit = committed(repository, case.folder / "pull", case.title)
        patch = git(repository, "diff", "HEAD~1", "HEAD").decode(errors="replace")
        work = self._plan.review(
            subject("pull", 2, case.title, "", commit),
            self._prompt,
            patch,
            [LinkedIssue(1, *case.issue)] if case.issue else [],
            _rules(case),
        )
        if work is None:
            raise NoResultError("it is too large for one task")
        bundle = bundle_commit(repository.as_uri(), None, commit, scratch, configs=False)
        run_id, run = self._run(case, work, bundle, say)
        if not run.has_patch:
            raise NoResultError("the run changed no file")
        try:
            return compare(case, read_findings(self._patch(run_id).decode(errors="replace")))
        except NoAnswerError as error:
            raise NoResultError(str(error)) from error


def _rules(case: ReviewCase) -> str:
    for name in RULES_FILES:
        file = case.folder / "base" / name
        if file.is_file():
            return read_text(file)
    return ""
