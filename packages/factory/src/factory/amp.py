"""AMP's run interface, version 1, as far as the controller needs it.

https://github.com/pmkDev/agent-microbox-platform/blob/main/docs/run-interface.md
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from factory.service import RefusedRequestError, Service, ServiceError

LONGEST_TASK = 64 * 1024
# It holds the task of every run since AMP's last start.
_LARGEST_LIST = 200 * 1024 * 1024


class UnansweredStartError(ServiceError):
    """The run may have started all the same. Look for it before paying for another."""

    def __init__(self, repository_id: str, cause: ServiceError) -> None:
        super().__init__(str(cause))
        self.repository_id = repository_id


@dataclass(frozen=True)
class Run:
    # `running`, or any other word when it is over.
    status: str
    error: str
    has_patch: bool


class Amp:
    def __init__(self, url: str) -> None:
        self._service = Service("AMP", url, through_proxy=False)

    def start(self, agent: str, commit: str, bundle: Path, task: str) -> str:
        """Hands the commit over and starts a run on it. The run's id."""
        announced = self._ask(
            "POST", "/v1/repositories", body={"size_bytes": bundle.stat().st_size}
        )
        repository = announced["repository_id"]
        self._ask("PUT", f"/v1/repositories/{repository}", file=bundle)
        request = {
            "agent": agent,
            "repository_id": repository,
            "base_commit": commit,
            "task": task,
        }
        try:
            return self._ask("POST", "/v1/runs", body=request)["run_id"]
        except RefusedRequestError as error:
            if error.status < 500:
                raise
            raise UnansweredStartError(repository, error) from error
        except ServiceError as error:
            raise UnansweredStartError(repository, error) from error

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
        return Run(run["status"], run["error"] or "", run["outputs"]["patch"] is not None)

    def patch(self, run_id: str) -> str:
        patch = self._service.ask("GET", f"/v1/runs/{run_id}/outputs/patch")
        return patch.decode(errors="replace")

    def models(self, run_id: str) -> list[str] | None:
        """The models that answered in this run, or None when AMP does not know."""
        state = self._ask("GET", f"/v1/runs/{run_id}/outputs/factory_state")["state"]
        return state["models"]["value"]

    def _ask(self, method: str, path: str, **options: Any) -> Any:
        return self._service.ask_json(method, path, **options)
