"""What the page may know: a read-only interface of the controller (docs/page.md).

It speaks HTTP on a Unix socket, so that no network leads to it. It has three operations, all `GET`.
It reads the evidence records from the disk, logs from AMP and numbers from AMP's Prometheus, in
threads of its own: the controller's work neither waits for it nor shares anything with it that
changes.
"""

import json
import os
import re
import socketserver
import stat
import threading
from collections.abc import Callable, Sequence
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import Any, cast
from urllib.parse import parse_qs, quote, urlsplit

from factory.amp import Amp
from factory.cost import cost_of
from factory.limits import Allowed
from factory.monitoring import Monitoring
from factory.plan import Plan
from factory.record import SCHEMA_VERSION
from factory.service import RefusedRequestError, ServiceError
from factory.state import StateError, StopMark, now
from factory.version import controller_version

INTERFACE_VERSION = 1
# Of the work items that have ended or never began, the newest. All that are in work are shown.
_MOST_ITEMS = 200
# More requests at once than this are turned away, so that a page cannot use up the controller.
_MOST_REQUESTS = 16
# How long a caller may take to say what it wants.
_PATIENCE_SECONDS = 10.0
_LOG = re.compile(r"/v1/runs/([\w-]+)/log")

type Json = dict[str, Any]


class _RefusedError(Exception):
    def __init__(self, status: int, reason: str) -> None:
        super().__init__(reason)
        self.status = status


class Interface:
    def __init__(
        self,
        plans: Sequence[Plan],
        allowed: Allowed,
        state_dir: Path,
        records: str,
        github_url: str,
        amp: Amp,
        monitoring: Monitoring,
        say: Callable[[str], None],
    ) -> None:
        self._mode = allowed.mode
        self._factories = [_factory(plan, allowed) for plan in plans]
        self._state_dir = state_dir
        self._stop = StopMark(state_dir)
        self._records = _Records(state_dir / records, github_url)
        self._amp = amp
        self._monitoring = monitoring
        self.say = say

    def serve(self, socket: Path) -> None:
        """Answers at this socket from now on, until the program ends."""
        # Whoever gets the socket's folder would get the state along with it.
        folder, state = socket.parent.resolve(), self._state_dir.resolve()
        if folder.is_relative_to(state) or state.is_relative_to(folder):
            raise StateError(f"{socket}: must have a folder apart from the state directory")
        try:
            if socket.is_socket():  # of a controller that has ended
                socket.unlink()
            server = _Server(str(socket), _handler(self))
        except OSError as error:
            raise StateError(f"{socket}: cannot be made: {error.strerror or error}") from error
        threading.Thread(target=server.serve_forever, name="interface", daemon=True).start()

    def answer(self, target: str) -> Json:
        """Raises `_RefusedError` or `ServiceError`."""
        url = urlsplit(target)
        if url.path == "/v1/overview":
            return self._overview()
        if url.path == "/v1/platform":
            return self._monitoring.state()
        if match := _LOG.fullmatch(url.path):
            first = parse_qs(url.query).get("from", ["1"])[-1]
            if not re.fullmatch(r"[1-9][0-9]{0,8}", first):
                raise _RefusedError(400, "from must be a sequence number")
            return self._log(match[1], int(first))
        raise _RefusedError(404, "no such operation")

    def _overview(self) -> Json:
        items, unreadable = self._records.read()
        in_work = [item for item in items if item["state"] in ("running", "in_work")]
        others = [item for item in items if item["state"] not in ("running", "in_work")]
        shown = [*in_work, *others[:_MOST_ITEMS]]
        return {
            "interfaceVersion": INTERFACE_VERSION,
            "now": now(),
            "stopped": self._stop.is_set,
            # `safe`, `free`, or None when the controller was started without a mode.
            "mode": self._mode,
            "factories": self._factories,
            "workItems": sorted(shown, key=_age, reverse=True),
            "workItemsTotal": len(items),
            "unreadableRecords": unreadable,
        }

    def _log(self, run_id: str, first: int) -> Json:
        # AMP can have runs of other callers. They are none of the page's business.
        if not self._records.has_run(run_id):
            raise _RefusedError(404, "no run of a factory")
        # Asked before the log, as AMP says: when it had ended by then, an empty answer is the end.
        status = self._amp.run(run_id).status
        try:
            entries = self._amp.log(run_id, first)
        except RefusedRequestError as error:
            if error.status not in (404, 410):
                raise
            return {"status": status, "entries": [], "gone": True}
        return {"status": status, "entries": entries, "gone": False}


class _Records:
    """The evidence records in short. A file is read again only when it has changed."""

    def __init__(self, folder: Path, github_url: str) -> None:
        self._folder = folder
        self._github_url = github_url
        self._known: dict[str, tuple[tuple[int, int], Json | None]] = {}
        self._lock = threading.Lock()

    def read(self) -> tuple[list[Json], int]:
        """The work items, the newest first, and how many records cannot be read."""
        with self._lock:
            known = self._known
            self._known = {}
            for file in self._folder.glob("*.json"):
                try:
                    found = file.stat()
                except OSError:
                    continue
                # Each change makes another file.
                version = found.st_ino, found.st_mtime_ns
                before = known.get(file.name)
                if before is None or before[0] != version:
                    before = version, self._item(file)
                self._known[file.name] = before
            items = [item for _, item in self._known.values() if item is not None]
            return sorted(items, key=_age, reverse=True), len(self._known) - len(items)

    def has_run(self, run_id: str) -> bool:
        items, _ = self.read()
        return any(run["id"] == run_id for item in items for run in item["runs"])

    def _item(self, file: Path) -> Json | None:
        try:
            record: Any = json.loads(file.read_text())
            if record["schemaVersion"] != SCHEMA_VERSION:
                return None
            return _in_short(file.stem, record, self._github_url)
        except (OSError, ValueError, KeyError, TypeError):
            return None


def _factory(plan: Plan, allowed: Allowed) -> Json:
    limits = plan.limits.within(allowed.limits)
    return {
        "name": plan.name,
        "fingerprint": plan.fingerprint,
        "controllerVersion": controller_version(),
        "repositories": list(plan.repositories),
        "limits": {
            "workItemsAtOnce": limits.at_once,
            "workItemsPerDay": limits.per_day,
            "runsPerWorkItem": limits.runs,
            "dollarsPerWorkItem": limits.dollars,
            # None for a factory that waits for no such review.
            "correctionRounds": limits.correction_rounds if plan.has_test_review else None,
            "reworkRounds": limits.rework_rounds if plan.awaits_review else None,
        },
    }


def _in_short(name: str, record: Json, github_url: str) -> Json:
    """What the page shows of a record. The text of an issue is not in it."""
    what, runs, pull = record["workItem"], record["runs"], record["pullRequest"]
    place = "issues" if what["kind"] == "issue" else "pull"
    findings = [review["findings"] for review in record["reviews"] if review["findings"]]
    return {
        "id": name,
        "factory": record["factory"],
        # Older records have none, nor a version for each run.
        "fingerprint": record.get("fingerprint"),
        "mode": record.get("mode"),
        "kind": what["kind"],
        "repository": what["repository"],
        "number": what["number"],
        "title": what["title"],
        "commit": what["commit"],
        "url": f"{github_url}/{quote(what['repository'])}/{place}/{what['number']}",
        "state": _state(record),
        "stage": runs[-1]["stage"] if runs else None,
        "releasedBy": record["release"]["actor"]["name"],
        "releasedAt": record["release"]["at"],
        "foundAt": record["foundAt"],
        "endedAt": record["endedAt"],
        "durationSeconds": record["durationSeconds"],
        "attempts": record["attempts"],
        "reworkRounds": record["reworkRounds"],
        # Not from the record's own field, which an older one lacks.
        "cost": _cost(runs),
        "abortReason": record["abortReason"],
        "limitsHit": [_only(hit, "limit", "allowed", "at") for hit in record["limitsHit"]],
        "findings": findings[-1] if findings else None,
        "testReviews": [r["findings"] for r in record.get("testReviews", [])],
        "proofs": [_only(p, "stage", "proof", "holds", "reason") for p in record["proofs"]],
        "mergedAt": pull["merge"]["at"] if pull and pull["merge"] else None,
        "runs": [_run(run) for run in runs],
    }


def _run(run: Json) -> Json:
    fields = "id", "stage", "worker", "agent", "model", "startedAt", "endedAt", "status", "error"
    return {
        **_only(run, *fields),
        "controllerVersion": run.get("controllerVersion"),
        "cost": _cost([run]),
        "checks": [_only(check, "name", "result", "durationMs") for check in run["checks"]],
    }


def _cost(runs: list[Json]) -> Json | None:
    cost = cost_of(runs)
    return cost.as_json() if cost else None


def _state(record: Json) -> str:
    if record["endedAt"] is not None:
        return "done" if record["abortReason"] is None else "aborted"
    if any(run["endedAt"] is None for run in record["runs"]):
        return "running"
    # Without a run it waits, or its release was overtaken: the record does not say which.
    return "in_work" if record["runs"] else "not_started"


def _only(entries: Json, *names: str) -> Json:
    return {name: entries[name] for name in names}


def _age(item: Json) -> tuple[str, str]:
    return item["foundAt"], item["id"]


class _Server(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True
    # How many can wait to be taken, or to be turned away.
    request_queue_size = 64

    def __init__(self, socket: str, handler: type[BaseHTTPRequestHandler]) -> None:
        self._free = threading.BoundedSemaphore(_MOST_REQUESTS)
        super().__init__(socket, handler)

    def server_bind(self) -> None:
        super().server_bind()
        # Nobody can connect before it listens, which comes after this.
        os.chmod(cast("str", self.server_address), stat.S_IRUSR | stat.S_IWUSR)

    def process_request(self, request: Any, client_address: Any) -> None:
        if not self._free.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:  # no thread could be started, so none gives it back
            self._free.release()
            raise

    def process_request_thread(self, request: Any, client_address: Any) -> None:
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._free.release()

    def handle_error(self, request: Any, client_address: Any) -> None:
        """A caller that hangs up is nothing to log."""


def _handler(interface: Interface) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        timeout = _PATIENCE_SECONDS

        def do_GET(self) -> None:
            try:
                status, answer = 200, interface.answer(self.path)
            except _RefusedError as error:
                status, answer = error.status, {"error": str(error)}
            except ServiceError as error:
                status, answer = 502, {"error": str(error)}
            except Exception as error:  # the page gets an answer, and the operator the reason
                interface.say(f"the page's interface: {type(error).__name__}: {error}")
                status, answer = 500, {"error": "a fault in the controller, see its log"}
            content = json.dumps(answer).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)

        def log_message(self, format: str, *args: Any) -> None:
            """What the page asks for is not logged."""

    return Handler
