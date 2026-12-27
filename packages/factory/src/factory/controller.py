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
from factory.findings import as_text, holds_credential, read_findings, shown
from factory.github import GitHub, LinkedIssue, Listed, Subject, TooLargeError
from factory.handover import bundle_commit
from factory.judge import wrong_model
from factory.labels import IN_PROGRESS, RELEASED, STATES
from factory.limits import Allowed
from factory.plan import RULES_FILES, SCRIPTED, Plan, Trigger
from factory.proof import (
    BASELINE_TASK,
    Outcome,
    Proof,
    broken_baseline,
    has_ended,
    judge_reproduction,
)
from factory.record import Outputs, Records
from factory.release import NoRelease, release_of, release_of_draft
from factory.service import AnswerTooLargeError, RefusedRequestError, ServiceError
from factory.state import BASELINE, Assignment, Attempt, Baseline, State, WorkItem, now, today

# GitHub takes 65,536 characters.
_LONGEST_REVIEW = 60_000
_LONGEST_REASON = 1000
# How soon a controller that sleeps sees that it is to stop.
_NAP_SECONDS = 1.0
# An issue that was deleted, or moved to another repository.
_GONE = (301, 307, 308, 404, 410)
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

    def work(self, poll_seconds: float) -> NoReturn:
        for item in self._state.items.values():
            if item.in_work and item.last is not None:  # the record may have missed its last step
                self._records.run(item, item.last)
        while True:
            stopped = self._state.stop.is_set
            if stopped:
                self._wait_for("everything", "stopped by the operator, until `factory resume`")
                self._record_stop()
                stop_runs(self._state, self._amp, self._say)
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
            model=plan.model,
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
        """An issue is worked on once at a time. Its new release waits until the work has ended."""
        return item.kind == "issue" and any(
            (other.factory, other.kind, other.repository, other.number)
            == (item.factory, item.kind, item.repository, item.number)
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
        if self._are_runs_used_up(item, plan.stage):
            return
        wait = self._no_room(plan, item) or self._amp_not_ready()
        if wait is not None:
            self._wait(item, wait)
            return
        self._waiting.pop(item.key, None)
        item.model = plan.model
        if not item.commit:
            item.commit = self._github.newest_commit(item.repository)
        try:
            task = self._task(candidate)
        except TooLargeError:
            self._without_run(item, "GitHub does not give out a patch of this size")
            return
        if task is None:
            return  # it has another commit or base; the next look finds that
        if not task:
            what = (
                "the patch, with its issues and the repository's rules, is"
                if item.kind == "pull"
                else "the issue is"
            )
            self._without_run(item, f"{what} too large for one task")
            return
        if item.kind == "pull":
            self._start(item, plan.stage, plan.worker, plan.agent, task)
            return
        paths = list(plan.test_paths), list(plan.protected_paths)
        item.assignment = Assignment(plan.stage, plan.agent, task, *paths, plan.worker)
        item.day, item.label = today(), IN_PROGRESS
        self._keep(item)
        self._advance(item)

    def _are_runs_used_up(self, item: WorkItem, stage: str) -> bool:
        """Whether this work item may start no run any more. Then it has ended."""
        plan = self._plans.get(item.factory)  # the work of one that is gone goes on
        started = item.runs(stage)
        allowed = (plan.limits if plan else self._allowed.limits).runs
        if started < allowed:
            return False
        self._records.waits(item, "runsPerWorkItem", allowed)
        used = f"{started} runs were started, and none is known to AMP"
        self._without_run(item, f"{used}. The factory allows no more for one work item.")
        return True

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

    def _task(self, candidate: _Candidate) -> str | None:
        """The task. Empty when it is too large, None when the work item is out of date."""
        plan, item, subject = candidate.plan, candidate.item, candidate.subject
        prompt = candidate.trigger.prompt
        if item.kind == "pull":
            patch = self._github.patch(subject)
            if patch is None:
                return None
            issues = self._issues(candidate)
            if issues is None:
                return None
            rules = self._rules(subject)
            return plan.review_task(subject, prompt, patch, issues, rules) or ""
        comments = [
            comment.text
            for comment in self._github.comments(item.kind, item.repository, item.number)
            if comment.by is not None and self._may_write(candidate.listed, comment.by)
        ]
        return plan.issue_task(subject, item.commit, prompt, comments) or ""

    def _issues(self, candidate: _Candidate) -> list[LinkedIssue] | None:
        """What the pull request solves, as it was released: whoever may not write to the
        repository cannot change it afterwards."""
        issues = self._github.linked_issues(candidate.subject)
        if issues is None:
            return None
        gone = "Left out: somebody without write access opened or changed it after the release."

        def is_changed(issue: LinkedIssue) -> bool:
            return any(
                at >= candidate.item.released_at
                and (by is None or not self._may_write(candidate.listed, by))
                for at, by in issue.changes
            )

        return [LinkedIssue(i.number, "", gone) if is_changed(i) else i for i in issues]

    def _rules(self, pull: Subject) -> str:
        """The rules of the repository from the branch that the pull request goes to. Its author
        may have changed them in the pull request."""
        for name in RULES_FILES:
            text = self._github.file(pull.repository, name, pull.base)
            if text is not None:
                return text
        return ""

    def _go_on(self, item: WorkItem, assignment: Assignment) -> None:
        """The next run for an issue in work: the checks alone, then the assignment itself."""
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
        baseline = self._state.baseline(item)
        if baseline and baseline.broken and item.released_at > baseline.ended_at:
            baseline = None  # somebody released it all the same: the checks get another chance
        if baseline and baseline.broken:
            proof = Proof(False, baseline.reason, _known(baseline.run_id))
            aborted = baseline.reason or "The repository's checks do not pass on this commit."
            self._finish(item, Outcome(baseline.broken, aborted=aborted, proof=proof))
            return
        stage, worker, agent, task = (
            (assignment.stage, assignment.worker, assignment.agent, assignment.task)
            if baseline
            else (BASELINE, None, SCRIPTED, BASELINE_TASK)
        )
        if self._are_runs_used_up(item, stage):
            return
        wait = self._amp_not_ready()
        if not baseline and self._state.baseline_goes_on(item.repository, item.commit):
            wait = _Wait("the checks run on its commit for another issue")
        if wait is not None:
            self._wait(item, wait)
            return
        self._waiting.pop(item.key, None)
        self._start(item, stage, worker, agent, task)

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

    def _start(self, item: WorkItem, stage: str, worker: str | None, agent: str, task: str) -> None:
        with tempfile.TemporaryDirectory(prefix="factory-") as scratch:
            url = f"{self._github_url}/{item.repository}.git"
            token = self._github.fetch_token(item.repository)
            # An issue's run starts from what is on the default branch: people let that in.
            trusted = item.kind == "issue"
            bundle = bundle_commit(url, token, item.commit, Path(scratch), configs=trusted)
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
            stage=stage,
            worker=worker,
            agent=agent,
            start_commit=bundle.commit,
            started_at=now(),
        )
        item.day = item.day or today()
        item.attempts.append(attempt)
        self._keep(item)
        self._records.run(item, attempt)
        try:
            attempt.run_id = self._amp.start(agent, bundle.commit, repository_id, task)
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
        self._say(f"{item}: started run {attempt.run_id} ({stage})")

    def _refused(self, item: WorkItem, error: RefusedRequestError) -> None:
        """AMP takes no run. Raises the error when it may take it later."""
        # AMP forgets what was handed over when it restarts; a killed AMP starts nothing.
        if error.status >= 500 or error.code in (KILLED, "unknown_repository"):
            raise error
        self._without_run(item, str(error))

    def _without_run(self, item: WorkItem, reason: str) -> None:
        self._say(f"{item}: no run: {reason}")
        self._finish(item, _nothing(item, "No run was started.", reason))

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
        fitting = _fit_to_post(item, outcome)
        self._records.result(item, fitting)
        item.result = fitting.text
        if item.kind == "issue":
            item.label = fitting.label
        self._keep(item)

    def _end(self, item: WorkItem) -> None:
        item.done, item.result, item.assignment = True, None, None
        self._keep(item)

    def _keep(self, item: WorkItem) -> None:
        self._state.items[item.key] = item
        self._state.save()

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
        if stage == BASELINE:
            return self._judge_baseline(item, run_id, run)
        if item.assignment is None:
            return self._review(item, run, outputs)
        answered = self._answered(item, run, outputs)
        if isinstance(answered, Outcome):
            return answered
        if outputs.no_patch is not None:
            return _nothing(item, "Nothing is known of the run's patch.", outputs.no_patch)
        try:
            printed = self._amp.check_outputs(run_id) if run.checks else {}
        except AnswerTooLargeError:
            return _nothing(item, "What the checks printed is too large to be read.", "")
        assignment = item.assignment
        outcome = judge_reproduction(
            (outputs.patch or b"").decode(errors="replace"),
            run.checks,
            printed,
            assignment.test_paths,
            assignment.protected_paths,
        )
        baseline = self._state.baseline(item)
        runs = _known(baseline.run_id if baseline else None, run_id)
        return replace(
            outcome,
            text=f"{outcome.text}\n\n{answered}",
            proof=replace(outcome.proof, runs=runs) if outcome.proof else None,
        )

    def _judge_baseline(self, item: WorkItem, run_id: str, run: Run) -> Outcome | None:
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
        proof = Proof(False, reason, (run_id,))
        return Outcome(broken, aborted=reason or "", proof=proof)

    def _answered(self, item: WorkItem, run: Run, outputs: Outputs) -> str | Outcome:
        """Which model answered, for people; or why nothing that it left in this run is used."""
        if run.status != "succeeded":
            return _nothing(item, f"The run ended as `{_word(run.status)}`.", run.error)
        models, upstream = outputs.models, outputs.model_upstream
        if wrong := wrong_model(models, upstream, item.model, mock_model=self._allowed.mock_model):
            return _nothing(item, *wrong)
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

    # --- Saying it on GitHub --------------------------------------------------------------------

    def _is_said(self, item: WorkItem) -> bool:
        mark = _mark(item.key)
        if item.kind == "pull":
            return self._github.has_reviewed(item.repository, item.number, item.commit, mark)
        return self._github.has_commented(item.kind, item.repository, item.number, mark)

    def _post(self, item: WorkItem) -> None:
        run = f", run `{item.last.run_id}`" if item.last and item.last.run_id else ""
        what = "Review by the factory" if item.kind == "pull" else "The factory's run"
        text = (
            f"{_mark(item.key)}\n## {what}\n\n{item.result}\n\n"
            f"_Commit {item.commit}{run}. Written by an agent: advice, not an approval._\n"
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
    return f"<!-- agent-microbox-factory {hashlib.sha256(key.encode()).hexdigest()} -->"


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


def _fit_to_post(item: WorkItem, outcome: Outcome) -> Outcome:
    """What was proven is so, also when the text about it is not shown."""
    if len(outcome.text) > _LONGEST_REVIEW:
        what = "findings are" if item.kind == "pull" else "result is"
        fitting = _nothing(item, f"The {what} too long for GitHub.", "")
        return replace(fitting, proof=outcome.proof)
    if holds_credential(outcome.text):
        reason = "the text holds something that looks like a credential"
        fitting = _nothing(item, "The result of the run is not shown.", reason)
        return replace(fitting, proof=outcome.proof)
    return outcome
