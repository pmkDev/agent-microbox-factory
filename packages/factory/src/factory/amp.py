"""AMP's run interface, version 1, as far as the controller needs it.

https://github.com/pmkDev/agent-microbox-platform/blob/main/docs/run-interface.md
"""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from factory.service import RefusedRequestError, Service, ServiceError

LONGEST_TASK = 64 * 1024
# The code of a refusal while AMP starts nothing.
KILLED = "platform_killed"
# It holds the task of every run since AMP's last start.
_LARGEST_LIST = 200 * 1024 * 1024
# About 4 MiB of a log at once, but always a whole entry, which can hold a whole model call.
_LARGEST_LOG = 64 * 1024 * 1024


class UnansweredStartError(ServiceError):
    """The run may have started all the same. Look for it before paying for another."""


@dataclass(frozen=True)
class Check:
    """One check of the repository's `.amp.toml`, as it ran on the patch of a run."""

    name: str
    command: str
    # `passed`, `failed`, `timed_out`, `error`, or a word that a later AMP adds.
    result: str
    exit_code: int | None
    duration_ms: int | None


@dataclass(frozen=True)
class Run:
    # `running`, or any other word when it is over.
    status: str
    error: str
    has_patch: bool
    # Empty when none ran: the repository names none, or the run left no patch.
    checks: tuple[Check, ...] = ()
    # The tokens and their cost, as AMP counts them. An AMP before 2026-12-27 does not say.
    usage: dict[str, Any] | None = None


@dataclass(frozen=True)
class Upstream:
    # What answers the model calls, or None when AMP cannot tell.
    name: str | None
    # A switch away from real Claude is not complete, so it may still answer.
    is_switching: bool


class Amp:
    def __init__(self, url: str) -> None:
        self._service = Service("AMP", url, through_proxy=False)

    def hand_over(self, bundle: Path) -> str:
        """The id under which AMP keeps this commit for one run."""
        announced = self._ask(
            "POST", "/v1/repositories", body={"size_bytes": bundle.stat().st_size}
        )
        repository = announced["repository_id"]
        self._ask("PUT", f"/v1/repositories/{repository}", file=bundle)
        return repository

    def start(self, agent: str, commit: str, repository_id: str, task: str) -> str:
        """Starts a run on the commit that was handed over. The run's id."""
        request = {
            "agent": agent,
            "repository_id": repository_id,
            "base_commit": commit,
            "task": task,
        }
        try:
            return self._ask("POST", "/v1/runs", body=request)["run_id"]
        except RefusedRequestError as error:
            if error.status < 500 or error.code == KILLED:
                raise
            raise UnansweredStartError(str(error)) from error
        except ServiceError as error:
            raise UnansweredStartError(str(error)) from error

    def stop(self, run_id: str) -> None:
        """Ends this run, unless it is over."""
        try:
            self._ask("POST", f"/v1/runs/{run_id}/stop")
        except RefusedRequestError as error:
            if error.code not in ("run_ended", "unknown_run"):
                raise

    def upstream(self) -> Upstream:
        answer = self._ask("GET", "/v1/upstream")
        return Upstream(answer["name"], answer["leaving"] is not None)

    def run_on(self, repository_id: str) -> str | None:
        """The run that got this handed-over repository, or None when there is none."""
        for run in self._ask("GET", "/v1/runs", largest=_LARGEST_LIST):
            if run["repository_id"] == repository_id:
                return run["run_id"]
        return None

    def run(self, run_id: str) -> Run:
        try:
            run = self._ask("GET", f"/v1/runs/{run_id}")
        except RefusedRequestError as error:
            if error.code != "unknown_run":
                raise
            return Run("unknown_run", "AMP no longer knows this run", has_patch=False)
        return Run(
            status=run["status"],
            error=run["error"] or "",
            has_patch=run["outputs"]["patch"] is not None,
            checks=tuple(
                Check(
                    name=check["name"],
                    command=check["command"],
                    result=check["result"],
                    exit_code=check["exit_code"],
                    duration_ms=check["duration_ms"],
                )
                for check in run["checks"]
            ),
            usage=run.get("usage"),
        )

    def patch(self, run_id: str) -> bytes:
        return self._service.ask("GET", f"/v1/runs/{run_id}/outputs/patch")

    def factory_state(self, run_id: str) -> dict[str, Any] | None:
        """What the run ran with. AMP keeps it also of a run that it no longer knows otherwise."""
        try:
            return self._ask("GET", f"/v1/runs/{run_id}/outputs/factory_state")["state"]
        except RefusedRequestError as error:
            if error.code in ("unknown_run", "unknown_output"):
                return None
            raise

    def check_outputs(self, run_id: str) -> dict[str, str]:
        """What each check of this run printed, by its name. Of a long text, the end."""
        lines = self._service.ask("GET", f"/v1/runs/{run_id}/outputs/checks").split(b"\n")
        entries = [json.loads(line) for line in lines if line]
        return {entry["name"]: entry["output"] for entry in entries}

    def log(self, run_id: str, first: int) -> list[Any]:
        """Entries of the run's log from this sequence number on, none when there are no more."""
        path = f"/v1/runs/{run_id}/log?from={first}"
        lines = self._service.ask("GET", path, largest=_LARGEST_LOG).split(b"\n")
        try:
            return [json.loads(line) for line in lines if line]
        except ValueError as error:
            raise ServiceError("AMP answered a log that is not JSON") from error

    def _ask(self, method: str, path: str, **options: Any) -> Any:
        return self._service.ask_json(method, path, **options)
