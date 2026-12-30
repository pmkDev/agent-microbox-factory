"""The evidence record of a work item, as an auditor gets it (docs/evidence-record.md)."""

import hashlib
import json
import signal
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from controller_program import ControllerProgram
from factories import EXAMPLES, SHOP, Start, attempts, leaves, looks_again, review_factory
from factory.schema import violations
from fake_amp import FakeAmp
from fake_github import FakeGitHub, Request
from program import factory

FOREVER = 1_000_000
CHANGE = {"price.py": "price = 2\n"}
FINDING = {
    "file": "price.py",
    "line": 1,
    "problem": "It is 2.",
    "consequence": "Nobody buys.",
    "mustFix": True,
}
CONTROLLER = {"kind": "controller", "name": "controller", "role": "operator"}

REPRODUCE = EXAMPLES / "reproduce"
RELEASE = "bug", "ready-for-factory"

type Record = dict[str, Any]
type Export = Callable[[], list[Record]]


def person(name: str, role: str = "approver") -> dict[str, str]:
    return {"kind": "person", "name": name, "role": role}


@pytest.fixture
def export(state_dir: Path, tmp_path: Path) -> Export:
    """The records that `factory export` gives, the oldest release first."""

    def export() -> list[Record]:
        target = tmp_path / "audit" / "records"
        done = factory("export", str(target), "--state-dir", str(state_dir))
        assert done.returncode == 0, done.stderr
        records = [json.loads(file.read_text()) for file in target.iterdir()]
        assert f"{len(records)} records" in done.stderr
        for record in records:
            assert list(violations(record, "record.schema.json")) == []
        return sorted(records, key=lambda record: record["release"]["at"])

    return export


def until(controller: ControllerProgram, export: Export, holds: Callable[[Record], object]) -> None:
    """Waits until this holds for the oldest record."""
    controller.wait_until(lambda: (records := export()) and holds(records[0]))


# --- From the release to the merge ------------------------------------------------------------


def test_a_record_follows_a_pull_request_from_its_release_to_its_merge(
    github: FakeGitHub, amp: FakeAmp, start: Start, export: Export
) -> None:
    amp.agent = leaves(FINDING, {**FINDING, "mustFix": False}, {**FINDING, "mustFix": False})
    amp.checks = [
        {
            "name": "tests",
            "command": "pytest",
            "result": "failed",
            "exit_code": 1,
            "duration_ms": 1200,
            "error": None,
        }
    ]
    amp.usage = {"models": [], "cost_usd": 0.12, "free_of_charge": False}
    pull = github.open_pull(CHANGE, title="Raise the price")
    github.label(pull, "ready-for-review", by="colleague")
    with start() as controller:
        controller.wait_until(lambda: pull.reviews)
        until(controller, export, lambda record: record["endedAt"])
        github.review(pull, "APPROVED", by="colleague")
        github.review(pull, "APPROVED", by="helper")
        github.review(pull, "COMMENTED", by="maintainer", kind="Bot")
        merged = github.merge(pull, by="maintainer")
        until(controller, export, lambda record: record["pullRequest"]["merge"])
    (record,) = export()

    assert record["schemaVersion"] == 1
    assert record["factory"] == "Example review factory"
    assert record["workItem"] == {
        "kind": "pull_request",
        "repository": "acme/shop",
        "number": 1,
        "commit": pull.head,
        "title": "Raise the price",
        "text": None,
    }
    assert record["release"] == {
        "id": "LE_1_0",
        "at": pull.labelled[0]["createdAt"],
        "actor": person("colleague"),
        "labels": ["ready-for-review"],
    }
    assert record["approvalsRequired"] == 1
    assert (record["attempts"], record["reworkRounds"], record["abortReason"]) == (1, 0, None)
    assert record["foundAt"] <= record["endedAt"]
    assert 0 <= record["durationSeconds"] < 60

    (run,) = record["runs"]
    ((run_id, seen),) = amp.runs.items()
    assert run["id"] == run_id
    assert run["actor"] == CONTROLLER
    assert (run["stage"], run["worker"], run["agent"]) == ("review", "reviewer", "claude-judging")
    assert (run["commit"], run["status"], run["error"]) == (pull.head, "succeeded", None)
    assert run["startCommit"] == seen.request["base_commit"]
    assert run["startedAt"] <= run["endedAt"] <= record["endedAt"]
    assert run["patch"] == {
        "sha256": hashlib.sha256(seen.patch.encode()).hexdigest(),
        "bytes": len(seen.patch.encode()),
        "unknown": None,
    }
    assert [(c["name"], c["result"], c["exitCode"]) for c in run["checks"]] == [
        ("tests", "failed", 1)
    ]
    assert run["usage"]["cost_usd"] == 0.12
    assert run["factoryState"]["models"] == {"value": ["claude-opus-5-6"]}

    own, *others = record["reviews"]
    assert (own["actor"], own["commit"], own["verdict"]) == (CONTROLLER, pull.head, "commented")
    assert own["findings"] == {"mustFix": 1, "optional": 2}
    assert [(r["actor"], r["verdict"]) for r in others] == [
        (person("colleague"), "approved"),
        (person("helper", "viewer"), "approved"),
        ({"kind": "app", "name": "maintainer", "role": "viewer"}, "commented"),
    ]
    assert record["pullRequest"] == {
        "number": 1,
        "closedAt": pull.closed_at,
        "merge": {
            "at": pull.closed_at,
            "actor": person("maintainer"),
            "commit": merged,
            "headCommit": pull.head,
        },
    }


def test_a_record_names_the_commit_that_a_run_really_started_from(
    github: FakeGitHub, amp: FakeAmp, start: Start, export: Export
) -> None:
    """AMP gets a pull request without its `.amp.toml`, which is a commit of its own."""
    amp.agent = leaves(FINDING)
    pull = github.open_pull({**CHANGE, ".amp.toml": "lockfiles = []\n"}, "ready-for-review")
    with start() as controller:
        until(controller, export, lambda record: record["endedAt"])
    (record,) = export()
    (run,) = record["runs"]
    (seen,) = amp.runs.values()
    assert record["workItem"]["commit"] == run["commit"] == pull.head
    assert run["startCommit"] == seen.request["base_commit"] != pull.head


def test_a_record_holds_the_text_of_an_issue_as_it_was_released(
    github: FakeGitHub, amp: FakeAmp, start: Start, export: Export
) -> None:
    github.push_main(SHOP)
    amp.agent = attempts()
    issue = github.open_issue(*RELEASE, title="Wrong price", text="It is 1, not 2.")
    with start(REPRODUCE) as controller:
        controller.wait_until(lambda: amp.runs)
        github.edit(issue, title="Never mind", text="Something else")
        until(controller, export, lambda record: record["endedAt"])
    (record,) = export()
    item = record["workItem"]
    assert (item["kind"], item["title"], item["text"]) == (
        "issue",
        "Wrong price",
        "It is 1, not 2.",
    )
    assert item["commit"] == github.main
    assert record["pullRequest"] is None
    assert record["release"]["labels"] == ["bug", "ready-for-factory"]
    assert record["abortReason"] is None
    # The checks alone are a run too, but no attempt at the work.
    baseline, work = record["runs"]
    assert (baseline["stage"], baseline["worker"]) == ("baseline", None)
    assert (baseline["agent"], baseline["model"]) == ("scripted", None)
    assert (work["stage"], work["worker"]) == ("reproduce", "implementer")
    assert (work["agent"], work["model"]) == ("claude-implementing", "claude-sonnet-5-6")
    assert [check["result"] for check in work["checks"]] == ["passed", "failed"]
    assert work["patch"]["sha256"]
    assert record["attempts"] == 1


# --- Proofs -----------------------------------------------------------------------------------


def proof_of(record: Record) -> tuple[bool, str | None, list[str]]:
    (proof,) = record["proofs"]
    assert (proof["stage"], proof["proof"], proof["actor"]) == (
        "reproduce",
        "reproduced",
        CONTROLLER,
    )
    assert proof["commit"] == record["workItem"]["commit"]
    assert proof["at"] <= record["endedAt"]
    return proof["holds"], proof["reason"], proof["runs"]


def test_a_proof_names_the_runs_it_rests_on_also_the_one_of_another_work_item(
    github: FakeGitHub, amp: FakeAmp, start: Start, export: Export
) -> None:
    github.push_main(SHOP)
    amp.agent = attempts()
    for _ in range(2):
        github.open_issue(*RELEASE)
    with start(REPRODUCE) as controller:
        controller.wait_until(
            lambda: len(records := export()) == 2 and all(r["endedAt"] for r in records)
        )
    first, second = sorted(export(), key=lambda record: -len(record["runs"]))
    baseline, work = (run["id"] for run in first["runs"])
    assert proof_of(first) == (True, None, [baseline, work])
    (other,) = second["runs"]
    assert proof_of(second) == (True, None, [baseline, other["id"]])


def test_a_check_that_is_red_already_is_why_nothing_is_proven(
    github: FakeGitHub, amp: FakeAmp, start: Start, export: Export
) -> None:
    github.push_main(SHOP)
    amp.results = {"tests": "failed"}
    for _ in range(2):
        github.open_issue(*RELEASE)
    with start(REPRODUCE) as controller:
        controller.wait_until(
            lambda: len(records := export()) == 2 and all(r["endedAt"] for r in records)
        )
    (baseline,) = amp.runs
    for record in export():
        holds, reason, runs = proof_of(record)
        assert (holds, runs, record["attempts"]) == (False, [baseline], 0)
        assert reason == record["abortReason"]
        assert "do not pass on this commit" in str(reason)
        assert "AssertionError" not in str(reason)
    assert sorted(len(record["runs"]) for record in export()) == [0, 1]


def test_a_test_that_proves_nothing_is_in_the_record_with_the_reason(
    github: FakeGitHub, amp: FakeAmp, start: Start, export: Export
) -> None:
    github.push_main(SHOP)
    amp.agent = attempts({"price.py": "def price() -> int:\n    return 2\n"})
    github.open_issue(*RELEASE)
    with start(REPRODUCE) as controller:
        until(controller, export, lambda record: record["endedAt"])
    (record,) = export()
    reason = "The patch touches files that are no tests."
    assert proof_of(record) == (False, reason, list(amp.runs))
    assert record["abortReason"] == reason


def test_a_run_that_failed_is_no_proof_either_way(
    github: FakeGitHub, amp: FakeAmp, start: Start, export: Export
) -> None:
    github.push_main(SHOP)
    amp.agent, amp.status = attempts(), "agent_failed"
    github.open_issue(*RELEASE)
    with start(REPRODUCE) as controller:
        until(controller, export, lambda record: record["endedAt"])
    (record,) = export()
    assert record["proofs"] == []
    assert "ended as `agent_failed`" in record["abortReason"]


def test_a_proof_whose_text_is_not_shown_still_holds(
    github: FakeGitHub, amp: FakeAmp, start: Start, export: Export
) -> None:
    github.push_main(SHOP)
    amp.agent = attempts(tried="Used ghp_" + "dummysecret0000dummysecret0000")
    github.open_issue(*RELEASE)
    with start(REPRODUCE) as controller:
        until(controller, export, lambda record: record["endedAt"])
    (record,) = export()
    assert proof_of(record) == (True, None, list(amp.runs))
    assert "not shown" in record["abortReason"]


def test_a_label_that_github_refuses_takes_no_result_out_of_the_record(
    github: FakeGitHub, amp: FakeAmp, start: Start, export: Export
) -> None:
    github.push_main(SHOP)
    amp.agent = attempts()
    issue = github.open_issue(*RELEASE)

    def refuse(request: Request) -> int | None:
        is_label = request.method != "GET" and request.path.endswith("/labels")
        return 410 if is_label and issue.said() else None

    github.trouble = refuse
    with start(REPRODUCE) as controller:
        controller.wait_until(lambda: "the result is given up" in controller.output())
    (record,) = export()
    assert record["endedAt"]
    assert record["abortReason"] is None
    assert proof_of(record)[0]


def test_an_issue_that_is_gone_before_its_work_begins_has_a_record_that_ends(
    github: FakeGitHub, amp: FakeAmp, start: Start, export: Export
) -> None:
    github.push_main(SHOP)
    github.open_issue(*RELEASE)

    def refuse(request: Request) -> int | None:
        is_label = "/labels" in request.path
        return 410 if is_label else None

    github.trouble = refuse
    with start(REPRODUCE) as controller:
        until(controller, export, lambda record: record["endedAt"])
    (record,) = export()
    assert "The issue is gone" in record["abortReason"]
    assert (record["runs"], record["proofs"]) == ([], [])


def test_each_commit_and_each_release_has_a_record_of_its_own_and_all_learn_of_the_merge(
    github: FakeGitHub, amp: FakeAmp, start: Start, export: Export
) -> None:
    amp.agent = leaves()
    pull = github.open_pull(CHANGE, "ready-for-review")
    first = pull.head
    with start() as controller:
        controller.wait_until(lambda: len(pull.reviews) == 1)
        github.push(pull, {"price.py": "price = 3\n"})
        controller.wait_until(lambda: len(pull.reviews) == 2)
        github.unlabel(pull, "ready-for-review")
        github.label(pull, "ready-for-review")
        controller.wait_until(lambda: len(pull.reviews) == 3)
        github.merge(pull, by="renovate", kind="Bot")
        controller.wait_until(lambda: all(r["pullRequest"]["merge"] for r in export()))
    records = export()
    commits = sorted(record["workItem"]["commit"] for record in records)
    assert commits == sorted([first, pull.head, pull.head])
    for record in records:
        merge = record["pullRequest"]["merge"]
        # Whoever reads it sees whether the reviewed commit is the merged one.
        assert merge["headCommit"] == pull.head
        assert merge["actor"] == {"kind": "app", "name": "renovate", "role": "approver"}


def test_a_pull_request_that_is_closed_can_be_opened_again_and_merged(
    github: FakeGitHub, amp: FakeAmp, start: Start, export: Export
) -> None:
    amp.agent = leaves()
    pull = github.open_pull(CHANGE, "ready-for-review")
    with start() as controller:
        controller.wait_until(lambda: pull.reviews)
        github.close_pull(pull)
        until(controller, export, lambda record: record["pullRequest"]["closedAt"])
        assert export()[0]["pullRequest"]["merge"] is None
        asked = [r for r in github.requests if r.path.endswith("/pulls/1")]
        looks_again(github, controller)
        # What is closed is not asked for at every look.
        assert [r for r in github.requests if r.path.endswith("/pulls/1")] == asked
    with start() as controller:
        github.reopen(pull)
        until(controller, export, lambda record: not record["pullRequest"]["closedAt"])
        github.merge(pull)
        until(controller, export, lambda record: record["pullRequest"]["merge"])


def test_the_role_of_a_reviewer_is_the_one_when_the_pull_request_ended(
    github: FakeGitHub, amp: FakeAmp, start: Start, export: Export
) -> None:
    amp.agent = leaves()
    pull = github.open_pull(CHANGE, "ready-for-review")
    github.review(pull, "APPROVED", by="colleague")
    with start() as controller:
        controller.wait_until(lambda: pull.reviews[1:])
        until(controller, export, lambda record: record["endedAt"])
        github.close_pull(pull)
        until(controller, export, lambda record: record["pullRequest"]["closedAt"])
    before = export()
    github.permissions["colleague"] = "read"
    with start() as controller:
        looks_again(github, controller)
    assert export() == before
    assert before[0]["reviews"][1]["actor"] == person("colleague")


def test_a_merge_during_the_review_is_kept_next_to_the_review(
    github: FakeGitHub, amp: FakeAmp, start: Start, export: Export
) -> None:
    amp.agent, amp.still_running = leaves(FINDING), FOREVER
    pull = github.open_pull(CHANGE, "ready-for-review")
    github.review(pull, "APPROVED", by="colleague")
    with start() as controller:
        controller.wait_until(lambda: "started run" in controller.output())
        github.merge(pull)
        until(controller, export, lambda record: record["pullRequest"]["merge"])
        next(iter(amp.runs.values())).still_running = 0
        until(controller, export, lambda record: record["endedAt"])
    (record,) = export()
    assert [review["actor"] for review in record["reviews"]] == [CONTROLLER, person("colleague")]


def test_a_list_that_github_does_not_give_out_closes_no_pull_request(
    github: FakeGitHub, amp: FakeAmp, start: Start, export: Export
) -> None:
    amp.agent = leaves()
    pull = github.open_pull(CHANGE, "ready-for-review")
    with start() as controller:
        controller.wait_until(lambda: pull.reviews)
        github.trouble = lambda request: 502 if "/pulls?" in request.path else None
        looks_again(github, controller)
        assert not [r for r in github.requests[-5:] if r.path.endswith("/pulls/1")]
    assert export()[0]["pullRequest"]["closedAt"] is None


# --- Limits, stops and aborts -----------------------------------------------------------------


def test_a_record_names_the_limits_that_kept_the_work_waiting(
    github: FakeGitHub, amp: FakeAmp, start: Start, export: Export, tmp_path: Path
) -> None:
    amp.agent, amp.still_running = leaves(), FOREVER
    pulls = [github.open_pull({"price.py": f"{n}\n"}, "ready-for-review") for n in (2, 3)]
    limits = "{workItemsAtOnce: 1, workItemsPerDay: 1}"
    with start(review_factory(tmp_path, limits=limits)) as controller:
        controller.wait_until(lambda: "waits" in controller.output())
        looks_again(github, controller)
        next(iter(amp.runs.values())).still_running = 0
        controller.wait_until(lambda: pulls[0].reviews)
        controller.wait_until(lambda: "a day are the limit" in controller.output())
    first, second = export()
    assert first["limitsHit"] == []
    hits = [(hit["limit"], hit["allowed"], hit["actor"]) for hit in second["limitsHit"]]
    assert hits == [("workItemsAtOnce", 1, CONTROLLER), ("workItemsPerDay", 1, CONTROLLER)]
    assert (second["runs"], second["endedAt"]) == ([], None)


def test_a_record_counts_the_starts_of_which_no_run_came(
    github: FakeGitHub, amp: FakeAmp, start: Start, export: Export, tmp_path: Path
) -> None:
    amp.faults_before_start = FOREVER
    pull = github.open_pull(CHANGE, "ready-for-review")
    with start(review_factory(tmp_path, limits="{runsPerWorkItem: 2}")) as controller:
        controller.wait_until(lambda: pull.reviews)
        until(controller, export, lambda record: record["endedAt"])
    (record,) = export()
    assert record["attempts"] == 2
    assert [(run["id"], run["status"]) for run in record["runs"]] == [(None, "not_started")] * 2
    assert [hit["limit"] for hit in record["limitsHit"]] == ["runsPerWorkItem"]
    assert "2 runs were started" in record["abortReason"]
    assert record["reviews"] == []


def test_a_start_that_amp_refuses_is_no_attempt(
    github: FakeGitHub, amp: FakeAmp, start: Start, export: Export
) -> None:
    amp.agents = ()
    pull = github.open_pull(CHANGE, "ready-for-review")
    with start() as controller:
        controller.wait_until(lambda: pull.reviews)
        until(controller, export, lambda record: record["endedAt"])
    (record,) = export()
    assert (record["attempts"], record["runs"]) == (0, [])
    assert "unknown agent" in record["abortReason"]


def test_a_record_names_the_operator_who_stopped_the_work(
    github: FakeGitHub, amp: FakeAmp, start: Start, export: Export, state_dir: Path
) -> None:
    amp.still_running = FOREVER
    pull = github.open_pull(CHANGE, "ready-for-review")
    place = ["--state-dir", str(state_dir)]
    with start() as controller:
        controller.wait_until(lambda: "started run" in controller.output())
        assert factory("stop", *place, "--amp-url", amp.url).returncode == 0
        until(controller, export, lambda record: record["stops"])
        assert factory("resume", *place).returncode == 0
        controller.wait_until(lambda: pull.reviews)
    (record,) = export()
    (stop,) = record["stops"]
    assert stop["actor"] == person("operator", "operator")
    assert record["runs"][0]["status"] == "stopped"
    assert "stopped" in record["abortReason"]


def test_a_stop_while_the_controller_looks_is_not_missed(
    github: FakeGitHub, amp: FakeAmp, start: Start, export: Export, state_dir: Path
) -> None:
    amp.still_running = FOREVER
    place = ["--state-dir", str(state_dir)]
    pull = github.open_pull(CHANGE, "ready-for-review")

    def stop() -> None:
        amp.asked_for_run = lambda: None
        assert factory("stop", *place, "--amp-url", amp.url).returncode == 0

    with start() as controller:
        controller.wait_until(lambda: "started run" in controller.output())
        amp.asked_for_run = stop
        controller.wait_until(lambda: pull.reviews)
    (stopped,) = export()[0]["stops"]
    assert stopped["actor"] == person("operator", "operator")


def test_a_stop_and_a_resume_while_the_controller_is_down_are_not_missed(
    github: FakeGitHub, amp: FakeAmp, start: Start, export: Export, state_dir: Path
) -> None:
    amp.still_running = FOREVER
    place = ["--state-dir", str(state_dir)]
    pull = github.open_pull(CHANGE, "ready-for-review")
    with start() as controller:
        controller.wait_until(lambda: "started run" in controller.output())
    assert factory("stop", *place, "--amp-url", amp.url).returncode == 0
    assert factory("resume", *place).returncode == 0
    with start() as controller:
        controller.wait_until(lambda: pull.reviews)
    (stopped,) = export()[0]["stops"]
    assert stopped["actor"] == person("operator", "operator")


def test_the_limit_of_amps_runs_is_told_from_the_others(
    github: FakeGitHub, amp: FakeAmp, start: Start, export: Export
) -> None:
    amp.still_running = FOREVER
    for number in (2, 3):
        github.open_pull({"price.py": f"{number}\n"}, "ready-for-review")
    with start(EXAMPLES / "review", "--max-amp-runs", "1") as controller:
        controller.wait_until(lambda: "waits" in controller.output())
    assert [hit["limit"] for hit in export()[1]["limitsHit"]] == ["ampRuns"]


def test_the_title_is_the_one_that_the_run_got(
    github: FakeGitHub, amp: FakeAmp, start: Start, export: Export
) -> None:
    amp.agent, amp.upstream = leaves(), {"name": "mock", "leaving": None}
    pull = github.open_pull(CHANGE, "ready-for-review", title="Old")
    with start() as controller:
        controller.wait_until(lambda: "mock model" in controller.output())
        github.edit(pull, title="New")
        amp.upstream = {"name": "anthropic", "leaving": None}
        controller.wait_until(lambda: pull.reviews)
        given = "New" if "The title: New" in amp.tasks()[0] else "Old"
        github.edit(pull, title="Newer")
        looks_again(github, controller)
    assert export()[0]["workItem"]["title"] == given


def test_a_run_that_failed_is_the_reason_of_an_abort(
    github: FakeGitHub, amp: FakeAmp, start: Start, export: Export
) -> None:
    amp.status, amp.error = "agent_failed", "the agent ended with 1"
    pull = github.open_pull(CHANGE, "ready-for-review")
    with start() as controller:
        controller.wait_until(lambda: pull.reviews)
    (record,) = export()
    assert "agent_failed" in record["abortReason"]
    assert "the agent ended with 1" in record["abortReason"]
    assert record["runs"][0]["error"] == "the agent ended with 1"
    assert record["reviews"] == []


def test_a_review_that_github_never_took_is_none(
    github: FakeGitHub, amp: FakeAmp, start: Start, export: Export
) -> None:
    amp.agent = leaves(FINDING)

    def trouble(request: Request) -> int | None:
        return 422 if (request.method, request.path[-8:]) == ("POST", "/reviews") else None

    github.trouble = trouble
    github.open_pull(CHANGE, "ready-for-review")
    with start() as controller:
        until(controller, export, lambda record: record["endedAt"])
    (record,) = export()
    assert record["reviews"] == []
    assert "GitHub does not take the result" in record["abortReason"]


# --- What a record survives -------------------------------------------------------------------


def test_a_record_survives_restarts_of_the_controller_and_of_amp(
    github: FakeGitHub, amp: FakeAmp, start: Start, export: Export
) -> None:
    amp.agent, amp.still_running = leaves(FINDING), FOREVER
    pull = github.open_pull(CHANGE, "ready-for-review")
    with start() as controller:
        controller.wait_until(lambda: "started run" in controller.output())
        controller.process.kill()
        controller.process.wait(timeout=30)
    (begun,) = export()
    assert (begun["runs"][0]["id"], begun["runs"][0]["status"]) == (next(iter(amp.runs)), None)
    next(iter(amp.runs.values())).still_running = 0
    with start() as controller:
        controller.wait_until(lambda: pull.reviews)
        until(controller, export, lambda record: record["endedAt"])
    (ended,) = export()
    assert ended["release"] == begun["release"]
    assert len(ended["runs"]) == 1
    assert ended["runs"][0]["startedAt"] == begun["runs"][0]["startedAt"]

    # AMP forgets its runs, or deletes their outputs. The merge is still added.
    amp.runs.clear()
    with start() as controller:
        looks_again(github, controller)
        github.merge(pull)
        until(controller, export, lambda record: record["pullRequest"]["merge"])
    (merged,) = export()
    assert merged["runs"] == ended["runs"]


# Ends the program at once before it puts the nth file in its place, as a power cut would.
POWER_CUT = """
import os, pathlib, signal
replace, left = pathlib.Path.replace, [int(os.environ["CUT_AT"])]
def cut(self, target):
    left[0] -= 1
    if not left[0]:
        os.kill(os.getpid(), signal.SIGKILL)
    return replace(self, target)
pathlib.Path.replace = cut
"""


# With a refusal it writes fewer files.
@pytest.mark.parametrize(
    ("amp_refuses", "cut_at"),
    [*((False, n) for n in range(1, 11)), *((True, n) for n in range(1, 10))],
)
def test_a_crash_at_any_moment_leaves_no_false_record(
    amp_refuses: bool,
    cut_at: int,
    github: FakeGitHub,
    amp: FakeAmp,
    start: Start,
    export: Export,
    tmp_path: Path,
) -> None:
    amp.agent = leaves(FINDING)
    amp.agents = () if amp_refuses else amp.agents
    pull = github.open_pull(CHANGE, "ready-for-review")
    (tmp_path / "sitecustomize.py").write_text(POWER_CUT)
    with start(PYTHONPATH=str(tmp_path), CUT_AT=str(cut_at)) as controller:
        assert controller.process.wait(timeout=30) == -signal.SIGKILL
    seen = dict(amp.runs)
    if any(run["endedAt"] for record in export() for run in record["runs"]):
        amp.runs.clear()  # as if the whole machine had started again
    with start() as controller:
        controller.wait_until(lambda: pull.reviews)
        until(controller, export, lambda record: record["endedAt"])
    seen |= amp.runs
    (record,) = export()
    assert record["attempts"] == len(record["runs"])
    if amp_refuses:
        # The controller cannot tell a refusal it never wrote down from a start without an answer.
        assert [run["status"] for run in record["runs"]] in ([], ["not_started"])
        return
    came = [run for run in record["runs"] if run["status"] != "not_started"]
    assert [(run["id"], run["status"]) for run in came] == [(next(iter(seen)), "succeeded")]
    assert came[0]["patch"]["sha256"]
    assert came[0]["factoryState"]
    assert came[0]["startedAt"]
    # When AMP forgot the run before its result was safe, GitHub got no review.
    was_reviewed = "Must fix" in pull.reviews[0]["body"]
    assert bool(record["reviews"]) == was_reviewed
    assert bool(record["abortReason"]) != was_reviewed


@pytest.mark.parametrize("cut_at", range(1, 21))
def test_a_crash_at_any_moment_leaves_no_false_record_of_an_issue(
    cut_at: int, github: FakeGitHub, amp: FakeAmp, start: Start, export: Export, tmp_path: Path
) -> None:
    github.push_main(SHOP)
    amp.agent = attempts()
    issue = github.open_issue(*RELEASE)
    (tmp_path / "sitecustomize.py").write_text(POWER_CUT)
    with start(REPRODUCE, PYTHONPATH=str(tmp_path), CUT_AT=str(cut_at)) as controller:
        assert controller.process.wait(timeout=30) == -signal.SIGKILL
    with start(REPRODUCE) as controller:
        until(controller, export, lambda record: record["endedAt"])
        controller.wait_until(lambda: "ready-for-human" in issue.labels)
    (record,) = export()
    came = [run for run in record["runs"] if run["status"] != "not_started"]
    assert [(run["id"], run["stage"], run["status"]) for run in came] == [
        (run_id, stage, "succeeded")
        for run_id, stage in zip(amp.runs, ("baseline", "reproduce"), strict=True)
    ]
    assert proof_of(record) == (True, None, list(amp.runs))
    assert record["abortReason"] is None
    assert len(issue.said()) == 1


def test_a_merge_while_the_controller_was_down_is_found_later(
    github: FakeGitHub, amp: FakeAmp, start: Start, export: Export
) -> None:
    amp.agent = leaves()
    pull = github.open_pull(CHANGE, "ready-for-review")
    with start() as controller:
        controller.wait_until(lambda: pull.reviews)
        github.close_pull(pull)
        until(controller, export, lambda record: record["pullRequest"]["closedAt"])
    github.reopen(pull)
    github.merge(pull)
    with start() as controller:
        until(controller, export, lambda record: record["pullRequest"]["merge"])


def test_a_result_that_was_posted_before_the_state_was_lost_ends_its_record(
    github: FakeGitHub, amp: FakeAmp, start: Start, export: Export, state_dir: Path
) -> None:
    amp.agent = leaves(FINDING)
    github.lose_answer_to_review = True
    pull = github.open_pull(CHANGE, "ready-for-review")
    with start() as controller:
        controller.wait_until(lambda: "GitHub cannot be reached" in controller.output())
        controller.process.kill()
        controller.process.wait(timeout=30)
    (state_dir / "state.json").unlink()
    with start() as controller:
        until(controller, export, lambda record: record["endedAt"])
    (record,) = export()
    assert len(pull.reviews) == 1
    assert record["reviews"][0]["at"] == record["endedAt"]


def test_a_finished_issue_that_is_found_again_without_the_state_keeps_its_record(
    github: FakeGitHub,
    amp: FakeAmp,
    start: Start,
    export: Export,
    state_dir: Path,
) -> None:
    github.push_main(SHOP)
    amp.agent = attempts()
    github.open_issue(*RELEASE)
    with start(REPRODUCE) as controller:
        until(controller, export, lambda record: record["endedAt"])
    before = export()
    (state_dir / "state.json").unlink()
    with start(REPRODUCE) as controller:
        looks_again(github, controller)
    assert export() == before


def test_a_patch_that_amp_has_deleted_is_said_to_be_unknown(
    github: FakeGitHub, amp: FakeAmp, start: Start, export: Export
) -> None:
    amp.agent, amp.patches_removed = leaves(FINDING), True
    pull = github.open_pull(CHANGE, "ready-for-review")
    with start() as controller:
        controller.wait_until(lambda: pull.reviews)
    (run,) = export()[0]["runs"]
    assert run["patch"]["sha256"] is None
    assert "the patch was removed" in run["patch"]["unknown"]


def test_a_run_that_amp_forgot_has_a_record_too(
    github: FakeGitHub, amp: FakeAmp, start: Start, export: Export
) -> None:
    amp.still_running = FOREVER
    pull = github.open_pull(CHANGE, "ready-for-review")
    with start() as controller:
        controller.wait_until(lambda: "started run" in controller.output())
        amp.runs.clear()
        controller.wait_until(lambda: pull.reviews)
    (run,) = export()[0]["runs"]
    assert (run["status"], run["patch"], run["factoryState"]) == ("unknown_run", None, None)


@pytest.mark.parametrize("content", ["", "[]", '{"schemaVersion": 1}', '{"schemaVersion": 2}'])
def test_a_record_that_cannot_be_read_is_not_passed_over(
    content: str, github: FakeGitHub, start: Start, state_dir: Path, tmp_path: Path
) -> None:
    records = state_dir / "records"
    records.mkdir()
    (records / "acme-shop-1.json").write_text(content)
    with start() as controller:
        assert controller.process.wait(timeout=30) == 1
    assert "acme-shop-1.json" in controller.output()
    target = tmp_path / "audit"
    done = factory("export", str(target), "--state-dir", str(state_dir))
    assert done.returncode == 1
    assert "acme-shop-1.json" in done.stderr
    assert not target.exists()
    (records / "acme-shop-1.json").unlink()


def test_records_that_cannot_be_looked_up_are_not_exported_as_none(
    state_dir: Path, tmp_path: Path
) -> None:
    (state_dir / "records").symlink_to("a" * 300)  # File name too long, for root too.
    done = factory("export", str(tmp_path / "audit"), "--state-dir", str(state_dir))
    assert (done.returncode, "records: cannot be read" in done.stderr) == (1, True)


def test_a_record_that_cannot_be_looked_up_is_not_begun_again(
    github: FakeGitHub, amp: FakeAmp, start: Start, state_dir: Path
) -> None:
    amp.agent, amp.still_running = leaves(), 1_000_000
    github.open_pull({"price.py": "price = 2\n"}, "ready-for-review")
    with start() as controller:
        controller.wait_until(lambda: "started run" in controller.output())
        (record,) = (state_dir / "records").glob("*.json")
        kept = record.rename(state_dir / "kept.json")
        record.symlink_to("a" * 300)  # File name too long, for root too.
        for run in amp.runs.values():
            run.still_running = 0
        assert controller.process.wait(timeout=30) == 1
    assert f"{record.name}: cannot be looked up: File name too long" in controller.output()
    assert record.is_symlink()
    kept.replace(record)


# --- Credentials ------------------------------------------------------------------------------


def test_a_record_contains_no_credential(
    github: FakeGitHub, amp: FakeAmp, start: Start, export: Export, state_dir: Path
) -> None:
    secrets = [
        "ghp_" + "dummysecret0000dummysecret0000",
        "ghs_4711_" + "eyJkdW1teSI6.eyJkdW1teSI6.dummy-secret-0000",
        "eyJkdW1teSI6" + ".eyJkdW1teSI6.dummy-secret-0001",
        "sk-ant-" + "api03-dummy-secret-0002",
        "AKIA" + "DUMMYSECRET00000",
    ]
    key = (
        "-----BEGIN RSA " + "PRIVATE KEY-----\ndummy-line-0000\n-----END RSA " + "PRIVATE KEY-----"
    )
    github.push_main(SHOP)
    amp.agent = attempts()
    amp.error, amp.status = f"it said {secrets[0]}", "agent_failed"
    amp.checks = [
        {
            "name": "tests",
            "command": f"TOKEN={secrets[3]} pytest",
            "result": "failed",
            "exit_code": 1,
            "duration_ms": 1,
            "error": None,
        }
    ]
    issue = github.open_issue(
        *RELEASE,
        title=f"Leaked {secrets[4]}",
        text=f"Before {' and '.join(secrets)}, TOKEN_{secrets[0]}, "
        f"test_gha_workflow_runs_on_main\n{key}\nafter",
    )
    with start(REPRODUCE) as controller:
        controller.wait_until(issue.said)
        until(controller, export, lambda record: record["endedAt"])
    (record,) = export()
    assert "test_gha_workflow_runs_on_main" in record["workItem"]["text"]
    assert record["workItem"]["text"].startswith("Before [credential removed] and ")
    assert record["workItem"]["text"].endswith("\n[credential removed]\nafter")
    assert record["workItem"]["title"] == "Leaked [credential removed]"

    # The App's own key, its signatures and its tokens are looked for as well.
    signed = [
        request.headers["authorization"].split()[1]
        for request in github.requests
        if "authorization" in request.headers
    ]
    everything = [*secrets, "dummy-line-0000", *github.key.splitlines()[1:-1], *signed]
    everything += github.tokens
    kept = [file.read_text() for file in (state_dir / "records").iterdir()]
    texts = [json.dumps(record), *kept]
    assert not [secret for secret in everything if any(secret in text for text in texts)]
