"""An AMP that answers as its run interface, version 1, says, without a box.

https://github.com/pmkDev/agent-microbox-platform/blob/main/docs/run-interface.md

The agent of a run is a function of the test: it gets the start commit's files and the task. What
it changed becomes the run's patch, made by git as AMP makes it. The agent `scripted` runs its task
as a program, and the checks of the start commit's `.amp.toml` run on the patch. All of that happens
on this machine.
"""

import json
import re
import subprocess
import tempfile
import threading
import time
import tomllib
from collections.abc import Callable
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from fake_github import git

Agent = Callable[[Path, str], None]
# The agent definitions, and the models that answer them.
_MODELS = {
    "claude-judging": ["claude-opus-5-6"],
    "claude-implementing": ["claude-sonnet-5-6"],
    "scripted": list[str](),
}
_FIELDS = {"agent", "repository_id", "base_commit", "task"}


@dataclass
class Run:
    request: dict[str, Any]
    patch: str
    checks: list[dict[str, Any]]
    # How often its status is still asked for before it has ended.
    still_running: int
    status: str
    error: str | None
    models: dict[str, Any]
    upstream: dict[str, Any]
    usage: dict[str, Any] | None
    # The entries of its run log. A test adds them.
    log: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])


@dataclass
class FakeAmp:
    agent: Agent = lambda _folder, _task: None
    still_running: int = 1
    status: str = "succeeded"
    error: str | None = None
    # None: the one of the run's agent definition.
    models: dict[str, Any] | None = None
    # What the checks of the agents with a model came to, instead of what they did.
    checks: list[dict[str, Any]] | None = None
    # What each run used. An older AMP does not say that.
    usage: dict[str, Any] | None = None
    # A test puts in here the status and code that the start of a run is refused with.
    refusal: tuple[int, str] | None = None
    # What answers the model calls, as `GET /v1/upstream` says.
    upstream_status: int = 200
    upstream: dict[str, Any] = field(default_factory=lambda: {"name": "anthropic", "leaving": None})
    # The largest bundle it takes.
    largest: int = 100 * 1024 * 1024
    # The next starts end in an error, and no run comes of them.
    faults_before_start: int = 0
    # It has deleted the large outputs, between the answer about a run and the one about its patch.
    patches_removed: bool = False
    # What happens when somebody asks for a run, before the answer.
    asked_for_run: Callable[[], None] = lambda: None
    # What happens once a run is started, before the caller is told its id.
    started_run: Callable[[], None] = lambda: None
    # Each run that somebody asked to stop, whatever came of it.
    asked_to_stop: list[str] = field(default_factory=list[str])
    # It does not stop a run, and takes this many seconds to say so.
    cannot_stop_after: float | None = None
    stopped: list[str] = field(default_factory=list[str])
    # The next run starts, but this often the caller gets an error instead of its id or of the list.
    faults_after_start: int = 0
    agents: tuple[str, ...] = tuple(_MODELS)
    # What a check came to, by its name, instead of what its command does.
    results: dict[str, str] = field(default_factory=dict[str, str])
    # The patch of the agents with a model, instead of what they did.
    patch: str | None = None
    # How the runs of the agent `scripted` end. `status` is for all others.
    scripted_status: str = "succeeded"
    runs: dict[str, Run] = field(default_factory=dict[str, Run])
    received: list[bytes] = field(default_factory=list[bytes])
    # How many repositories it was told of. It gives out no id twice.
    announced: int = 0
    bundles: dict[str, bytes | None] = field(default_factory=dict[str, bytes | None])

    def __post_init__(self) -> None:
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        threading.Thread(target=self._server.serve_forever, args=(0.01,), daemon=True).start()
        self.url = f"http://127.0.0.1:{self._server.server_address[1]}"

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()

    def tasks(self) -> list[str]:
        """What the agents with a model were told."""
        return [run.request["task"] for run in self.by_agents()]

    def by_agents(self) -> list[Run]:
        return [run for run in self.runs.values() if run.request["agent"] != "scripted"]

    def _answer(self, method: str, path: str, body: bytes) -> tuple[int, Any]:
        if (method, path) == ("POST", "/v1/repositories"):
            if json.loads(body)["size_bytes"] > self.largest:
                return 413, {"error": "the bundle is too large", "code": "repository_too_large"}
            self.announced += 1
            name = f"repository-{self.announced}"
            self.bundles[name] = None
            return 201, {"repository_id": name}
        if match := re.fullmatch(r"PUT /v1/repositories/([\w-]+)", f"{method} {path}"):
            self.bundles[match[1]] = body
            header = re.match(rb"# v2 git bundle\n([0-9a-f]{40}) refs/amp/base\n\nPACK", body)
            if not header:
                return 422, {"error": "not a bundle of one commit", "code": "invalid_repository"}
            return 200, {"repository_id": match[1], "base_commit": header[1].decode()}
        if (method, path) == ("GET", "/v1/upstream"):
            return self.upstream_status, self.upstream
        if match := re.fullmatch(r"POST /v1/runs/([\w-]+)/stop", f"{method} {path}"):
            run = self.runs.get(match[1])
            if run is None:
                return 404, {"error": "no such run", "code": "unknown_run"}
            if run.still_running <= 0:
                return 409, {"error": "it has ended", "code": "run_ended"}
            self.asked_to_stop.append(match[1])
            if self.cannot_stop_after is not None:
                time.sleep(self.cannot_stop_after)
                return 500, {"error": "a fault in the service", "code": "service_error"}
            self.stopped.append(match[1])
            run.still_running, run.status = 0, "stopped"
            return 202, {"run_id": match[1], "status": "running"}
        if (method, path) == ("POST", "/v1/runs"):
            return self._start(json.loads(body))
        if (method, path) == ("GET", "/v1/runs"):
            if self.faults_after_start:
                return self._fault()
            return 200, [
                {"run_id": name, "repository_id": run.request["repository_id"]}
                for name, run in self.runs.items()
            ]
        if match := re.fullmatch(r"GET /v1/runs/([\w-]+)/log\?from=(\d+)", f"{method} {path}"):
            if match[1] not in self.runs:
                return 404, {"error": "no such run", "code": "unknown_run"}
            entries = [e for e in self.runs[match[1]].log if e["sequence"] >= int(match[2])]
            return 200, "".join(f"{json.dumps(e, ensure_ascii=False)}\n" for e in entries)
        if match := re.fullmatch(r"GET /v1/runs/([\w-]+)(?:/outputs/(\w+))?", f"{method} {path}"):
            run = self.runs.get(match[1])
            if run is None:
                return 404, {"error": "no such run", "code": "unknown_run"}
            if match[2] is None:
                self.asked_for_run()
                return self._run(match[1], run)
            return self._output(run, match[2])
        return 404, {"error": "no such operation", "code": "unknown_operation"}

    def _start(self, request: dict[str, Any]) -> tuple[int, Any]:
        if self.refusal:
            return self.refusal[0], {"error": "refused by the test", "code": self.refusal[1]}
        if set(request) != _FIELDS or len(request["task"].encode()) > 64 * 1024:
            return 422, {"error": "a field is wrong", "code": "invalid_request"}
        if request["agent"] not in self.agents:
            return 422, {"error": f"unknown agent {request['agent']!r}", "code": "invalid_request"}
        bundle = self.bundles.pop(request["repository_id"], None)
        if bundle is None:
            return 404, {"error": "no such repository", "code": "unknown_repository"}
        if f"{request['base_commit']} refs/amp/base\n".encode() not in bundle[:200]:
            return 422, {"error": "not the commit handed over", "code": "invalid_request"}
        if self.faults_before_start:
            self.faults_before_start -= 1
            return 500, {"error": "a fault in the service", "code": "service_error"}
        run_id = f"20261227T100000Z-{len(self.runs):016x}"
        is_scripted = request["agent"] == "scripted"
        patch, checks = self._work(bundle, request, _run_script if is_scripted else self.agent)
        if self.patch is not None and not is_scripted:
            patch = self.patch
        if self.checks is not None and not is_scripted:
            checks = self.checks
        status = self.scripted_status if is_scripted else self.status
        models = self.models or {"value": _MODELS[request["agent"]]}
        self.runs[run_id] = Run(
            request,
            patch,
            checks,
            self.still_running,
            status,
            self.error,
            models,
            self.upstream,
            self.usage,
        )
        self.started_run()
        if self.faults_after_start:
            return self._fault()
        return 202, {"run_id": run_id, "status": "running"}

    def _fault(self) -> tuple[int, Any]:
        self.faults_after_start -= 1
        return 500, {"error": "a fault in the service", "code": "service_error"}

    def _work(
        self, bundle: bytes, request: dict[str, Any], agent: Agent
    ) -> tuple[str, list[dict[str, Any]]]:
        """The patch, and what the checks came to on it."""
        commit = request["base_commit"]
        with tempfile.TemporaryDirectory() as scratch:
            folder = Path(scratch) / "workspace"
            folder.mkdir()
            (Path(scratch) / "start.bundle").write_bytes(bundle)
            git(folder, "init", "--quiet")
            # The commit's parents are missing in the bundle, as AMP asks for.
            (folder / ".git/shallow").write_text(f"{commit}\n")
            git(folder, "fetch", "--quiet", "../start.bundle", "refs/amp/base")
            git(folder, "checkout", "--quiet", "FETCH_HEAD")
            config = folder / ".amp.toml"
            checks: dict[str, str] = {}
            if config.is_file():
                checks = tomllib.loads(config.read_text()).get("checks", {})
            agent(folder, request["task"])
            git(folder, "add", "--all")
            patch = git(folder, "diff", "--binary", "--cached", "FETCH_HEAD")
            return patch, [self._check(folder, *c) for c in checks.items()] if patch else []

    def _check(self, folder: Path, name: str, command: str) -> dict[str, Any]:
        done = subprocess.run(  # noqa: S602 - a check is a shell command
            command, shell=True, cwd=folder, capture_output=True, text=True, check=False
        )
        return {
            "name": name,
            "command": command,
            "result": self.results.get(name, "failed" if done.returncode else "passed"),
            "exit_code": done.returncode,
            "duration_ms": 1,
            "error": None,
            "output": done.stdout + done.stderr,
        }

    def _run(self, run_id: str, run: Run) -> tuple[int, Any]:
        running = run.still_running > 0
        run.still_running -= 1
        kept = not running and run.patch and run.status == "succeeded"
        return 200, {
            "run_id": run_id,
            "status": "running" if running else run.status,
            "error": None if running else run.error,
            "checks": []
            if running
            else [{k: v for k, v in check.items() if k != "output"} for check in run.checks],
            "outputs": {"patch": "somewhere" if kept else None},
            **({} if self.usage is None else {"usage": None if running else run.usage}),
        }

    def _output(self, run: Run, name: str) -> tuple[int, Any]:
        if name == "patch" and self.patches_removed:
            return 410, {"error": "the patch was removed", "code": "output_removed"}
        if name == "patch" and run.patch:
            return 200, run.patch
        if name == "checks" and run.checks:
            return 200, "".join(f"{json.dumps(check)}\n" for check in run.checks)
        if name == "factory_state":
            # AMP names it only when it saw the same one at the start and at the end.
            upstream = run.upstream["name"] if run.upstream == self.upstream else None
            return 200, {
                "schema_version": 1,
                "state": {"models": run.models, "model_upstream": {"value": upstream}},
            }
        return 404, {"error": "no such output", "code": "unknown_output"}

    def _handler(self) -> type[BaseHTTPRequestHandler]:
        amp = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:
                pass

            def _serve(self) -> None:
                body = self.rfile.read(int(self.headers.get("content-length", 0)))
                amp.received.append(f"{self.command} {self.path}\n{self.headers}".encode() + body)
                if self.command == "POST" and self.headers["content-type"] not in (
                    # A POST without a body needs none.
                    ("application/json",) if body else (None,)
                ):
                    status, answer = 415, {"error": "no", "code": "wrong_content_type"}
                else:
                    status, answer = amp._answer(self.command, self.path, body)
                text = answer if isinstance(answer, str) else json.dumps(answer)
                data = text.encode(errors="surrogateescape")
                self.send_response(status)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            do_GET = do_POST = do_PUT = _serve

        return Handler


def _run_script(folder: Path, task: str) -> None:
    subprocess.run(["/bin/sh", "-c", task], cwd=folder, check=True)
