"""The controller: finds work on GitHub, has it done by AMP and says on GitHub what came of it.

GitHub is asked again and again, nothing calls the controller. What it has begun is in its state
(`factory/state.py`), so that it goes on after a restart. What it has said is on GitHub too, with a
mark: also without its state it says nothing twice.
"""

import hashlib
import re
import tempfile
import time
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import NoReturn

from factory.amp import KILLED, Amp, Run, UnansweredStartError
from factory.answer import NoAnswerError
from factory.criteria import before_any_run, criteria_in, with_feature
from factory.draft import commits_of, feature_text, text_of
from factory.findings import (
    as_text,
    holds_credential,
    must_fix_in,
    read_findings,
    shown,
    without_credentials,
)
from factory.foreman import END, RefusedStepError, Step, read_step
from factory.github import (
    OWN_BRANCHES,
    GitHub,
    LinkedIssue,
    Listed,
    OtherFilesError,
    PullState,
    Subject,
    TooLargeError,
)
from factory.handover import UnusablePatchError, bundle_commit, rewritten
from factory.judge import wrong_model
from factory.labels import (
    BUG,
    FEATURE,
    IN_PROGRESS,
    NEEDS_INFO,
    READY_FOR_HUMAN,
    RELEASED,
    STATES,
)
from factory.limits import Allowed, Limits
from factory.plan import CHECKS, RULES_FILES, Plan, Trigger, Work, next_run, stage_task
from factory.proof import (
    BUILD,
    FIX,
    Outcome,
    Proof,
    broken_baseline,
    has_ended,
    judge_reproduction,
    judge_solution,
)
from factory.record import Outputs, Records
from factory.release import NoRelease, release_of, release_of_draft
from factory.service import AnswerTooLargeError, RefusedRequestError, ServiceError
from factory.specification import judge_specification, no_criteria
from factory.state import (
    BASELINE,
    FOREMAN,
    Assignment,
    Attempt,
    Baseline,
    ProvenPatch,
    StageResult,
    State,
    WorkItem,
    now,
    today,
)
from factory.version import controller_version

# GitHub takes 65,536 characters.
_LONGEST_REVIEW = 60_000
_LONGEST_REASON = 1000
# The heading of a review. The bugfix factory finds the findings below it.
_REVIEW = "Review by the factory"
_FREE_MODE = (
    "> [!WARNING]\n"
    "> **Free mode:** nobody checked whether this version of the factory was approved or tried. "
    "Its skills can hold hidden instructions, so read the result with more care."
)
_NO_RUNS_LEFT = "The factory allows no more runs for this issue."
# The foreman's own, and the one that it chooses.
_RUNS_OF_A_CHOICE = 2
# How soon a controller that sleeps sees that it is to stop.
_NAP_SECONDS = 1.0
# An issue that was deleted, or moved to another repository.
_GONE = (301, 307, 308, 404, 410)
# After these GitHub may do later what it refuses now. With any other, for example because the App
# lacks a right (422) or a file is too large (413), it is final.
_LATER = (401, 408, 409, 425, 429)
# How often GitHub is asked whether a closed pull request was opened again and merged.
_ASK_AGAIN_SECONDS = 24 * 60 * 60

_RELEASE_AGAIN = (
    "Nothing was started. To release it, somebody with write access removes the label and sets it "
    "again."
)
_HOW_TO_GO_ON = (
    "\nTo let the factory work on it again, somebody with write access says in a comment or in the "
    f"issue's text what is new, and then sets the label `{RELEASED}` again. Comments of others are "
    "not read.\n"
)


@dataclass(frozen=True)
class _Candidate:
    """Released work that is not begun, or whose last run never came to be."""

    plan: Plan
    trigger: Trigger
    listed: Listed
    subject: Subject
    item: WorkItem


@dataclass(frozen=True)
class _Wait:
    """Why a work item cannot start now, and which limit keeps it, if one does."""

    reason: str
    limit: str = ""
    allowed: int = 0


class _NoDraftError(Exception):
    """What is proven may not go to GitHub as a draft, or not into the one that is open. Says why,
    for people."""


class Controller:
    def __init__(
        self,
        plans: Sequence[Plan],
        allowed: Allowed,
        state: State,
        records: Records,
        github: GitHub,
        github_url: str,
        amp: Amp,
        say: Callable[[str], None],
    ) -> None:
        self._plans = {
            plan.name: replace(plan, limits=plan.limits.within(allowed.limits)) for plan in plans
        }
        self._allowed = allowed
        self._state = state
        self._records = records
        self._github = github
        self._github_url = github_url
        self._amp = amp
        self._say = say
        # What was last logged about something that waits, so that each look does not repeat it.
        self._waiting: dict[str, str] = {}
        # Who may write, by repository and login. Asked again at every look.
        self._writers: dict[tuple[str, str], bool] = {}
        # The open issues or pull requests of a repository, None when GitHub did not say. Asked
        # once at every look.
        self._open: dict[tuple[str, str], list[Listed] | None] = {}
        # When GitHub was last asked what became of a pull request.
        self._asked: dict[tuple[str, int], float] = {}
        # Since when the work on a draft waits, and what for. Not kept over a restart or a stop:
        # while the controller did not work, there may have been nobody to review it.
        self._since: dict[tuple[str, str], float] = {}

    def work(self, poll_seconds: float) -> NoReturn:
        if self._allowed.mode == "free":
            for item in self._state.items.values():
                if item.in_work:
                    item.mode = "free"
            self._state.save()
        if self._allowed.mode == "safe":
            for item in self._state.items.values():
                if item.in_work and item.mode != "safe":
                    self._say(f"{item}: began without safe mode, and ends as it began")
        for item in self._state.items.values():
            if item.in_work and item.last is not None:  # the record may have missed its last step
                self._records.run(item, item.last)
        while True:
            stopped = self._state.stop.is_set
            if stopped:
                self._wait_for("everything", "stopped by the operator, until `factory resume`")
                self._record_stop()
                stop_runs(self._state, self._amp, self._say)
                self._since.clear()
            else:
                self._waiting.pop("everything", None)
                self._look()
            self._sleep(poll_seconds, stopped)

    def _sleep(self, seconds: float, stopped: bool) -> None:
        end = time.monotonic() + seconds
        while (left := end - time.monotonic()) > 0 and self._state.stop.is_set == stopped:
            time.sleep(min(left, _NAP_SECONDS))

    def _look(self) -> None:
        self._writers.clear()
        self._open.clear()
        for item in list(self._state.items.values()):
            if item.in_work:  # also when its factory is no longer carried out
                self._or_later(str(item), lambda i=item: self._advance(i))
        candidates = [candidate for plan in self._plans.values() for candidate in self._find(plan)]
        self._follow_pulls()
        waiting = {candidate.item.key for candidate in candidates}
        waiting |= {item.key for item in self._state.items.values() if item.in_work}
        self._waiting = {key: said for key, said in self._waiting.items() if key in waiting}
        # The oldest release first, so that nothing waits forever.
        for candidate in sorted(candidates, key=lambda c: (c.item.released_at, c.item.number)):
            if self._state.stop.is_set:
                return
            self._or_later(str(candidate.item), lambda c=candidate: self._begin(c))

    def _or_later[T](self, what: str, step: Callable[[], T]) -> T | None:
        """Does this step. When a service does not answer, the next look does it again."""
        try:
            return step()
        except ServiceError as error:
            self._say(f"{what}: {error}; trying again")
            return None

    # --- Finding released work ---------------------------------------------------------------

    def _find(self, plan: Plan) -> Iterator[_Candidate]:
        for repository in plan.repositories:
            for kind in plan.kinds:
                for one in self._open_items(kind, repository) or []:
                    trigger = plan.trigger_for(one)
                    if trigger is None:
                        continue
                    found = self._or_later(
                        str(one), lambda o=one, t=trigger: self._consider(plan, t, o)
                    )
                    if found is not None:
                        yield found

    def _open_items(self, kind: str, repository: str) -> list[Listed] | None:
        key = kind, repository
        if key not in self._open:
            self._open[key] = self._or_later(
                repository, lambda: self._github.open_items(kind, repository)
            )
        return self._open[key]

    def _consider(self, plan: Plan, trigger: Trigger, listed: Listed) -> _Candidate | None:
        subject = self._github.subject(listed)
        if self._is_bug_and_feature(listed, subject):
            return None
        if trigger.labels:
            known = dict(self._state.released_commits)
            release = release_of(
                subject,
                trigger.labels,
                lambda login: self._may_write(listed, login),
                self._state.released_commits,
            )
            if self._state.released_commits != known:
                self._state.save()
        else:
            release = release_of_draft(subject)
            if self._is_reviewed(plan.name, listed, subject.commit):
                return None  # somebody asked for it with a label, which is gone
        if release is None:
            return None
        if isinstance(release, NoRelease):
            draft = plan.draft_trigger_for(listed)
            if draft is not None:  # which needs no label, so a wrong one takes nothing away
                return self._consider(plan, draft, listed)
            if self._is_begun(plan.name, listed, release.id, subject.commit):
                return None
            text = f"{release.reason} {_RELEASE_AGAIN}"
            self._comment_once(listed, f"{plan.name}: no release {release.id}", text)
            return None
        item = WorkItem(
            factory=plan.name,
            kind=listed.kind,
            repository=listed.repository,
            number=listed.number,
            release=release.id,
            released_by=release.by,
            released_at=release.at,
            commit=subject.commit,
            model=plan.first.model,
        )
        item = self._state.items.get(item.key, item)
        if item.done or item.in_work:
            return None
        if self._is_said(item):  # by a controller whose state is lost
            self._records.said(item)
            self._end(item)
            return None
        self._records.released(item, subject, sorted(trigger.labels))
        if self._is_other_release_in_work(item):
            return None
        return _Candidate(plan, trigger, listed, subject, item)

    def _is_bug_and_feature(self, listed: Listed, subject: Subject) -> bool:
        """Whether two factories would work on this issue. Then none does, and it is told so."""
        both = frozenset({BUG, FEATURE, RELEASED})
        if listed.kind != "issue" or not both <= subject.labels:
            return False
        last = [event.id for event in subject.labelled if event.label in both][-1:]
        text = (
            f"This issue has both `{BUG}` and `{FEATURE}`, so nothing was started: a bug and a "
            "feature are proven in different ways. The work can start when one of the two is "
            "removed."
        )
        self._comment_once(listed, f"bug and feature {''.join(last)}", text)
        return True

    def _is_begun(self, factory: str, listed: Listed, release: str, commit: str) -> bool:
        """Whether this very thing was released before it was changed, and is done or in work."""
        return any(
            (item.factory, item.repository, item.number, item.release)
            == (factory, listed.repository, listed.number, release)
            and (item.kind == "issue" or item.commit == commit)
            and (item.done or item.in_work)
            for item in self._state.items.values()
        )

    def _is_reviewed(self, factory: str, listed: Listed, commit: str) -> bool:
        """Whether this commit has a review of this factory, or one in work, by any release."""
        return any(
            (item.factory, item.kind, item.repository, item.number, item.commit)
            == (factory, listed.kind, listed.repository, listed.number, commit)
            and (item.done or item.in_work)
            for item in self._state.items.values()
        )

    def _is_other_release_in_work(self, item: WorkItem) -> bool:
        """An issue is worked on once at a time, by whichever factory. Its new release waits until
        the work has ended."""
        return item.kind == "issue" and any(
            (other.kind, other.repository, other.number)
            == (item.kind, item.repository, item.number)
            and other.in_work
            for other in self._state.items.values()
        )

    def _may_write(self, listed: Listed, login: str) -> bool:
        key = listed.repository, login
        if key not in self._writers:
            self._writers[key] = self._github.may_write(listed, login)
        return self._writers[key]

    # --- Following pull requests to their end, for the evidence records ------------------------

    def _follow_pulls(self) -> None:
        """Of the factories' repositories. One that is in GitHub's list is open."""
        for repository in {name for plan in self._plans.values() for name in plan.repositories}:
            followed = self._records.followed(repository)
            listed = self._open_items("pull", repository) if followed else None
            if listed is None:
                continue
            still_open = {pull.number for pull in listed}
            for number, closed in followed.items():
                if number in still_open:
                    if True in closed:
                        self._records.reopened(repository, number)
                    continue
                # It can have been opened again and merged unseen.
                asked = self._asked.get((repository, number))
                is_due = asked is None or time.monotonic() - asked > _ASK_AGAIN_SECONDS
                if False in closed or is_due:
                    pull = Listed("pull", repository, number, frozenset())
                    self._or_later(str(pull), lambda p=pull: self._record_end(p))

    def _record_end(self, pull: Listed) -> None:
        ended = self._github.ended(pull.repository, pull.number)
        if ended is not None:
            self._records.closed(
                pull.repository, pull.number, ended, lambda login: self._may_write(pull, login)
            )
        self._asked[pull.repository, pull.number] = time.monotonic()

    def _record_stop(self) -> None:
        """For all that have a run now. One that ended before this look is seen when it ends."""
        at = self._state.stop.last_set_at()
        for item in self._state.with_runs():
            if at is not None:
                self._records.stopped(item, at)

    # --- Starting it, within the limits --------------------------------------------------------

    def _begin(self, candidate: _Candidate) -> None:
        plan, item = candidate.plan, candidate.item
        if plan.needs_criteria and self._lacks_criteria(candidate):
            return
        if self._are_runs_used_up(item, plan.first.name) or self._are_dollars_used_up(item):
            return
        wait = self._no_room(plan, item) or self._amp_not_ready()
        if wait is not None:
            self._wait(item, wait)
            return
        self._waiting.pop(item.key, None)
        self._takes_up(item, plan)
        self._records.begins(item, plan.foreign_skills)
        if item.kind == "issue":
            self._assign(candidate)
            return
        try:
            patch = self._github.patch(candidate.subject)
            issues = None if patch is None else self._issues(candidate)
        except TooLargeError:
            self._without_run(item, "GitHub does not give out a patch of this size")
            return
        if patch is None or issues is None:
            return  # it has another commit or base; the next look finds that
        rules = self._rules(candidate.subject)
        work = plan.review(candidate.subject, candidate.trigger.prompt, patch, issues, rules)
        if work is None:
            what = "the patch, with its issues and the repository's rules, is"
            self._without_run(item, f"{what} too large for one task")
            return
        self._start(item, work)

    def _takes_up(self, item: WorkItem, plan: Plan) -> None:
        """From now on this factory's instructions hold for it, whatever is started later."""
        item.fingerprint = plan.fingerprint
        if item.mode != "free":
            item.mode = self._allowed.mode or ""

    def _lacks_criteria(self, candidate: _Candidate) -> bool:
        """Whether no test could prove anything about this ticket. Then it gets a question at once:
        that needs no run, and so no limit and no AMP."""
        item, criteria = candidate.item, criteria_in(candidate.subject.text)
        outcome = no_criteria(criteria)
        if outcome is None:
            return False
        item.commit = item.commit or self._github.newest_commit(item.repository)
        self._takes_up(item, candidate.plan)
        self._records.criteria(item, before_any_run(criteria))
        self._say(f"{item}: no run: {outcome.aborted}")
        self._finish(item, outcome)
        return True

    def _assign(self, candidate: _Candidate) -> None:
        """Writes down what is to be done about an issue, and begins with it."""
        plan, item = candidate.plan, candidate.item
        if not item.commit:
            item.commit = self._github.newest_commit(item.repository)
        comments = [
            comment.text
            for comment in self._github.comments(item.kind, item.repository, item.number)
            if comment.by is not None and self._may_write(candidate.listed, comment.by)
        ]
        prompt = candidate.trigger.prompt
        item.assignment = plan.assignment(candidate.subject, item.commit, prompt, comments)
        if item.assignment is None:
            self._without_run(item, "the issue is too large for one task")
            return
        if item.assignment.criteria:
            self._records.criteria(item, before_any_run(item.assignment.criteria))
        item.day, item.label = today(), IN_PROGRESS
        self._keep(item)
        self._advance(item)

    def _are_runs_used_up(self, item: WorkItem, stage: str) -> bool:
        """Whether this work item may start no run any more. Then it has ended."""
        needed = _RUNS_OF_A_CHOICE if stage == FOREMAN else 1
        if self._runs_left(item, stage) >= needed:
            return False
        if item.assignment is not None and item.assignment.results:
            self._finish(item, self._out_of_runs(item, item.assignment))
            return True
        started = item.runs(stage)
        self._records.waits(item, "runsPerWorkItem", self._runs_allowed(item))
        used = f"{started} runs were started, and none is known to AMP"
        self._without_run(item, f"{used}. The factory allows no more for one work item.")
        return True

    def _runs_left(self, item: WorkItem, stage: str) -> int:
        return self._runs_allowed(item) - item.runs(stage)

    def _runs_allowed(self, item: WorkItem) -> int:
        return self._limits_of(item).runs

    def _limits_of(self, item: WorkItem) -> Limits:
        plan = self._plans.get(item.factory)  # the work of one that is gone goes on
        return plan.limits if plan else self._allowed.limits

    def _are_dollars_used_up(self, item: WorkItem) -> bool:
        """Whether this work item has cost too much for another run. Then it has ended."""
        limits = self._limits_of(item)
        reason = limits.why_no_more(self._records.cost(item))
        if reason is None or limits.dollars is None:
            return False
        self._records.waits(item, "dollarsPerWorkItem", limits.dollars)
        if item.assignment is not None and item.assignment.results:
            self._say(f"{item}: no further run: {reason}")
            what = f"No further run was started. {reason}"
            self._finish(item, _instead(item.assignment, READY_FOR_HUMAN, what))
        else:
            # The baseline has run, or a run that came to nothing.
            what = "No further run was started."
            self._say(f"{item}: no further run: {reason}")
            self._finish(item, _nothing(item, what, reason))
        return True

    def _out_of_runs(self, item: WorkItem, assignment: Assignment) -> Outcome:
        """The work ends with its last result, because no run is left to go on from there."""
        self._records.waits(item, "runsPerWorkItem", self._runs_allowed(item))
        return _ended(assignment, _NO_RUNS_LEFT, aborted=_NO_RUNS_LEFT)

    def _no_room(self, plan: Plan, item: WorkItem) -> _Wait | None:
        limits, state = plan.limits, self._state
        if state.busy(plan.name) >= limits.at_once:
            reason = f"{limits.at_once} work items at once are the limit"
            return _Wait(reason, "workItemsAtOnce", limits.at_once)
        if item.day != today() and state.started_today(plan.name) >= limits.per_day:
            reason = f"{limits.per_day} work items a day are the limit"
            return _Wait(reason, "workItemsPerDay", limits.per_day)
        return None

    def _amp_not_ready(self) -> _Wait | None:
        if sum(1 for _ in self._state.with_runs()) >= self._allowed.amp_runs:
            reason = f"{self._allowed.amp_runs} runs in AMP at once are the limit"
            return _Wait(reason, "ampRuns", self._allowed.amp_runs)
        return self._model_not_ready()

    def _model_not_ready(self) -> _Wait | None:
        upstream = self._amp.upstream()
        if upstream.is_switching:
            return _Wait("AMP is in a switch to another model that is not complete")
        if upstream.name is None:
            return _Wait("AMP does not know which model answers")
        if upstream.name == "mock" and not self._allowed.mock_model:
            return _Wait("AMP answers with the mock model (--allow-mock-model)")
        return None

    def _wait(self, item: WorkItem, wait: _Wait) -> None:
        if wait.limit:
            self._records.waits(item, wait.limit, wait.allowed)
        self._wait_for(item.key, wait.reason, str(item))

    def _wait_for(self, key: str, reason: str, what: str = "") -> None:
        if self._waiting.get(key) != reason:
            self._waiting[key] = reason
            self._say(f"{what}: waits: {reason}" if what else reason)

    def _issues(self, candidate: _Candidate) -> list[LinkedIssue] | None:
        """What the pull request solves, as it was released: whoever may not write to the
        repository cannot change it afterwards."""
        issues = self._github.linked_issues(candidate.subject)
        if issues is None:
            return None
        gone = "Left out: somebody without write access opened or changed it after the release."
        listed, since = candidate.listed, candidate.item.released_at
        return [
            LinkedIssue(i.number, "", gone) if self._is_changed(i, listed, since) else i
            for i in issues
        ]

    def _is_changed(self, issue: LinkedIssue, listed: Listed, since: str) -> bool:
        """Whether somebody who may not write to the repository changed the issue since then."""
        return any(
            at >= since and (by is None or not self._may_write(listed, by))
            for at, by in issue.changes
        )

    def _rules(self, pull: Subject) -> str:
        """The rules of the repository from the branch that the pull request goes to. Its author
        may have changed them in the pull request."""
        for name in RULES_FILES:
            text = self._github.file(pull.repository, name, pull.base)
            if text is not None:
                return text
        return ""

    def _go_on(self, item: WorkItem, assignment: Assignment) -> None:
        """The next run for an issue in work: the checks alone, then the stages of the blueprint,
        and between them the foreman where there is a choice."""
        if item.labelled != item.label:
            try:
                if self._is_released_anew(item):
                    reason = "released again before its work began"
                    self._say(f"{item}: {reason}")
                    self._records.given_up(item, reason)
                    self._end(item)
                    return
                self._show_label(item)
            except RefusedRequestError as error:
                if error.status not in _GONE:
                    raise
                self._say(f"{item}: {error}; the issue is gone")
                self._records.given_up(item, f"The issue is gone: {error}")
                self._end(item)
                return
        if item.draft is not None or assignment.stages[assignment.stage].is_review:
            try:
                goes_on = self._follow_draft(item, assignment)
            except RefusedRequestError as error:
                if _may_pass(error):
                    raise
                self._finish(item, _ended(assignment, as_text(str(error)), aborted=str(error)))
                return
            if not goes_on:
                return
        baseline = self._state.baseline(item)
        if baseline and baseline.broken and item.released_at > baseline.ended_at:
            baseline = None  # somebody released it all the same: the checks get another chance
        if baseline and baseline.broken:
            proof = Proof(False, baseline.reason, _known(baseline.run_id))
            aborted = baseline.reason or "The repository's checks do not pass on this commit."
            self._records.judged(item, assignment, proof)
            self._finish(item, Outcome(baseline.broken, aborted=aborted))
            return
        work = next_run(assignment) if baseline else CHECKS
        if work is None:
            reason = (
                "The results are too long for the foreman to choose the next step."
                if assignment.is_asked
                else "Together with the test, the task of the next run is too long for AMP."
            )
            self._finish(item, _ended(assignment, reason, aborted=reason))
            return
        if self._are_runs_used_up(item, work.stage) or self._are_dollars_used_up(item):
            return
        wait = self._amp_not_ready()
        if not baseline and self._state.baseline_goes_on(item.repository, item.commit):
            wait = _Wait("the checks run on its commit for another issue")
        if wait is not None:
            self._wait(item, wait)
            return
        self._waiting.pop(item.key, None)
        self._start(item, work)

    def _is_released_anew(self, item: WorkItem) -> bool:
        """The work begins with taking the label away. When GitHub refused that for a while, it may
        be another release by now, of another text."""
        # Asked first, because this answer tells when the issue is gone.
        if RELEASED not in self._github.labels_of(item.repository, item.number):
            return False
        listed = Listed(item.kind, item.repository, item.number, frozenset())
        return any(
            event.label == RELEASED and event.at > item.released_at
            for event in self._github.subject(listed).labelled
        )

    def _start(self, item: WorkItem, work: Work) -> None:
        with tempfile.TemporaryDirectory(prefix="factory-") as scratch:
            url = f"{self._github_url}/{item.repository}.git"
            try:
                token = self._github.fetch_token(item.repository)
            except RefusedRequestError as error:
                if error.status not in _GONE:
                    raise
                self._without_run(item, str(error))
                return
            # An issue's run starts from what is on the default branch: people let that in. The
            # foreman and a reviewer change nothing that a check could judge.
            only_reads = work.stage == FOREMAN or (
                item.assignment is not None
                and work.stage in item.assignment.stages
                and item.assignment.stages[work.stage].is_test_review
            )
            trusted = item.kind == "issue" and not only_reads
            patches = item.assignment.patches_before(work.stage) if item.assignment else []
            try:
                bundle = bundle_commit(
                    url, token, item.commit, Path(scratch), configs=trusted, patches=patches
                )
            except UnusablePatchError as error:
                self._without_run(item, f"What is proven cannot be built upon: {error}")
                return
            try:
                repository_id = self._amp.hand_over(bundle.file)
            except RefusedRequestError as error:
                self._refused(item, error)
                return
        if self._state.stop.is_set:
            return
        # Written down before it is done: a run that nobody remembers would be paid for twice.
        first_day = item.day
        attempt = Attempt(
            repository_id,
            stage=work.stage,
            worker=work.worker,
            agent=work.agent,
            start_commit=bundle.commit,
            started_at=now(),
            controller_version=controller_version(),
        )
        item.day, item.model = item.day or today(), work.model or item.model
        item.attempts.append(attempt)
        self._keep(item)
        self._records.run(item, attempt)
        try:
            attempt.run_id = self._amp.start(work.agent, bundle.commit, repository_id, work.task)
        except UnansweredStartError:
            raise
        except RefusedRequestError as error:
            self._records.refused(item, attempt)
            item.attempts.remove(attempt)
            item.day = first_day
            self._keep(item)
            self._refused(item, error)
            return
        self._keep(item)
        self._records.run(item, attempt)
        self._say(f"{item}: started run {attempt.run_id} ({work.stage})")

    def _refused(self, item: WorkItem, error: RefusedRequestError) -> None:
        """AMP takes no run. Raises the error when it may take it later."""
        # AMP forgets what was handed over when it restarts; a killed AMP starts nothing.
        if error.status >= 500 or error.code in (KILLED, "unknown_repository"):
            raise error
        self._without_run(item, str(error))

    def _without_run(self, item: WorkItem, reason: str) -> None:
        self._say(f"{item}: no run: {reason}")
        outcome = _nothing(item, "No run was started.", reason)
        if item.assignment is not None and item.assignment.results:
            what = "No further run was started."
            outcome = _ended(item.assignment, what, as_text(reason), aborted=f"{what} {reason}")
        self._finish(item, outcome)

    # --- What comes of it -----------------------------------------------------------------------

    def _advance(self, item: WorkItem) -> None:
        attempt = item.last
        if item.result is None and attempt is not None and not attempt.over:
            if attempt.run_id is None:
                attempt.run_id = self._amp.run_on(attempt.repository_id)
                attempt.over = attempt.run_id is None
                if attempt.over:
                    self._records.no_run_came(item, attempt)
                self._keep(item)
                if attempt.run_id is None:
                    return  # the next look starts another one, within the limits
                self._records.run(item, attempt)
                self._say(f"{item}: found run {attempt.run_id}")
            run = self._amp.run(attempt.run_id)
            if run.status == "running":
                return
            self._say(f"{item}: run {attempt.run_id} ended as {run.status}")
            stop = self._state.stop.last_set_at()
            if run.status == "stopped" and stop and stop >= (attempt.started_at or stop):
                self._records.stopped(item, stop)
            outputs = self._outputs(attempt.run_id, run)
            self._records.ended(item, attempt, run, outputs)
            taken_over = self._taken_over_meanwhile(item)
            if taken_over is not None:
                attempt.over = True
                self._close(item, taken_over)
                return
            outcome = self._judge(item, attempt.stage, attempt.run_id, run, outputs)
            attempt.over = True
            if outcome is not None:
                self._finish(item, outcome)
            self._keep(item)
        if item.result is None:
            if item.assignment is not None:
                self._go_on(item, item.assignment)
            return
        try:
            if item.needs_draft and item.assignment is not None:
                self._draft(item, item.assignment)
            if not self._is_said(item):  # it may be, without an answer that reached the controller
                self._post(item)
                self._say(f"{item}: result posted")
            self._records.said(item)
            if item.labelled != item.label:
                self._show_label(item)
        except RefusedRequestError as error:
            if error.status not in (*_GONE, 422):
                raise
            self._say(f"{item}: {error}; the result is given up")
            self._records.given_up(item, f"GitHub does not take the result: {error}")
        self._end(item)

    def _finish(self, item: WorkItem, outcome: Outcome) -> None:
        """What came of it is known. The next look says it on GitHub."""
        if item.draft is not None and item.assignment is not None:
            outcome = _with_open_draft(item, item.draft, item.assignment, outcome)
        self._close(item, outcome)

    def _close(self, item: WorkItem, outcome: Outcome) -> None:
        """As `_finish`, for an outcome that says itself what is with the draft."""
        fitting = _fit_to_post(item, outcome)
        if self._allowed.mode == "free":  # also when it had to begin again, and could not
            item.mode = "free"
        self._records.result(item, fitting)
        item.result = fitting.text
        if item.kind == "issue":
            item.label = fitting.label or None
        item.needs_draft = fitting.is_fixed and item.draft is None
        self._keep(item)

    def _end(self, item: WorkItem) -> None:
        item.done, item.result, item.assignment = True, None, None
        self._keep(item)

    def _keep(self, item: WorkItem) -> None:
        self._state.items[item.key] = item
        self._state.save()

    def _taken_over_meanwhile(self, item: WorkItem) -> Outcome | None:
        """The end of the work, when a person ended the draft while a run was going on. Asked before
        the run is judged, because an error of GitHub's lets all of that happen again."""
        if item.draft is None:
            return None
        try:
            pull = self._github.pull_state(item.repository, item.draft)
        except RefusedRequestError as error:
            if _may_pass(error):
                raise
            return None  # the next step meets it again
        return None if pull.is_open and pull.is_draft else _taken_over(item.draft, pull)

    def _outputs(self, run_id: str, run: Run) -> Outputs:
        state = self._amp.factory_state(run_id)
        if not run.has_patch:
            return Outputs(factory_state=state)
        try:
            return Outputs(patch=self._amp.patch(run_id), factory_state=state)
        except AnswerTooLargeError:
            return Outputs(no_patch="its patch is too large to be read", factory_state=state)
        except RefusedRequestError as error:
            if error.code != "output_removed":
                raise
            return Outputs(no_patch=str(error), factory_state=state)

    def _judge(
        self, item: WorkItem, stage: str, run_id: str, run: Run, outputs: Outputs
    ) -> Outcome | None:
        """What came of the work item with this run, or None when it goes on."""
        if item.assignment is None:
            return self._review(item, run, outputs)
        if stage == BASELINE:
            return self._judge_baseline(item, item.assignment, run_id, run)
        if stage == FOREMAN:
            return self._judge_proposal(item, item.assignment, run_id, run, outputs)
        outcome = self._judge_stage(item, item.assignment, run_id, run, outputs)
        if outcome.proof is not None:
            self._records.judged(item, item.assignment, outcome.proof)
        if outcome.criteria:
            self._records.criteria(item, outcome.criteria)
            if item.assignment.stages[stage].proof == "specified":
                self._records.changed_tests(item, outcome.changed_tests)
        if outcome.must_fix is not None:
            optional = outcome.optional or 0
            self._records.tests_reviewed(item, run_id, outcome.must_fix, optional)
        return self._after(item, item.assignment, run_id, outcome)

    def _judge_stage(
        self, item: WorkItem, assignment: Assignment, run_id: str, run: Run, outputs: Outputs
    ) -> Outcome:
        """What a run at a stage of the blueprint came to."""
        if assignment.stages[assignment.stage].is_test_review:
            return self._judge_test_review(item, assignment, run_id, run, outputs)
        answered = self._answered(item, run, outputs)
        if isinstance(answered, Outcome):
            return answered
        if outputs.no_patch is not None:
            return _nothing(item, "Nothing is known of the run's patch.", outputs.no_patch)
        try:
            printed = self._amp.check_outputs(run_id) if run.checks else {}
        except AnswerTooLargeError:
            return _nothing(item, "What the checks printed is too large to be read.", "")
        try:
            patch = self._rewritten(item, assignment, outputs.patch) if outputs.patch else b""
        except UnusablePatchError as error:
            return _nothing(item, "The patch of the run cannot be used.", str(error))
        except RefusedRequestError as error:
            if error.status not in _GONE:
                raise
            # Without its repository there is nothing to judge, and nobody to wait for.
            gone = _nothing(item, "The patch of the run cannot be judged.", str(error))
            return replace(gone, is_final=True)
        work, ran = assignment.stages[assignment.stage], (patch, run.checks, printed)
        paths = assignment.test_paths, assignment.protected_paths
        if work.proof == "specified":
            outcome = judge_specification(*ran, assignment.criteria, *paths)
        elif work.proof == "built":
            built = with_feature(assignment.test.criteria if assignment.test else ())
            outcome = judge_solution(BUILD, *ran, *paths)
            outcome = replace(outcome, criteria=built if outcome.is_proven else ())
        elif work.is_solution:
            outcome = judge_solution(FIX, *ran, *paths)
        else:
            outcome = judge_reproduction(*ran, *paths)
        baseline = self._state.baseline(item)
        # What it builds on.
        builds_on = work.is_solution or assignment.is_correction(assignment.stage)
        before = [proven.run_id for proven in assignment.proven_patches] if builds_on else []
        runs = _known(baseline.run_id if baseline else None, *before, run_id)
        return replace(
            outcome,
            text=f"{outcome.text}\n\n{answered}",
            proof=replace(outcome.proof, runs=runs) if outcome.proof else None,
        )

    def _judge_test_review(
        self, item: WorkItem, assignment: Assignment, run_id: str, run: Run, outputs: Outputs
    ) -> Outcome:
        """What a review of the tests came to. Its findings decide, not what the reviewer thinks of
        them. Without findings that can be read it is no review."""
        found = self._review(item, run, outputs)
        if found.must_fix is None:
            return found
        reason = f"The test review found {_count(found.must_fix)} that must be fixed."
        runs = _known(assignment.test.run_id if assignment.test else None, run_id)
        holds = found.must_fix == 0
        return replace(
            found,
            aborted="" if holds else reason,
            proof=Proof(holds, None if holds else reason, runs),
        )

    def _rewritten(self, item: WorkItem, assignment: Assignment, patch: bytes) -> bytes:
        """The patch of the run at this stage as our own git writes it, so that what is judged is
        what git makes of it."""
        with tempfile.TemporaryDirectory(prefix="factory-") as scratch:
            return rewritten(
                f"{self._github_url}/{item.repository}.git",
                self._github.fetch_token(item.repository),
                item.commit,
                Path(scratch),
                patch,
                before=assignment.patches_before(assignment.stage),
                whole=assignment.is_correction(assignment.stage),
            )

    # --- The way through the blueprint ----------------------------------------------------------

    def _after(
        self, item: WorkItem, assignment: Assignment, run_id: str, outcome: Outcome
    ) -> Outcome | None:
        """The end of the work after a run at a stage, or None when it goes on."""
        stage = assignment.stage
        proven = outcome.is_proven
        assignment.results.append(
            StageResult(
                stage=stage,
                run_id=run_id,
                text=outcome.text,
                label=outcome.label,
                proven=proven,
                aborted=outcome.aborted,
                note=assignment.note,
                judged=outcome.proof is not None,
            )
        )
        if proven:
            assignment.prove(
                ProvenPatch(
                    run_id,
                    outcome.patch,
                    outcome.test_name,
                    list(outcome.criteria),
                    list(outcome.changed_tests),
                )
            )
            if assignment.stages[stage].proof == "specified":
                assignment.findings = []  # they were about the tests before these
        if assignment.stages[stage].is_test_review and outcome.must_fix is not None:
            findings = must_fix_in(outcome.text) or []
            if outcome.must_fix and not findings:  # never agreed because they got lost
                findings = [f"{_count(outcome.must_fix)}, which cannot be read from the review."]
            return self._after_test_review(item, assignment, findings)
        ways = assignment.allowed_ways
        if proven and len(ways) == 1 and ways[0].stage != END:
            assignment.go_to(ways[0].stage)
            return None
        # Nobody judges work of their own.
        is_own = assignment.foreman.worker == assignment.stages[stage].worker
        if outcome.is_final or is_own or (proven and len(ways) == 1):
            return _ended(assignment)
        if self._runs_left(item, FOREMAN) < _RUNS_OF_A_CHOICE:
            return self._out_of_runs(item, assignment)
        assignment.is_asked = True
        return None

    def _after_test_review(
        self, item: WorkItem, assignment: Assignment, findings: list[str]
    ) -> Outcome | None:
        """What must be fixed goes back to the worker who wrote the tests, as often as the factory
        allows. Nobody is asked about that."""
        assignment.findings = findings
        ways, work = assignment.stages[assignment.stage].ways, assignment.stages
        if not findings:
            built = [w.stage for w in ways if w.stage != END and work[w.stage].is_solution]
            if not built:
                return _ended(assignment)
            assignment.go_to(built[0])
            return None
        allowed, found = self._limits_of(item).correction_rounds, _count(len(findings))
        if assignment.correction_rounds >= allowed:
            if allowed:
                self._records.waits(item, "correctionRounds", allowed)
            what = f"The test review found {found}, and the factory allows no more corrections."
            return _instead(assignment, READY_FOR_HUMAN, what)
        assignment.correction_rounds += 1
        specify = (w.stage for w in ways if w.stage != END and work[w.stage].proof == "specified")
        assignment.go_to(next(specify))
        self._say(f"{item}: {found} in the tests, correction {assignment.correction_rounds}")
        return None

    def _judge_proposal(
        self, item: WorkItem, assignment: Assignment, run_id: str, run: Run, outputs: Outputs
    ) -> Outcome | None:
        """What the foreman proposed is carried out, if it is allowed now. The end of the work, or
        None when it goes on."""
        try:
            step = self._proposal(item, assignment, run, outputs)
        except RefusedStepError as refusal:
            self._records.proposed(item, assignment, run_id, refusal.step, str(refusal))
            said = without_credentials(str(refusal))
            self._say(f"{item}: the foreman's proposal is refused: {said}")
            reasons = [*filter(None, [assignment.refusal]), str(refusal)]
            more = [_quoted("\n".join(reasons))]
            if not refusal.is_final and len(reasons) == 1:
                if self._runs_left(item, FOREMAN) >= _RUNS_OF_A_CHOICE:
                    assignment.refusal = str(refusal)
                    return None
                self._records.waits(item, "runsPerWorkItem", self._runs_allowed(item))
                more.append(_NO_RUNS_LEFT)
            what = "The foreman, an agent, proposed no next step that is allowed."
            return _instead(assignment, READY_FOR_HUMAN, what, *more)
        self._records.proposed(item, assignment, run_id, step, None)
        self._say(f"{item}: the foreman chose: {step.decision} {step.stage}".rstrip())
        because = f"The foreman, an agent, chose this step because:\n\n{_quoted(step.reason)}"
        match step.decision:
            case "stage":
                assignment.go_to(step.stage, step.task)
                return None
            case "end":
                return _ended(assignment, because)
            case "ask":
                what = "The factory needs an answer to go on."
                return _instead(assignment, NEEDS_INFO, what, _quoted(step.question), because)
            case _:
                what = "The factory gives up on this issue, and a person takes over."
                return _instead(assignment, READY_FOR_HUMAN, what, because)

    def _proposal(self, item: WorkItem, assignment: Assignment, run: Run, outputs: Outputs) -> Step:
        """Raises `RefusedStepError`."""
        answered = self._answered(item, run, outputs)
        if isinstance(answered, Outcome):
            raise RefusedStepError(answered.aborted, is_final=answered.is_final)
        if outputs.no_patch is not None:
            raise RefusedStepError(f"nothing is known of its patch: {outputs.no_patch}")
        patch = (outputs.patch or b"").decode(errors="replace")
        step = read_step(patch, assignment.allowed_ways)
        if step.stage and stage_task(assignment, step.stage, step.task) is None:
            raise RefusedStepError("together with the issue, the task is too long for AMP", step)
        return step

    def _judge_baseline(
        self, item: WorkItem, assignment: Assignment, run_id: str, run: Run
    ) -> Outcome | None:
        if run.status != "succeeded":
            what = f"The run for the repository's checks ended as `{_word(run.status)}`."
            return _nothing(item, what, run.error)
        if not run.has_patch:
            reason = (
                "AMP runs them on a patch only, and the repository's .gitignore hides .factory/"
            )
            return _nothing(item, "The repository's checks did not run.", reason)
        try:
            printed = self._amp.check_outputs(run_id) if run.checks else {}
        except AnswerTooLargeError:
            printed = None
        broken = broken_baseline(run.checks, printed)
        # Its first paragraph is ours, what follows shows what the checks printed.
        reason = broken.partition("\n\n")[0] if broken else None
        if broken:
            text = f"{broken}\n\nThe run of the checks: `{run_id}`."
            broken = _fit_to_post(item, Outcome(text)).text
        if all(map(has_ended, run.checks)):
            self._state.keep_baseline(item, Baseline(now(), broken, run_id, reason))
        if broken is None:
            return None
        self._records.judged(item, assignment, Proof(False, reason, (run_id,)))
        return Outcome(broken, aborted=reason or "")

    def _answered(self, item: WorkItem, run: Run, outputs: Outputs) -> str | Outcome:
        """Which model answered, for people; or why nothing that it left in this run is used."""
        if run.status != "succeeded":
            outcome = _nothing(item, f"The run ended as `{_word(run.status)}`.", run.error)
            # What the operator ended does not go on by itself.
            return replace(outcome, is_final=run.status in ("stopped", "killed"))
        models, upstream = outputs.models, outputs.model_upstream
        if wrong := wrong_model(models, upstream, item.model, mock_model=self._allowed.mock_model):
            return replace(_nothing(item, *wrong), is_final=True)
        if models is None:
            answered = "AMP does not know which model answered."
        else:
            answered = f"Model: {', '.join(models) or 'none'}."
        if upstream is None:
            answered += " AMP cannot tell whether that was the mock model."
        return answered

    def _review(self, item: WorkItem, run: Run, outputs: Outputs) -> Outcome:
        answered = self._answered(item, run, outputs)
        if isinstance(answered, Outcome):
            return answered
        if not run.has_patch:
            return _nothing(item, "The run left no findings.", "it changed no file")
        if outputs.patch is None:
            return _nothing(item, "The run left no findings.", outputs.no_patch or "")
        try:
            findings = read_findings(outputs.patch.decode(errors="replace"))
        except NoAnswerError as error:
            return _nothing(item, "The run left no findings.", str(error))
        must_fix = sum(finding.must_fix for finding in findings)
        return Outcome(
            f"{shown(findings)}\n\n{answered}",
            must_fix=must_fix,
            optional=len(findings) - must_fix,
        )

    # --- The draft of a fix or a feature --------------------------------------------------------

    def _draft(self, item: WorkItem, assignment: Assignment) -> None:
        """Opens the draft for a proven fix or feature, and makes the result say so; or why there
        is none. Raises the error of a service that may answer later."""
        failed = self._try_draft(item, assignment, item.result or "")
        if failed is not None:
            fitting = _fit_to_post(item, failed)
            self._records.result(item, fitting)
            item.result = fitting.text
        else:
            draft = f"in the draft #{item.draft}"
            done = (
                f"The feature is built {draft}: new tests fail without it"
                if assignment.criteria
                else f"The bug is fixed {draft}: a new test fails without the fix"
            )
            item.result = (
                f"{done}, and with it every check passes. The proof is there. Whether it is merged "
                "is for people to decide."
            )
        item.needs_draft = False
        self._keep(item)

    def _try_draft(self, item: WorkItem, assignment: Assignment, result: str) -> Outcome | None:
        """Opens the draft, or says why there is none. `result` is what came of the fix."""
        test, fix = assignment.test, assignment.fix
        if test is None or fix is None:
            raise AssertionError("only what is proven gets a draft")
        what, tests = ("feature", "tests") if assignment.criteria else ("fix", "test")
        # This answer tells when the issue is gone.
        self._github.labels_of(item.repository, item.number)
        try:
            number = self._open_draft(item, assignment, test, fix, result)
        except (_NoDraftError, UnusablePatchError, OtherFilesError, RefusedRequestError) as error:
            if isinstance(error, RefusedRequestError) and _may_pass(error):
                raise
            reason = f"There is a {what}, but no pull request was opened: {error}."
            self._say(f"{item}: no draft: {error}")
            where = (
                f"AMP has the {tests} as the patch of the run `{test.run_id}` and the {what}, "
                f"which builds on it, as that of the run `{fix.run_id}`."
            )
            text = f"No pull request was opened.\n\n{as_text(str(error))}\n\n{where}"
            return Outcome(f"{text}\n\n{result}", aborted=reason)
        self._records.drafted(item, number, item.draft_commit)
        self._say(f"{item}: opened the draft #{number}")
        item.draft = number
        self._keep(item)
        return None

    def _open_draft(
        self,
        item: WorkItem,
        assignment: Assignment,
        test: ProvenPatch,
        fix: ProvenPatch,
        result: str,
    ) -> int:
        """The number of the draft. What an earlier try left on GitHub is
        used, so that there are never two."""
        where, branch = item.repository, _branch_of(item)
        solved = "Build the feature" if assignment.criteria else "Fix the bug"
        # First, because it is there whatever has happened since.
        opened = self._github.own_pull(where, branch)
        if opened is not None:
            return opened
        self._refuse_when_changed(item)
        with tempfile.TemporaryDirectory(prefix="factory-") as scratch:
            made = commits_of(
                f"{self._github_url}/{where}.git",
                self._github.fetch_token(where),
                item.commit,
                Path(scratch),
                [test.patch, fix.patch],
            )
        test_files, fix_files = made.commits
        there = self._github.branch(where, branch)
        if there is None:
            first = (
                f"Add the tests for the feature of issue {item.number}"
                if assignment.criteria
                else f"Add a test that fails because of issue {item.number}"
            )
            commit = self._github.commit(where, item.commit, made.start, first, test_files)
            second = f"{solved} of issue {item.number}"
            commit = self._github.commit(where, commit, test_files.tree, second, fix_files)
            self._github.create_branch(where, branch, commit)
        else:
            commit, files = there
            if files != fix_files.tree:
                raise _NoDraftError(f"There is a branch {branch} with something else")
        # From here on there may be a draft, whether or not GitHub's answer arrives.
        item.draft_commit = commit
        self._keep(item)
        baseline = self._state.baseline(item)
        checked = baseline.run_id if baseline else None
        text = (
            feature_text(item.number, item.commit, checked, assignment, test, fix, result)
            if assignment.criteria
            else text_of(item.number, item.commit, checked, test, fix, result)
        )
        text += f"\n{_made_by(item)}\n"
        # Not the issue's own title. Anybody may have written that, and with a squash it becomes a
        # commit message on the default branch, where "closes #7" counts.
        title = f"{solved} of issue #{item.number}"
        # Once more: making the commits took a while.
        self._refuse_when_changed(item)
        return self._github.open_draft(where, branch, title, text)

    # --- The review of the draft, and the rework after it ----------------------------------------

    def _follow_draft(self, item: WorkItem, assignment: Assignment) -> bool:
        """Brings what is proven to GitHub, waits for its review and acts on that. Whether a run is
        to start now."""
        if item.draft is None:
            fitting = _fit_to_post(item, _ended(assignment))
            failed = None
            if fitting.is_fixed:
                failed = self._try_draft(item, assignment, fitting.text)
            if failed is not None or not fitting.is_fixed:
                self._close(item, failed or fitting)
            return False  # the review takes a while
        number, stage = item.draft, assignment.stages[assignment.stage]
        pull = self._github.pull_state(item.repository, number)
        if not pull.is_open:
            self._close(item, _taken_over(number, pull))
            return False
        is_pushed = assignment.pushed_reworks == len(assignment.reworks)
        # The controller itself ends the draft last, so there it may be its own doing.
        if not pull.is_draft and not (stage.is_review and is_pushed):
            self._close(item, _taken_over(number, pull))
            return False
        if not stage.is_review:
            return True
        try:
            if not is_pushed:
                self._push_rework(item, assignment, number)
                return False
            self._read_review(item, assignment, number, pull)
        except (_NoDraftError, UnusablePatchError, OtherFilesError, RefusedRequestError) as error:
            if isinstance(error, RefusedRequestError) and _may_pass(error):
                raise
            self._say(f"{item}: the draft #{number} is left alone: {error}")
            what = f"The factory stopped its work on the draft #{number}, and a person takes over."
            text = f"{what}\n\n{as_text(str(error))}"
            if not is_pushed:
                run = assignment.reworks[-1].run_id
                text += f"\n\nAMP has the last rework as the patch of the run `{run}`."
            self._close(item, Outcome(text, aborted=f"{what} {error}"))
        return False

    def _push_rework(self, item: WorkItem, assignment: Assignment, number: int) -> None:
        """Adds the last rework to the branch, with a comment that has its proof. What an earlier
        try left there is used."""
        where, branch, rework = item.repository, _branch_of(item), assignment.reworks[-1]
        there = self._github.branch(where, branch)
        if there is None:
            raise _NoDraftError(f"The branch {branch} is gone")
        with tempfile.TemporaryDirectory(prefix="factory-") as scratch:
            made = commits_of(
                f"{self._github_url}/{where}.git",
                self._github.fetch_token(where),
                item.commit,
                Path(scratch),
                [proven.patch for proven in assignment.proven_patches],
            )
        *_, before, after = made.commits
        commit, files = there
        if commit == item.draft_commit:
            if assignment.next_commit is None:
                thing = "feature" if assignment.criteria else "fix"
                what = (
                    f"Rework the {thing} of issue {item.number}, round {assignment.rework_rounds}"
                )
                made_commit = self._github.commit(where, commit, before.tree, what, after)
                # Written down first. GitHub may show the branch as it was for a while after it was
                # moved, and moving it to the same commit again changes nothing.
                assignment.next_commit = made_commit
                self._keep(item)
            commit = assignment.next_commit
            self._github.move_branch(where, branch, commit)
        elif files != after.tree:
            raise _NoDraftError(f"Somebody else changed the branch {branch}")
        self._say_rework(item, assignment, number, commit, rework)
        self._records.reworked(item, commit)
        item.earlier_commits.append(item.draft_commit)
        item.draft_commit = commit
        assignment.pushed_reworks += 1
        assignment.next_commit = None
        self._keep(item)
        self._say(f"{item}: pushed a rework to the draft #{number}")

    def _say_rework(
        self,
        item: WorkItem,
        assignment: Assignment,
        number: int,
        commit: str,
        rework: ProvenPatch,
    ) -> None:
        mark = _mark(f"{item.key} rework {len(assignment.reworks)}")
        if self._github.has_commented("pull", item.repository, number, mark):
            return
        text = (
            f"{mark}\n## Rework by the factory\n\nCommit {commit} answers the review of "
            f"{item.draft_commit}. It has the same proof as the "
            f"{'feature' if assignment.criteria else 'fix'}, by the run "
            f"`{rework.run_id}`."
        )
        if in_tests := len(assignment.findings) - len(assignment.findings_for_rework):
            are = "is in a test" if in_tests == 1 else "are in tests"
            text += (
                f" {_count(in_tests)} of that review {are}, which no rework may change: a person "
                "has to look at that."
            )
        result = assignment.shown.text if assignment.shown else ""
        if len(result) < _LONGEST_REVIEW and not holds_credential(result):
            text += f"\n\n{result}"
        text += f"\n\n{_made_by(item)}\n"
        self._github.post_comment("pull", item.repository, number, text)

    def _read_review(
        self, item: WorkItem, assignment: Assignment, number: int, pull: PullState
    ) -> None:
        """Only what this App said about the newest commit counts, and of that the last."""
        there = self._github.branch(item.repository, _branch_of(item))
        newest = there[0] if there else None
        if newest in item.earlier_commits:
            if not pull.is_draft:
                self._close(item, _taken_over(number, pull))
                return
            # GitHub may still show the branch as it was before the last push, or somebody set it
            # back. What was said about a commit that is not there does not count.
            self._wait_for_github(
                item,
                f"the draft #{number} to have {item.draft_commit}",
                f"The branch {_branch_of(item)} is at an older commit than {item.draft_commit}",
            )
            return
        if newest != item.draft_commit:
            raise _NoDraftError(f"Somebody else changed the branch {_branch_of(item)}")
        said = [
            _without_heading(text)
            for text in self._github.own_reviews(item.repository, number, item.draft_commit)
        ]
        verdicts = [found for text in said if (found := must_fix_in(text)) is not None]
        if not verdicts:
            if not pull.is_draft:
                self._close(item, _taken_over(number, pull))
            elif said:
                raise _NoDraftError(f"The review of {item.draft_commit} came to no result")
            else:
                self._wait_for_review(item, number)
            return
        self._waiting.pop(item.key, None)
        findings = verdicts[-1]
        reason = f"The review found {_count(len(findings))} that must be fixed."
        proof = Proof(not findings, reason if findings else None)
        self._records.judged(item, assignment, proof, item.draft_commit)
        if not findings:
            if pull.is_draft:
                self._mark_ready(item, pull)
            self._say(f"{item}: #{number} is ready")
            self._close(item, _ready(item, assignment, number))
        elif not pull.is_draft:
            self._close(item, _taken_over(number, pull))
        else:
            self._send_back(item, assignment, findings)

    def _mark_ready(self, item: WorkItem, pull: PullState) -> None:
        why = "The review found nothing that must be fixed, but the draft cannot be marked as ready"
        try:
            self._github.mark_ready(item.repository, pull.id)
        except RefusedRequestError as error:
            if not _may_pass(error):
                raise _NoDraftError(f"{why}: {error}") from error
            self._wait_for_github(item, "GitHub to mark the draft as ready", f"{why}: {error}")
            raise
        except ServiceError as error:
            self._wait_for_github(item, "GitHub to mark the draft as ready", f"{why}: {error}")
            raise

    def _wait_for_review(self, item: WorkItem, number: int) -> None:
        """While AMP has no model for a reviewer either, the time does not count."""
        what = item.key, f"review of {item.draft_commit}"
        try:
            model = self._model_not_ready()
        except ServiceError as error:
            self._since.pop(what, None)
            # Whatever AMP says to this, it is no refusal of anything about the draft.
            raise ServiceError(str(error)) from error
        if model is not None:
            self._since.pop(what, None)
            self._wait(item, model)
            return
        if self._is_overdue(*what):
            raise _NoDraftError(
                f"Nobody reviewed {item.draft_commit} within {self._allowed.review_hours:g} hours. "
                "Is there a review factory for this repository, and does it look at the factory's "
                "own drafts?"
            )
        self._wait_for(item.key, f"no review of the draft #{number} yet", str(item))

    def _wait_for_github(self, item: WorkItem, what: str, why: str) -> None:
        """Raises `_NoDraftError` with `why` when it takes as long as a review may take."""
        if self._is_overdue(item.key, what):
            raise _NoDraftError(why)
        self._wait_for(item.key, what, str(item))

    def _is_overdue(self, key: str, what: str) -> bool:
        since = self._since.setdefault((key, what), time.monotonic())
        return time.monotonic() - since > self._allowed.review_hours * 3600

    def _send_back(self, item: WorkItem, assignment: Assignment, findings: list[str]) -> None:
        """What the review found goes to a worker, as often as the factory allows. A person gets it
        at once when all of it is in tests."""
        assignment.findings = findings
        allowed = self._limits_of(item).rework_rounds
        found = _count(len(findings))
        if not assignment.findings_for_rework:
            where = "in a test" if len(findings) == 1 else "all in tests"
            what = f"The last review found {found}, {where}, and no rework may change a test."
            self._finish(item, Outcome(what, aborted=what))
            return
        if assignment.rework_rounds >= allowed:
            if allowed:
                self._records.waits(item, "reworkRounds", allowed)
            what = f"The last review found {found}, and the factory allows no more rework."
            self._finish(item, Outcome(what, aborted=what))
            return
        assignment.rework_rounds += 1
        ways = assignment.stages[assignment.stage].ways
        assignment.go_to(next(way.stage for way in ways if way.stage != END))
        self._records.sent_back(item, assignment.rework_rounds)
        self._keep(item)
        self._say(f"{item}: {found} must be fixed, round {assignment.rework_rounds}")

    def _refuse_when_changed(self, item: WorkItem) -> None:
        """Whoever reviews the draft judges it by the issue as it is then."""
        where = item.repository, item.number
        listed = Listed(item.kind, *where, frozenset())
        if self._is_changed(self._github.issue(*where), listed, item.released_at):
            raise _NoDraftError(
                "Somebody without write access changed the issue after its release, and a review "
                "would go by what it says now"
            )

    # --- Saying it on GitHub --------------------------------------------------------------------

    def _is_said(self, item: WorkItem) -> bool:
        mark = _mark(item.key)
        if item.kind == "pull":
            return self._github.has_reviewed(item.repository, item.number, item.commit, mark)
        return self._github.has_commented(item.kind, item.repository, item.number, mark)

    def _post(self, item: WorkItem) -> None:
        # The one whose result is shown: the last can be the foreman's.
        result = item.assignment.shown if item.assignment else None
        run_id = result.run_id if result else item.last and item.last.run_id
        run = f", run `{run_id}`" if run_id else ""
        what = _REVIEW if item.kind == "pull" else "The factory's run"
        # Without any run it is the controller's own question.
        by = " Written by an agent: advice, not an approval." if item.attempts else ""
        text = (
            f"{_mark(item.key)}\n## {what}\n\n{item.result}\n\n_Commit {item.commit}{run}.{by}_\n\n"
            f"{_made_by(item)}\n"
        )
        if item.kind == "issue":
            text += _HOW_TO_GO_ON
        if item.kind == "pull":
            self._github.post_review(item.repository, item.number, item.commit, text)
        else:
            self._github.post_comment(item.kind, item.repository, item.number, text)

    def _show_label(self, item: WorkItem) -> None:
        """Replaces the label that says how it stands with the issue. All others stay."""
        where, label = (item.repository, item.number), item.label
        there = self._github.labels_of(*where)
        gone = (there & STATES) - {label}
        if item.result is not None and item.labelled and RELEASED in gone:
            # It was taken away when the work began, so somebody released it again. That holds now.
            gone, label = gone - {RELEASED}, None
        if label is not None and label not in there:
            self._github.add_label(*where, label)
        for name in sorted(gone):
            self._github.remove_label(*where, name)
        item.labelled = item.label
        self._keep(item)

    def _comment_once(self, listed: Listed, key: str, text: str) -> None:
        if key in self._state.said:
            return
        where = listed.kind, listed.repository, listed.number
        mark = _mark(f"{listed} {key}")
        if not self._github.has_commented(*where, mark):
            self._github.post_comment(*where, f"{mark}\n{text}\n")
            self._say(f"{listed}: {text}")
        self._state.said.append(key)
        self._state.save()


def stop_runs(state: State, amp: Amp, say: Callable[[str], None]) -> bool:
    """Stops every run that the state knows. Whether AMP answered for each of them."""
    answered = True
    for item in state.with_runs():
        attempt = item.last
        try:
            run_id = attempt and (attempt.run_id or amp.run_on(attempt.repository_id))
            if run_id and amp.run(run_id).status == "running":
                amp.stop(run_id)
                say(f"{item}: stopped run {run_id}")
        except ServiceError as error:
            say(f"{item}: {error}")
            answered = False
    return answered


def _mark(key: str) -> str:
    """The first line of what the factory says about this. GitHub does not show it."""
    return f"<!-- agent-microbox-factory {_hash(key)} -->"


def _made_by(item: WorkItem) -> str:
    """Which state of the factory did it, and which controller says so."""
    known = f"`{item.fingerprint}`" if item.fingerprint else "with an unknown fingerprint"
    line = f"_Factory {known}, controller {controller_version()}._"
    return f"{_FREE_MODE}\n\n{line}" if item.mode == "free" else line


def _hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def _branch_of(item: WorkItem) -> str:
    return f"{OWN_BRANCHES}issue-{item.number}-{_hash(item.key)[:12]}"


def _count(findings: int) -> str:
    return "1 finding" if findings == 1 else f"{findings} findings"


def _without_heading(review: str) -> str:
    """What stands below the heading that `_post` gives a review."""
    return review.partition(f"\n## {_REVIEW}\n\n")[2]


def _ready(item: WorkItem, assignment: Assignment, number: int) -> Outcome:
    rounds = assignment.rework_rounds
    after = f", after {rounds} round{'s' * (rounds > 1)} of rework," if rounds else ""
    shown = (
        "New tests fail without the feature"
        if assignment.criteria
        else "A new test fails without the fix"
    )
    return Outcome(
        f"The pull request #{number} is ready. {shown}, with it every "
        f"check passes, and{after} the review of {item.draft_commit} found nothing that must be "
        "fixed. The proof and the review are there. Whether it is merged is for people to decide."
    )


def _taken_over(number: int, pull: PullState) -> Outcome:
    """A person did something with the pull request before the work on it was over."""
    if pull.is_merged:
        what, label = f"The pull request #{number} was merged", ""  # nothing is left to do
    elif not pull.is_open:
        what, label = f"The pull request #{number} was closed", READY_FOR_HUMAN
    else:
        what, label = f"Somebody marked the draft #{number} as ready", READY_FOR_HUMAN
    what += " before its review and rework were over. The factory does nothing more to it."
    return Outcome(what, label, aborted=what)


def _with_open_draft(
    item: WorkItem, number: int, assignment: Assignment, outcome: Outcome
) -> Outcome:
    """The work ends without a rework that satisfies the review."""
    if not assignment.findings:
        what = f"The draft #{number} stays a draft: it has no review yet."
        text = f"{what}\n\n{outcome.text}"
        return replace(outcome, text=text, aborted=f"{what} {outcome.aborted}".strip())
    what = f"The draft #{number} stays a draft: its review found something that must be fixed."
    findings = "\n\n".join(["**What must be fixed**", *map(as_text, assignment.findings)])
    if len(findings) + len(outcome.text) > _LONGEST_REVIEW - len(what) - 100:
        findings = f"What must be fixed is in the review of {item.draft_commit}."
    return replace(
        outcome,
        text=f"{what}\n\n{outcome.text}\n\n{findings}",
        aborted=f"{what} {outcome.aborted}".strip(),
    )


def _may_pass(error: RefusedRequestError) -> bool:
    is_limit = error.status == 403 and "rate limit" in str(error).lower()
    return error.status >= 500 or error.status in _LATER or is_limit


def _word(text: str) -> str:
    return re.sub(r"\W", "", text)


def _known(*runs: str | None) -> tuple[str, ...]:
    return tuple(run for run in runs if run is not None)


def _nothing(item: WorkItem, what: str, reason: str) -> Outcome:
    if len(reason) > _LONGEST_REASON:
        reason = f"{reason[:_LONGEST_REASON]}…"
    outcome = (
        "This commit was not reviewed" if item.kind == "pull" else "Nothing came of this issue"
    )
    text = f"{outcome}. {what}" + (f"\n\n{as_text(reason)}" if reason else "")
    return Outcome(text, aborted=f"{what} {reason}".strip())


def _ended(assignment: Assignment, *more: str, aborted: str = "") -> Outcome:
    """The work ends with what its runs came to. `aborted` says why there."""
    last, result = assignment.results[-1], assignment.shown or assignment.results[-1]
    if last is not result and last.label == NEEDS_INFO and assignment.is_correction(last.stage):
        # Only a person can answer, and another correction would lack the answer as well.
        earlier = _unless_unfit(
            "**The tests so far, which the review found wanting**", result.text, len(last.text)
        )
        asked = last.text
        if holds_credential(asked):
            asked = (
                "The question of the run is not shown: around it is something that looks like a "
                "credential."
            )
        return Outcome(
            "\n\n".join([asked, *more, earlier]),
            NEEDS_INFO,
            aborted=f"{last.aborted} {aborted}".strip(),
        )
    parts = [result.text]
    if last.judged and assignment.stages[last.stage].is_test_review:
        parts += [_test_review(assignment, last, len(result.text))]
    elif result is not last:
        what = "That was proven at an earlier stage. The last run proved nothing more:"
        parts += [what, _quoted(f"{last.stage}: {last.aborted}")]
        is_solution = assignment.stages[last.stage].is_solution
        fits = len(result.text) + len(last.text) < _LONGEST_REVIEW // 2
        if is_solution and last.judged and fits and not holds_credential(last.text):
            parts += [last.text]
        if assignment.findings and assignment.fix is None:
            open_ones = "\n\n".join(map(as_text, assignment.findings))
            parts += [_unless_unfit("**What must be fixed**", open_ones, len(result.text))]
    elif assignment.stages[last.stage].proof == "specified" and assignment.awaits_test_review:
        parts += ["Another worker was to compare these tests with the ticket. That did not happen."]
    return Outcome(
        "\n\n".join([*parts, *more]),
        result.label,
        aborted=f"{last.aborted} {aborted}".strip(),
        is_fixed=assignment.fix is not None,
    )


def _test_review(assignment: Assignment, review: StageResult, taken: int) -> str:
    """What another worker said about the tests that are shown above it."""
    rounds = assignment.correction_rounds
    after = f", after {rounds} correction{'s' * (rounds > 1)}," if rounds else ""
    found = "nothing" if review.proven else "something"
    what = (
        f"**The review of the tests**\n\nAnother worker compared them with the ticket and{after} "
        f"found {found} that must be fixed."
    )
    return _unless_unfit(what, review.text, taken)


def _unless_unfit(what: str, text: str, taken: int) -> str:
    """Findings, which may not keep the result next to them from being shown. That one has `taken`
    this many characters."""
    if holds_credential(text):
        return f"{what}\n\nThe text holds something that looks like a credential: it is not shown."
    if taken + len(text) > _LONGEST_REVIEW - 5000:
        return f"{what}\n\nThe text is too long for GitHub. AMP has it as the patch of the run."
    return f"{what}\n\n{text}"


def _instead(assignment: Assignment, label: str, what: str, *more: str) -> Outcome:
    """The work ends with something else than what its runs came to, which is shown below."""
    result = _ended(assignment).text
    text = "\n\n".join([what, *more, f"**The result so far**\n\n{result}"])
    return Outcome(text, label, aborted=what)


def _quoted(text: str) -> str:
    """What the foreman says. It does not keep a result from being shown."""
    return as_text(without_credentials(text))


def _fit_to_post(item: WorkItem, outcome: Outcome) -> Outcome:
    if len(outcome.text) > _LONGEST_REVIEW:
        what = "findings are" if item.kind == "pull" else "result is"
        return _nothing(item, f"The {what} too long for GitHub.", "")
    if holds_credential(outcome.text):
        reason = "the text holds something that looks like a credential"
        return _nothing(item, "The result of the run is not shown.", reason)
    return outcome
