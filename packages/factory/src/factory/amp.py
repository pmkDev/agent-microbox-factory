"""AMP's run interface, version 1, as far as the controller needs it.

https://github.com/pmkDev/agent-microbox-platform/blob/main/docs/run-interface.md
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from factory.service import RefusedRequestError, Service, ServiceError

LONGEST_TASK = 64 * 1024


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
        except ServiceError as error:
            if isinstance(error, RefusedRequestError) and error.status < 500:
                raise
            # It may have started without an answer that says so, and a second run costs money.
            for run in self._ask("GET", "/v1/runs"):
                if run["repository_id"] == repository:
                    return run["run_id"]
            raise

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
