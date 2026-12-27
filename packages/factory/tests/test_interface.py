"""The controller's read-only interface, on which the page is built (docs/page.md)."""

import http.client
import json
import socket
import stat
from pathlib import Path
from typing import Any

import pytest
from factories import EXAMPLES, SHOP, Start, attempts, leaves, looks_again
from fake_amp import FakeAmp
from fake_github import FakeGitHub

FOREVER = 1_000_000
CHANGE = {"price.py": "price = 2\n"}

type Json = dict[str, Any]


class Interface:
    """Asks at the socket, as the page does."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def ask(self, target: str, method: str = "GET") -> tuple[int, Any]:
        connection = http.client.HTTPConnection("controller", timeout=30)
        connection.sock = socket.socket(socket.AF_UNIX)
        connection.sock.connect(str(self.path))
        connection.request(method, target)
        answer = connection.getresponse()
        content = answer.read()
        connection.close()
        if answer.headers.get_content_type() == "application/json":
            return answer.status, json.loads(content)
        return answer.status, content

    def overview(self) -> Json:
        status, answer = self.ask("/v1/overview")
        assert status == 200, answer
        return answer

    def items(self) -> list[Json]:
        return self.overview()["workItems"] if self.path.exists() else []


@pytest.fixture
def interface(tmp_path: Path) -> Interface:
    folder = tmp_path / "page"
    folder.mkdir()
    return Interface(folder / "controller.sock")


def test_a_review_is_shown_from_its_run_to_its_result(
    github: FakeGitHub, amp: FakeAmp, start: Start, interface: Interface
) -> None:
    finding = {"file": "a", "line": 1, "problem": "p", "consequence": "c", "mustFix": True}
    amp.agent, amp.still_running = leaves(finding), FOREVER
    pull = github.open_pull(CHANGE, title="Raise the <b>price</b>")
    github.label(pull, "ready-for-review", by="colleague")
    with start(EXAMPLES / "review", "--interface", str(interface.path)) as controller:
        controller.wait_until(lambda: any(i["state"] == "running" for i in interface.items()))
        controller.wait_until(lambda: interface.items()[0]["runs"][0]["id"])
        overview = interface.overview()
        next(iter(amp.runs.values())).still_running = 0
        controller.wait_until(lambda: interface.items()[0]["state"] == "done")
        (done,) = interface.items()

    assert (overview["interfaceVersion"], overview["stopped"]) == (1, False)
    assert overview["factories"] == [
        {
            "name": "Example review factory",
            "repositories": ["acme/shop"],
            "limits": {"workItemsAtOnce": 3, "workItemsPerDay": 10, "runsPerWorkItem": 10},
        }
    ]
    (item,) = overview["workItems"]
    assert (item["title"], item["stage"]) == ("Raise the <b>price</b>", "review")
    assert item["url"] == f"{github.url}/acme/shop/pull/1"
    assert (item["releasedBy"], item["durationSeconds"]) == ("colleague", None)
    (run,) = item["runs"]
    assert (run["id"], run["endedAt"]) == (next(iter(amp.runs)), None)

    assert done["findings"] == {"mustFix": 1, "optional": 0}
    assert (done["attempts"], done["reworkRounds"], done["abortReason"]) == (1, 0, None)
    assert done["durationSeconds"] >= 0
    assert done["runs"][0]["status"] == "succeeded"


def test_work_that_was_aborted_says_why(
    github: FakeGitHub, amp: FakeAmp, start: Start, interface: Interface
) -> None:
    amp.status, amp.error = "agent_failed", "it gave up"
    github.open_pull(CHANGE, "ready-for-review")
    with start(EXAMPLES / "review", "--interface", str(interface.path)) as controller:
        controller.wait_until(lambda: any(i["state"] == "aborted" for i in interface.items()))
        (item,) = interface.items()
    assert "it gave up" in item["abortReason"]
    assert item["runs"][0]["error"] == "it gave up"


def test_an_issue_is_shown_without_its_text(
    github: FakeGitHub, amp: FakeAmp, start: Start, interface: Interface
) -> None:
    github.push_main(SHOP)
    amp.agent = attempts()
    text = "A text that only GitHub needs to show."
    issue = github.open_issue("bug", "ready-for-agent", text=text)
    with start(EXAMPLES / "reproduce", "--interface", str(interface.path)) as controller:
        controller.wait_until(lambda: any(i["endedAt"] for i in interface.items()))
        overview = interface.overview()
    (item,) = overview["workItems"]
    assert item["url"] == f"{github.url}/acme/shop/issues/{issue.number}"
    assert [run["stage"] for run in item["runs"]] == ["baseline", "reproduce"]
    assert [proof["holds"] for proof in item["proofs"]] == [True]
    assert text not in json.dumps(overview)


def test_what_waits_for_a_limit_says_which(
    github: FakeGitHub, amp: FakeAmp, start: Start, interface: Interface
) -> None:
    amp.still_running = FOREVER
    github.open_pull(CHANGE, "ready-for-review")
    github.open_pull({"price.py": "price = 3\n"}, "ready-for-review")
    options = "--max-work-items-at-once", "1", "--interface", str(interface.path)
    with start(EXAMPLES / "review", *options) as controller:
        controller.wait_until(lambda: any(i["limitsHit"] for i in interface.items()))
        waiting = next(i for i in interface.items() if i["limitsHit"])
    assert waiting["state"] == "not_started"
    assert waiting["limitsHit"][0]["limit"] == "workItemsAtOnce"


def test_the_log_of_a_run_is_passed_on_while_it_grows(
    github: FakeGitHub, amp: FakeAmp, start: Start, interface: Interface
) -> None:
    amp.still_running = FOREVER
    github.open_pull(CHANGE, "ready-for-review")
    with start(EXAMPLES / "review", "--interface", str(interface.path)) as controller:
        controller.wait_until(lambda: amp.runs and any(i["runs"] for i in interface.items()))
        controller.wait_until(lambda: interface.items()[0]["runs"][0]["id"])
        ((run_id, run),) = amp.runs.items()
        run.log.append({"sequence": 1, "type": "model_message", "text": "<i>one</i>\u2028"})
        first = interface.ask(f"/v1/runs/{run_id}/log?from=1")
        run.log.append({"sequence": 2, "type": "model_message", "text": "two"})
        second = interface.ask(f"/v1/runs/{run_id}/log?from=2")
        nothing = interface.ask(f"/v1/runs/{run_id}/log?from=3")
        amp.runs.clear()
        gone = interface.ask(f"/v1/runs/{run_id}/log?from=3")
    assert first == (200, {"status": "running", "entries": run.log[:1], "gone": False})
    assert second == (200, {"status": "running", "entries": run.log[1:], "gone": False})
    assert nothing == (200, {"status": "running", "entries": [], "gone": False})
    assert gone == (200, {"status": "unknown_run", "entries": [], "gone": True})


def test_it_only_reads_and_only_what_is_the_factorys(
    github: FakeGitHub, amp: FakeAmp, start: Start, interface: Interface
) -> None:
    amp.still_running = FOREVER
    github.open_pull(CHANGE, "ready-for-review")
    with start(EXAMPLES / "review", "--interface", str(interface.path)) as controller:
        controller.wait_until(lambda: any(i["runs"] for i in interface.items()))
        controller.wait_until(lambda: interface.items()[0]["runs"][0]["id"])
        ((run_id, run),) = amp.runs.items()
        # A run that somebody else started in the same AMP.
        amp.runs["20261227T100000Z-foreign"] = run
        looks_again(github, controller, times=1)
        before = len(amp.received)
        for method in ("POST", "PUT", "DELETE", "PATCH"):
            for target in ("/v1/overview", f"/v1/runs/{run_id}/stop", "/v1/kill"):
                assert interface.ask(target, method)[0] == 501
        for target in (
            "/",
            "/v1/kill",
            "/v1/upstream",
            "/v1/runs",
            f"/v1/runs/{run_id}",
            f"/v1/runs/{run_id}/stop",
            f"/v1/runs/{run_id}/log/../stop",
            f"/v1/runs/{run_id}/outputs/patch",
            "/v1/runs/20261227T100000Z-foreign/log",
        ):
            assert interface.ask(target)[0] == 404, target
        for first in ("0", "-1", "x", "1%0d%0aX:1", ""):
            answer = interface.ask(f"/v1/runs/{run_id}/log?from={first}")
            assert answer[0] == (400 if first else 200), first
        overview = json.dumps(interface.overview())
        asked = [line.split(b"\n")[0].decode() for line in amp.received[before:]]
    assert amp.stopped == []
    assert not [line for line in asked if "foreign" in line or "kill" in line or "stop" in line]
    secrets = [*github.key.splitlines()[1:-1], *github.tokens]
    assert not [secret for secret in secrets if secret in overview]
    assert stat.S_IMODE(interface.path.stat().st_mode) == 0o600


def test_callers_that_hang_do_not_hold_up_the_work(
    github: FakeGitHub, amp: FakeAmp, start: Start, interface: Interface
) -> None:
    amp.agent = leaves()
    with start(EXAMPLES / "review", "--interface", str(interface.path)) as controller:
        controller.wait_until(interface.path.exists)
        hanging = [socket.socket(socket.AF_UNIX) for _ in range(40)]
        for one in hanging:
            one.connect(str(interface.path))
            one.sendall(b"GET /v1/over")
        pull = github.open_pull(CHANGE, "ready-for-review")
        controller.wait_until(lambda: pull.reviews)
        for one in hanging:
            one.close()
        controller.wait_until(lambda: is_answered(interface))


def is_answered(interface: Interface) -> bool:
    try:
        return interface.items()[0]["state"] == "done"
    except (OSError, http.client.HTTPException):
        return False  # turned away: it has not seen yet that the others are gone


def test_a_record_that_cannot_be_read_hides_no_other(
    github: FakeGitHub, amp: FakeAmp, start: Start, interface: Interface, state_dir: Path
) -> None:
    amp.agent = leaves()
    github.open_pull(CHANGE, "ready-for-review")
    with start(EXAMPLES / "review", "--interface", str(interface.path)) as controller:
        controller.wait_until(lambda: any(i["endedAt"] for i in interface.items()))
        damaged = state_dir / "records" / "damaged.json"
        damaged.write_text("[]")
        overview = interface.overview()
        damaged.unlink()
    assert len(overview["workItems"]) == 1
    assert overview["unreadableRecords"] == 1


def test_it_says_when_amp_does_not_answer(
    github: FakeGitHub, amp: FakeAmp, start: Start, interface: Interface
) -> None:
    amp.agent = leaves()
    github.open_pull(CHANGE, "ready-for-review")
    with start(EXAMPLES / "review", "--interface", str(interface.path)) as controller:
        controller.wait_until(lambda: any(i["endedAt"] for i in interface.items()))
        run_id = interface.items()[0]["runs"][0]["id"]
        amp.close()
        status, answer = interface.ask(f"/v1/runs/{run_id}/log")
        assert interface.overview()["workItems"]
    assert status == 502
    assert "AMP cannot be reached" in answer["error"]


def test_a_new_start_takes_the_place_of_the_old_socket(start: Start, interface: Interface) -> None:
    for _ in range(2):
        with start(EXAMPLES / "review", "--interface", str(interface.path)) as controller:
            controller.wait_until(lambda: "the page can read" in controller.output())
            assert interface.overview()["workItems"] == []


def test_the_socket_never_brings_the_state_along(start: Start, state_dir: Path) -> None:
    for folder in (state_dir, state_dir / "page", state_dir.parent):
        folder.mkdir(exist_ok=True)
        with start(EXAMPLES / "review", "--interface", str(folder / "page.sock")) as controller:
            assert controller.process.wait(timeout=30) == 1
        assert "apart from the state directory" in controller.output()


def test_the_last_entries_of_a_log_are_not_missed(
    github: FakeGitHub, amp: FakeAmp, start: Start, interface: Interface
) -> None:
    """A caller takes an empty answer with a final status for the end. So what is written before
    AMP tells the final status has to be in the same answer."""
    amp.agent = leaves()
    github.open_pull(CHANGE, "ready-for-review")
    with start(EXAMPLES / "review", "--interface", str(interface.path)) as controller:
        controller.wait_until(lambda: any(i["endedAt"] for i in interface.items()))
        ((run_id, run),) = amp.runs.items()
        last = {"sequence": 1, "type": "model_message", "text": "the last words"}
        amp.asked_for_run = lambda: run.log.append(last)
        answer = interface.ask(f"/v1/runs/{run_id}/log?from=1")
    assert answer == (200, {"status": "succeeded", "entries": [last], "gone": False})


def test_a_fault_is_answered_and_logged(
    github: FakeGitHub, amp: FakeAmp, start: Start, interface: Interface
) -> None:
    amp.agent = leaves()
    github.open_pull(CHANGE, "ready-for-review")
    with start(EXAMPLES / "review", "--interface", str(interface.path)) as controller:
        controller.wait_until(lambda: any(i["endedAt"] for i in interface.items()))
        ((run_id, run),) = amp.runs.items()
        run.checks = [{"output": "an entry without its fields"}]
        status, answer = interface.ask(f"/v1/runs/{run_id}/log")
    assert (status, answer) == (500, {"error": "a fault in the controller, see its log"})
    assert "the page's interface: KeyError" in controller.output()
