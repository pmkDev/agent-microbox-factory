"""The controller: finds work on GitHub, has it done by AMP and says on GitHub what came of it.

GitHub is asked again and again, nothing calls the controller. Which commit has been dealt with is
on GitHub too: it has a review by the App. So a review also says when there are no findings to show.
"""

import re
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import NoReturn

from factory.amp import Amp, Run
from factory.findings import NoFindingsError, as_text, holds_credential, read_findings, shown
from factory.github import GitHub, PullRequest, TooLargeError
from factory.handover import bundle_commit
from factory.plan import Plan
from factory.service import RefusedRequestError, ServiceError


@dataclass
class _WorkItem:
    pull: PullRequest
    run_id: str = ""
    # The text to post, once it is known. It is kept until GitHub has it: a second run costs money.
    review: str = ""


class Controller:
    def __init__(
        self, plan: Plan, github: GitHub, github_url: str, amp: Amp, say: Callable[[str], None]
    ) -> None:
        self._plan = plan
        self._github = github
        self._github_url = github_url
        self._amp = amp
        self._say = say
        self._in_work: dict[tuple[str, int, str], _WorkItem] = {}
        # GitHub's list of reviews may not show a new one at once.
        self._done: set[tuple[str, int, str]] = set()

    def work(self, poll_seconds: float) -> NoReturn:
        while True:
            self._look()
            time.sleep(poll_seconds)

    def _look(self) -> None:
        for key, item in list(self._in_work.items()):
            try:
                if self._advance(item):
                    del self._in_work[key]
                    self._done.add(key)
            except ServiceError as error:
                self._say(f"{item.pull}: {error}; trying again")
        for repository in self._plan.repositories:
            try:
                pulls = self._github.open_pull_requests(repository)
            except ServiceError as error:
                self._say(f"{repository}: {error}; trying again")
                continue
            for pull in pulls:
                try:
                    self._consider(pull)
                except ServiceError as error:
                    self._say(f"{pull}: {error}; trying again")

    def _consider(self, pull: PullRequest) -> None:
        key = (pull.repository, pull.number, pull.commit)
        prompt = self._plan.prompt_for(pull)
        if prompt is None or key in self._in_work or key in self._done:
            return
        if self._github.is_reviewed(pull):
            self._done.add(key)
            return
        item = self._start(pull, prompt)
        if item is not None:
            self._in_work[key] = item

    def _start(self, pull: PullRequest, prompt: str) -> _WorkItem | None:
        try:
            patch = self._github.patch(pull)
        except TooLargeError:
            return self._without_run(pull, "GitHub does not give out a patch of this size")
        if patch is None:
            return None  # there is a newer commit; the next look finds it
        task = self._plan.task(pull, prompt, patch)
        if task is None:
            return self._without_run(pull, "the patch is too large for one task")
        try:
            with tempfile.TemporaryDirectory(prefix="factory-") as scratch:
                url = f"{self._github_url}/{pull.repository}.git"
                token = self._github.token(pull.repository)
                bundle = bundle_commit(url, token, pull.commit, Path(scratch))
                run_id = self._amp.start(self._plan.agent, pull.commit, bundle, task)
        except RefusedRequestError as error:
            # AMP forgets what was handed over when it restarts, and a killed AMP answers 503.
            if error.status >= 500 or error.code == "unknown_repository":
                raise
            return self._without_run(pull, str(error))
        self._say(f"{pull}: started run {run_id}")
        return _WorkItem(pull, run_id=run_id)

    def _without_run(self, pull: PullRequest, reason: str) -> _WorkItem:
        self._say(f"{pull}: no run: {reason}")
        return _WorkItem(pull, review=_no_review("No run was started.", reason))

    def _advance(self, item: _WorkItem) -> bool:
        """Whether nothing is left to do."""
        if not item.review:
            run = self._amp.run(item.run_id)
            if run.status == "running":
                return False
            self._say(f"{item.pull}: run {item.run_id} ended as {run.status}")
            item.review = _safe(self._result(item.run_id, run))
        if self._github.is_reviewed(item.pull):
            return True  # posted before, without an answer that reached the controller
        try:
            self._github.comment(item.pull, _framed(item))
        except RefusedRequestError as error:
            if error.status not in (404, 422):
                raise
            self._say(f"{item.pull}: {error}; the review is given up")
        else:
            self._say(f"{item.pull}: review posted")
        return True

    def _result(self, run_id: str, run: Run) -> str:
        if run.status != "succeeded":
            return _no_review(f"The run ended as `{_word(run.status)}`.", run.error)
        models = self._amp.models(run_id)
        others = [model for model in models or [] if not _is(model, self._plan.model)]
        if others:
            reason = f"{', '.join(others)} answered instead of {self._plan.model}"
            return _no_review("Another model answered than the factory names.", reason)
        if not run.has_patch:
            return _no_review("The run left no findings.", "it changed no file")
        try:
            return shown(read_findings(self._amp.patch(run_id)))
        except NoFindingsError as error:
            return _no_review("The run left no findings.", str(error))


def _is(answered: str, named: str) -> bool:
    """An answer may carry the model's name with the date of its release."""
    return re.fullmatch(rf"{re.escape(named)}(-\d{{8}})?", answered) is not None


def _word(text: str) -> str:
    return re.sub(r"\W", "", text)


def _no_review(what: str, reason: str) -> str:
    return f"This commit was not reviewed. {what}" + (f"\n\n{as_text(reason)}" if reason else "")


def _safe(review: str) -> str:
    if holds_credential(review):
        reason = "the text holds something that looks like a credential"
        return _no_review("The result of the run is not shown.", reason)
    return review


def _framed(item: _WorkItem) -> str:
    run = f", run `{item.run_id}`" if item.run_id else ""
    return (
        f"## Review by the factory\n\n{item.review}\n\n"
        f"_Commit {item.pull.commit}{run}. Written by an agent: advice, not an approval._\n"
    )
