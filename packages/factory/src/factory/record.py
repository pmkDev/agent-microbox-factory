"""The evidence record: one file that ties together all that happened to one work item
(docs/evidence-record.md).

It holds facts and hashes, so that an auditor needs neither GitHub nor AMP nor the controller. Each
change is written at once, a run only after the state has it: whatever a crash leaves out is added
when the controller goes on, and nothing is written twice.
"""

import hashlib
import json
import re
from collections.abc import Callable, Generator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, cast

from factory.amp import Check, Run
from factory.cost import NOT_STARTED, Cost, cost_of
from factory.criteria import CriterionState
from factory.findings import without_credentials
from factory.foreign import ForeignSkill
from factory.foreman import Step
from factory.github import Account, Ended, Subject
from factory.plan import SCRIPTED
from factory.proof import Outcome, Proof
from factory.schema import violations
from factory.state import (
    BASELINE,
    FOREMAN,
    Assignment,
    Attempt,
    StateError,
    WorkItem,
    is_there,
    now,
    write_json,
)

SCHEMA_VERSION = 1
_SCHEMA = "record.schema.json"
# Who carries out what the operator started, with the operator's access.
_CONTROLLER = {"kind": "controller", "name": "controller", "role": "operator"}
# `factory stop` is a command on the machine: it knows no account.
_OPERATOR = {"kind": "person", "name": "operator", "role": "operator"}

type Record = dict[str, Any]


@dataclass(frozen=True)
class Outputs:
    """What of a run AMP forgets or deletes later."""

    patch: bytes | None = None
    # Why the patch that the run has is not here.
    no_patch: str | None = None
    # AMP's factory state, or None when AMP has none.
    factory_state: dict[str, Any] | None = None

    @property
    def models(self) -> list[str] | None:
        """The models that answered, by their names, or None when AMP does not know."""
        return self.factory_state["models"]["value"] if self.factory_state else None

    @property
    def model_upstream(self) -> str | None:
        """What answered for them, as in `GET /v1/upstream`, or None when AMP does not know."""
        return self.factory_state["model_upstream"]["value"] if self.factory_state else None


class Records:
    def __init__(self, folder: Path) -> None:
        self._folder = folder
        # The pull requests that can still be merged, with the records that name them, and whether
        # each was closed when it was last looked at.
        self._followed: dict[str, dict[int, dict[Path, bool]]] = {}
        try:
            folder.mkdir(mode=0o700, exist_ok=True)
        except OSError as error:
            raise StateError(f"{folder}: cannot be created: {error.strerror}") from error
        for file in _files(folder):
            self._follow(file, _checked(file))

    # --- What happens to a work item ----------------------------------------------------------

    def released(self, item: WorkItem, subject: Subject, labels: Sequence[str]) -> None:
        """Somebody released it. Its title and text are those that its first run gets."""
        file = self._file(item)
        if is_there(file):
            known = _read(file)
            # What was cleaned when it was written looks different, and stays.
            if known["runs"] or known["workItem"]["title"] == without_credentials(subject.title):
                return
        with self._change(item) as record:
            record["release"]["labels"] = sorted(labels)
            record["workItem"]["title"] = subject.title
            if item.kind == "issue":
                record["workItem"]["text"] = subject.text

    def begins(
        self, item: WorkItem, skills: Sequence[tuple[ForeignSkill, tuple[str, ...]]]
    ) -> None:
        """Work on it begins, with these foreign skills. For each the workers that get it."""
        entries = [
            {
                "folder": skill.folder,
                "source": skill.source.source,
                "commit": skill.source.commit,
                "path": skill.source.path,
                "license": skill.source.license,
                "changedByHand": skill.is_changed,
                "workers": list(workers),
            }
            for skill, workers in skills
        ]
        with self._change(item) as record:
            record["foreignSkills"] = entries

    def waits(self, item: WorkItem, limit: str, allowed: float) -> None:
        """A limit keeps it from starting. Written down once for each limit."""
        file = self._file(item)
        if is_there(file) and any(hit["limit"] == limit for hit in _read(file)["limitsHit"]):
            return
        with self._change(item) as record:
            hit = {"limit": limit, "allowed": allowed, "at": now(), "actor": _CONTROLLER}
            record["limitsHit"].append(hit)

    def run(self, item: WorkItem, attempt: Attempt) -> None:
        """The state knows this run, or this start that may have become one."""
        with self._change(item) as record:
            _run(record, item, attempt)

    def refused(self, item: WorkItem, attempt: Attempt) -> None:
        """AMP refused the start, so that there was no run."""
        with self._change(item) as record:
            record["runs"].remove(_run(record, item, attempt))

    def no_run_came(self, item: WorkItem, attempt: Attempt) -> None:
        """The start got no answer, and AMP knows no run that came of it."""
        with self._change(item) as record:
            _run(record, item, attempt).update(endedAt=now(), status=NOT_STARTED)

    def ended(self, item: WorkItem, attempt: Attempt, run: Run, outputs: Outputs) -> None:
        """A run is over. What is known of its end stays: AMP may have forgotten it since."""
        patch: dict[str, Any] | None = None
        if outputs.patch is not None:
            digest = hashlib.sha256(outputs.patch).hexdigest()
            patch = {"sha256": digest, "bytes": len(outputs.patch), "unknown": None}
        elif outputs.no_patch is not None:
            patch = {"sha256": None, "bytes": None, "unknown": outputs.no_patch}
        with self._change(item) as record:
            entry = _run(record, item, attempt)
            if entry["endedAt"] is not None:
                return
            entry.update(
                endedAt=now(),
                status=run.status,
                error=run.error or None,
                checks=[_check(check) for check in run.checks],
                patch=patch,
                usage=run.usage,
                factoryState=outputs.factory_state,
            )

    def stopped(self, item: WorkItem, at: str) -> None:
        """The operator stopped everything while it had a run."""
        with self._change(item) as record:
            stop = {"at": at, "actor": _OPERATOR}
            if stop not in record["stops"]:
                record["stops"].append(stop)

    def result(self, item: WorkItem, outcome: Outcome) -> None:
        """What came of the work, before GitHub has it."""
        with self._change(item) as record:
            record["abortReason"] = outcome.aborted or None
            others = _others_reviews(record)
            record["reviews"] = others
            if outcome.must_fix is not None:
                own = {
                    "at": None,
                    "actor": _CONTROLLER,
                    "commit": item.commit,
                    "verdict": "commented",
                    "findings": {"mustFix": outcome.must_fix, "optional": outcome.optional},
                }
                record["reviews"] = [own, *others]

    def drafted(self, item: WorkItem, number: int, commit: str) -> None:
        """The factory opened a draft with the fix. It is followed to its end from now on."""
        with self._change(item) as record:
            if record["pullRequest"] is None:
                record["pullRequest"] = {
                    "number": number,
                    "openedWith": commit,
                    "lastCommit": commit,
                    "closedAt": None,
                    "merge": None,
                }

    def reworked(self, item: WorkItem, commit: str) -> None:
        """The draft has another commit of the factory."""
        with self._change(item) as record:
            record["pullRequest"]["lastCommit"] = commit

    def sent_back(self, item: WorkItem, rounds: int) -> None:
        """A review found something that must be fixed. `rounds` counts this one."""
        with self._change(item) as record:
            record["reworkRounds"] = rounds

    def criteria(self, item: WorkItem, states: Sequence[CriterionState]) -> None:
        """Where the acceptance criteria of a ticket stand now."""
        entries = [
            {
                "number": one.criterion.number,
                "text": one.criterion.text,
                "state": one.state,
                "tests": [{"name": name, "failsNow": fails} for name, fails in one.tests],
            }
            for one in states
        ]
        with self._change(item) as record:
            record["criteria"] = entries

    def changed_tests(self, item: WorkItem, changed: Sequence[tuple[str, int]]) -> None:
        """The files with tests that were there and are changed, each with its criterion."""
        with self._change(item) as record:
            record["changedTests"] = [{"file": file, "criterion": one} for file, one in changed]

    def tests_reviewed(self, item: WorkItem, run_id: str, must_fix: int, optional: int) -> None:
        """Another worker compared the tests for a ticket with its criteria."""
        entry = {
            "run": run_id,
            "at": now(),
            "actor": _CONTROLLER,
            "findings": {"mustFix": must_fix, "optional": optional},
        }
        with self._change(item) as record:
            # For a crash see `judged`.
            others = [r for r in record.get("testReviews", []) if r["run"] != run_id]
            record["testReviews"] = [*others, entry]

    def judged(
        self, item: WorkItem, assignment: Assignment, proof: Proof, commit: str = ""
    ) -> None:
        """What the stage in work had to prove, and whether it did. `commit` is what was judged,
        when that is not the one of the work item."""
        entry = {
            "stage": assignment.stage,
            "proof": assignment.stages[assignment.stage].proof,
            "at": now(),
            "actor": _CONTROLLER,
            "commit": commit or item.commit,
            "holds": proof.holds,
            "reason": proof.reason,
            "runs": list(proof.runs),
        }
        with self._change(item) as record:
            # A crash can have kept one that the state never got, and it is judged again.
            same = ("stage", "commit", "runs")
            others = [p for p in record["proofs"] if any(p[key] != entry[key] for key in same)]
            record["proofs"] = [*others, entry]

    def proposed(
        self,
        item: WorkItem,
        assignment: Assignment,
        run_id: str,
        step: Step | None,
        refusal: str | None,
    ) -> None:
        """What the foreman wanted to do next in this run, and why the controller refused it, if it
        did. `step` is None when that cannot be read."""
        entry = {
            "run": run_id,
            "at": now(),
            "actor": _CONTROLLER,
            "after": assignment.stage,
            "allowed": [way.stage for way in assignment.allowed_ways],
            "decision": step.decision if step else None,
            "stage": (step.stage or None) if step else None,
            "reason": step.reason if step else None,
            "refusal": refusal,
        }
        with self._change(item) as record:
            # Older records have none. For a crash see `judged`.
            others = [p for p in record.get("proposals", []) if p["run"] != run_id]
            record["proposals"] = [*others, entry]

    def said(self, item: WorkItem) -> None:
        """GitHub has the result. Without a record there is nothing left to tell about it."""
        if not is_there(self._file(item)):
            return
        with self._change(item) as record:
            record["endedAt"] = record["endedAt"] or now()
            for review in _own_reviews(record):
                review["at"] = review["at"] or record["endedAt"]

    def given_up(self, item: WorkItem, reason: str) -> None:
        """The work ends without a result on GitHub. One that is there already stays."""
        with self._change(item) as record:
            if record["endedAt"] is not None:
                return
            record["endedAt"] = now()
            record["abortReason"] = record["abortReason"] or reason
            record["reviews"] = _others_reviews(record)

    def cost(self, item: WorkItem) -> Cost | None:
        """What its runs cost so far, or None before one of them has ended."""
        file = self._file(item)
        return cost_of(_read(file)["runs"]) if is_there(file) else None

    # --- What becomes of its pull request -------------------------------------------------------

    def followed(self, repository: str) -> dict[int, set[bool]]:
        """The pull requests that can still be merged, and what their records say about whether
        each is closed. One that was made after it was opened again can differ from the others."""
        pulls = self._followed.get(repository.lower(), {})
        return {number: set(files.values()) for number, files in pulls.items()}

    def reopened(self, repository: str, number: int) -> None:
        for file in list(self._followed[repository.lower()][number]):
            with self._change_file(file) as record:
                record["pullRequest"]["closedAt"] = None

    def closed(
        self, repository: str, number: int, ended: Ended, may_write: Callable[[str], bool]
    ) -> None:
        """It was merged or closed. Takes over who reviewed it, too."""
        # The account of an app may have the name of a person, so its right is never looked up.
        reviews = [
            {
                "at": review.at,
                "actor": _actor(
                    review.by,
                    "approver" if review.by.is_person and may_write(review.by.name) else "viewer",
                ),
                "commit": review.commit,
                "verdict": review.verdict,
                "findings": None,
            }
            for review in ended.reviews
        ]
        for file in list(self._followed[repository.lower()][number]):
            with self._change_file(file) as record:
                pull = record["pullRequest"]
                if ended.merge is None and pull["closedAt"] == ended.closed_at:
                    continue  # known, with the rights that the reviewers had then
                pull["closedAt"] = ended.closed_at
                if ended.merge is not None:
                    pull["merge"] = {
                        "at": ended.merge.at,
                        # GitHub let this account merge, whatever it is.
                        "actor": _actor(ended.merge.by, "approver"),
                        "commit": ended.merge.commit,
                        "headCommit": ended.merge.head,
                    }
                record["reviews"] = _own_reviews(record) + reviews

    # --- The files ------------------------------------------------------------------------------

    def _file(self, item: WorkItem) -> Path:
        name = re.sub(r"[^\w.-]", "-", f"{item.repository}-{item.number}")
        return self._folder / f"{name}-{hashlib.sha256(item.key.encode()).hexdigest()[:16]}.json"

    @contextmanager
    def _change(self, item: WorkItem) -> Generator[Record]:
        with self._change_file(self._file(item), item) as record:
            yield record

    @contextmanager
    def _change_file(self, file: Path, item: WorkItem | None = None) -> Generator[Record]:
        record = _new(item) if item is not None and not is_there(file) else _read(file)
        if item is not None and item.commit:
            # An issue gets its commit when its first run is started.
            record["workItem"]["commit"] = item.commit
        if item is not None and item.fingerprint:
            record["fingerprint"] = item.fingerprint
        if item is not None and item.mode:
            record["mode"] = item.mode
        yield record
        _sum_up(record)
        write_json(file, _clean(record))
        self._follow(file, record)

    def _follow(self, file: Path, record: Record) -> None:
        pull = record["pullRequest"]
        if pull is None:
            return
        repository = self._followed.setdefault(record["workItem"]["repository"].lower(), {})
        files = repository.setdefault(pull["number"], {})
        if pull["merge"] is None:
            files[file] = pull["closedAt"] is not None
            return
        files.pop(file, None)
        if not files:
            del repository[pull["number"]]


def export(folder: Path, target: Path) -> int:
    """Copies every record into this folder. How many there are."""
    # Before the first start of the controller there is none.
    if not folder.parent.is_dir():
        raise StateError(f"{folder.parent}: is not a directory")
    records = {file.name: _checked(file) for file in _files(folder)}
    try:
        target.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise StateError(f"{target}: cannot be created: {error.strerror}") from error
    for name, record in records.items():
        write_json(target / name, record)
    return len(records)


def _files(folder: Path) -> list[Path]:
    # Not `glob`: it finds nothing, too, when it could not look.
    try:
        return sorted(file for file in folder.iterdir() if file.suffix == ".json")
    except FileNotFoundError:
        return []
    except OSError as error:
        raise StateError(f"{folder}: cannot be read: {error.strerror}") from error


def _read(file: Path) -> Record:
    try:
        record: Any = json.loads(file.read_text())
    except (OSError, ValueError) as error:
        raise StateError(f"{file}: cannot be read: {error}") from error
    if not isinstance(record, dict) or "schemaVersion" not in record:
        raise StateError(f"{file}: is not an evidence record")
    found = cast("Record", record)
    if found["schemaVersion"] != SCHEMA_VERSION:
        raise StateError(f"{file}: is of another version of the factory")
    return found


def _checked(file: Path) -> Record:
    record = _read(file)
    for place, reason in violations(record, _SCHEMA):
        where = "".join(f"{part}: " for part in place)
        raise StateError(f"{file}: is damaged: {where}{reason}")
    return record


def _new(item: WorkItem) -> Record:
    is_pull = item.kind == "pull"
    return {
        "schemaVersion": SCHEMA_VERSION,
        "factory": item.factory,
        "workItem": {
            "kind": "pull_request" if is_pull else "issue",
            "repository": item.repository,
            "number": item.number,
            "commit": item.commit or None,
            "title": None,
            "text": None,
        },
        "approvalsRequired": 1,
        "release": {
            "id": item.release,
            "at": item.released_at,
            "actor": _releaser(item.released_by),
            "labels": [],
        },
        "foundAt": now(),
        "endedAt": None,
        "abortReason": None,
        "durationSeconds": None,
        "attempts": 0,
        "reworkRounds": 0,
        "cost": None,
        "limitsHit": [],
        "stops": [],
        "runs": [],
        "proofs": [],
        "reviews": [],
        "pullRequest": (
            {"number": item.number, "closedAt": None, "merge": None} if is_pull else None
        ),
    }


def _run(record: Record, item: WorkItem, attempt: Attempt) -> dict[str, Any]:
    """The entry of this run, which is made when there is none."""
    for run in record["runs"]:
        if run["repositoryId"] == attempt.repository_id:
            run["id"] = attempt.run_id
            return run
    version = attempt.controller_version
    record["runs"].append(
        {
            "id": attempt.run_id,
            "repositoryId": attempt.repository_id,
            "actor": _CONTROLLER,
            "stage": attempt.stage or None,
            "worker": attempt.worker,
            "agent": attempt.agent,
            "model": None if attempt.agent == SCRIPTED else item.model,
            "commit": item.commit,
            "startCommit": attempt.start_commit,
            "startedAt": attempt.started_at,
            **({"controllerVersion": version} if version else {}),
            "endedAt": None,
            "status": None,
            "error": None,
            "checks": [],
            "patch": None,
            "usage": None,
            "factoryState": None,
        }
    )
    return record["runs"][-1]


def _own_reviews(record: Record) -> list[dict[str, Any]]:
    return [review for review in record["reviews"] if review["actor"]["kind"] == "controller"]


def _others_reviews(record: Record) -> list[dict[str, Any]]:
    return [review for review in record["reviews"] if review["actor"]["kind"] != "controller"]


def _check(check: Check) -> dict[str, Any]:
    return {
        "name": check.name,
        "command": check.command,
        "result": check.result,
        "exitCode": check.exit_code,
        "durationMs": check.duration_ms,
    }


def _releaser(login: str) -> dict[str, str]:
    # Only the App of the factory releases anything but a person: its own drafts. It works with
    # the operator's access. No login of a person has this ending.
    if login.endswith("[bot]"):
        return {"kind": "app", "name": login, "role": "operator"}
    return {"kind": "person", "name": login, "role": "approver"}


def _actor(account: Account, role: str) -> dict[str, str]:
    kind = "person" if account.is_person else "app"
    return {"kind": kind, "name": account.name, "role": role}


def _sum_up(record: Record) -> None:
    # Neither the checks alone nor a choice of the next step is an attempt at the work.
    record["attempts"] = sum(run["stage"] not in (BASELINE, FOREMAN) for run in record["runs"])
    cost = cost_of(record["runs"])
    record["cost"] = cost.as_json() if cost else None
    if record["endedAt"] is not None:
        found, ended = (datetime.fromisoformat(record[at]) for at in ("foundAt", "endedAt"))
        record["durationSeconds"] = max(0, round((ended - found).total_seconds()))


def _clean(value: Any) -> Any:
    """The same without anything that looks like a credential, wherever it came from."""
    if isinstance(value, str):
        return without_credentials(value)
    if isinstance(value, list):
        return [_clean(one) for one in cast("list[Any]", value)]
    if isinstance(value, dict):
        entries = cast("dict[str, Any]", value)
        return {without_credentials(key): _clean(one) for key, one in entries.items()}
    return value
