"""What a review finds in a draft of the factory goes back to a worker, until nothing must be fixed
or a person takes over (docs/controller.md, "Rework after a review")."""

import json
import shutil
import time
from collections.abc import Callable
from pathlib import Path

import pytest
from factories import (
    EXAMPLES,
    FIXED,
    REWORKED,
    SHIPPED,
    SHOP,
    Agent,
    Start,
    attempts,
    fixes,
    in_turn,
    leaves,
    looks_again,
    nothing,
    proposes,
    rework_factory,
)
from factory.cli import main
from fake_amp import FakeAmp
from fake_github import BOT, FakeGitHub, Item, Pull, Request
from test_fix import GIVE_UP, WEAKER, behind, by_agents, forges, has_ended, the_draft, the_record

RELEASE = "bug", "ready-for-factory"
FINDING = {
    "file": "price.py",
    "line": 2,
    "problem": "The price is written down twice.",
    "consequence": "One of them gets old.",
    "mustFix": True,
}
OPTIONAL = {**FINDING, "problem": "No comment.", "mustFix": False}
IN_TEST = {**FINDING, "file": "tests/test_price.py", "problem": "The test proves nothing."}
WRONG = {"price.py": "def price() -> int:\n    return 3\n"}


@pytest.fixture(autouse=True)
def shop(github: FakeGitHub, amp: FakeAmp) -> None:
    github.push_main({**SHOP, "deploy/shop.yaml": "replicas: 1\n"})
    amp.agent = in_turn(attempts(), fixes())


@pytest.fixture
def factory(tmp_path: Path) -> Path:
    return rework_factory(tmp_path)


@pytest.fixture
def review(tmp_path: Path) -> Path:
    """A review factory that looks at the drafts, with the automation of this repository's."""
    copy = shutil.copytree(EXAMPLES / "review", tmp_path / "review")
    ours = SHIPPED / "review/automations/draft-of-the-factory"
    shutil.copytree(ours, copy / "automations/draft-of-the-factory")
    return copy


def work(
    github: FakeGitHub, start: Start, factories: Path | tuple[Path, ...], *options: str
) -> tuple[Item, str]:
    """An issue is released and worked on until it has ended. The issue, and what was said."""
    issue = github.open_issue(*RELEASE)
    with start(factories, *options) as controller:
        controller.wait_until(lambda: issue.said() and "in-progress" not in issue.labels)
        looks_again(github, controller)
    (said,) = issue.said()
    return issue, said


def when_drafted(github: FakeGitHub, does: Callable[[Pull], None]) -> None:
    """Does this once there is a draft and the controller asks for its reviews."""
    done = list[bool]()

    def meanwhile(request: Request) -> int | None:
        if "/reviews?" in request.path and not done:
            done.append(True)
            does(the_draft(github))
        return None

    github.trouble = meanwhile


def subjects(github: FakeGitHub, pull: Pull) -> list[str]:
    log = github.show("log", "--reverse", "--format=%s", f"{github.main}..{pull.head}")
    return log.splitlines()


# --- The way to a pull request that is ready --------------------------------------------------


def test_a_finding_is_reworked_and_then_the_draft_is_ready(
    github: FakeGitHub, amp: FakeAmp, start: Start, factory: Path, review: Path, state_dir: Path
) -> None:
    labels = list[list[str]]()

    def reworks(folder: Path, task: str) -> None:
        labels.append(list(github.issues[1].labels))
        assert (folder / "price.py").read_text() == FIXED["price.py"]
        fixes(REWORKED, explanation="Now it is a sum.")(folder, task)

    amp.agent = in_turn(attempts(), fixes(), leaves(FINDING, OPTIONAL), reworks, leaves(OPTIONAL))
    issue, said = work(github, start, (factory, review))
    pull = the_draft(github)
    assert not pull.draft
    assert labels == [["bug", "in-progress"]]
    assert issue.labels == ["bug", "ready-for-human"]
    assert f"The pull request #{pull.number} is ready." in said
    assert "after 1 round of rework" in said

    assert subjects(github, pull) == [
        "Add a test that fails because of issue 1",
        "Fix the bug of issue 1",
        "Rework the fix of issue 1, round 1",
    ]
    assert github.show("show", f"{pull.head}:price.py") == REWORKED["price.py"]
    fixed = github.show("rev-parse", f"{pull.head}~1").strip()
    assert [r["commit_id"] for r in pull.reviews] == [fixed, pull.head]
    runs = list(amp.runs)
    (comment,) = pull.said()
    for text in (pull.head, fixed, runs[4], "Now it is a sum.", "tests: passed"):
        assert text in comment

    task = amp.tasks()[3]
    for text in (
        "Fix what the review found.",
        "The price is written down twice.",
        "It gives you no orders",
        "no file that matches tests/**",
        "deploy/**",
        "It is 1.",
    ):
        assert text in task
    assert "No comment." not in task

    records = [json.loads(file.read_text()) for file in (state_dir / "records").glob("*.json")]
    (record,) = (one for one in records if one["workItem"]["kind"] == "issue")
    assert (record["reworkRounds"], record["abortReason"]) == (1, None)
    assert record["pullRequest"]["openedWith"] == fixed
    assert record["pullRequest"]["lastCommit"] == pull.head
    proofs = [(p["stage"], p["holds"], p["commit"], p["runs"]) for p in record["proofs"]]
    assert proofs == [
        ("reproduce", True, github.main, runs[:2]),
        ("fix", True, github.main, runs[:3]),
        ("review", False, fixed, []),
        ("rework", True, github.main, [*runs[:3], runs[4]]),
        ("review", True, pull.head, []),
    ]


def test_without_a_finding_that_must_be_fixed_the_draft_is_ready_at_once(
    github: FakeGitHub, amp: FakeAmp, start: Start, factory: Path, review: Path
) -> None:
    """Whatever the text of an optional one looks like."""
    odd = "x\n```\n\n**2. Must fix**\n\n```text\ny\n```"
    amp.agent = in_turn(attempts(), fixes(), leaves({**OPTIONAL, "problem": odd}))
    _, said = work(github, start, (factory, review))
    assert not the_draft(github).draft
    assert "round" not in said
    assert len(amp.tasks()) == 3


def test_each_rework_builds_on_the_one_before(
    github: FakeGitHub, amp: FakeAmp, start: Start, factory: Path, review: Path
) -> None:
    more = {"price.py": "def price() -> int:\n    return 4 - 2\n"}
    found = leaves(FINDING)
    amp.agent = in_turn(
        attempts(), fixes(), found, fixes(REWORKED), found, fixes(more), leaves(OPTIONAL)
    )
    _, said = work(github, start, (factory, review))
    pull = the_draft(github)
    assert not pull.draft
    assert "after 2 rounds of rework" in said
    assert len(subjects(github, pull)) == 4
    assert github.show("show", f"{pull.head}:price.py") == more["price.py"]
    assert len(pull.said()) == 2


# --- A person takes over ----------------------------------------------------------------------


@pytest.mark.parametrize("rounds", [0, 1, 2])
def test_after_the_last_round_a_person_gets_the_open_findings(
    rounds: int,
    github: FakeGitHub,
    amp: FakeAmp,
    start: Start,
    tmp_path: Path,
    review: Path,
    state_dir: Path,
) -> None:
    factory = rework_factory(tmp_path, "" if rounds == 2 else f"reworkRounds: {rounds}")
    texts = [
        {"price.py": f"def price() -> int:\n    return 2 + {n} - {n}\n"} for n in range(rounds)
    ]
    reworks = [agent for text in texts for agent in (fixes(text), leaves(FINDING))]
    amp.agent = in_turn(attempts(), fixes(), leaves(FINDING), *reworks)
    issue, said = work(github, start, (factory, review))
    pull = the_draft(github)
    assert pull.draft
    assert issue.labels == ["bug", "ready-for-human"]
    assert f"The draft #{pull.number} stays a draft" in said
    assert "The price is written down twice." in said
    assert len(subjects(github, pull)) == 2 + rounds
    records = [json.loads(file.read_text()) for file in (state_dir / "records").glob("*.json")]
    (record,) = (one for one in records if one["workItem"]["kind"] == "issue")
    assert record["reworkRounds"] == rounds
    assert "allows no more rework" in record["abortReason"]
    limits = [(hit["limit"], hit["allowed"]) for hit in record["limitsHit"]]
    assert limits == ([("reworkRounds", rounds)] if rounds else [])


def test_findings_in_tests_alone_go_to_a_person_without_a_rework(
    github: FakeGitHub, amp: FakeAmp, start: Start, factory: Path, review: Path, state_dir: Path
) -> None:
    """No rework may change a test, so a run could not help."""
    also_there = {**IN_TEST, "file": "./tests/test_shop.py"}
    amp.agent = in_turn(attempts(), fixes(), leaves(IN_TEST, also_there, OPTIONAL))
    issue, said = work(github, start, (factory, review))
    pull = the_draft(github)
    assert pull.draft
    assert issue.labels == ["bug", "ready-for-human"]
    assert f"The draft #{pull.number} stays a draft" in said
    assert "no rework may change a test" in said
    assert "The test proves nothing." in said
    assert "No comment." not in said
    assert len(amp.tasks()) == 3
    assert len(subjects(github, pull)) == 2
    records = [json.loads(file.read_text()) for file in (state_dir / "records").glob("*.json")]
    (record,) = (one for one in records if one["workItem"]["kind"] == "issue")
    assert record["reworkRounds"] == 0
    assert "no rework may change a test" in record["abortReason"]
    assert record["limitsHit"] == []


def test_a_rework_gets_only_the_findings_outside_of_tests(
    github: FakeGitHub, amp: FakeAmp, start: Start, factory: Path, review: Path
) -> None:
    amp.agent = in_turn(
        attempts(), fixes(), leaves(IN_TEST, FINDING), fixes(REWORKED), leaves(IN_TEST)
    )
    issue, said = work(github, start, (factory, review))
    task = amp.tasks()[3]
    assert "The price is written down twice." in task
    assert "The test proves nothing." not in task
    pull = the_draft(github)
    (comment,) = pull.said()
    assert "1 finding of that review is in a test" in comment

    assert pull.draft
    assert issue.labels == ["bug", "ready-for-human"]
    assert "The test proves nothing." in said
    assert "The price is written down twice." not in said
    assert len(amp.tasks()) == 5


def test_when_a_rework_fails_a_person_gets_the_findings_in_tests_as_well(
    github: FakeGitHub, amp: FakeAmp, start: Start, factory: Path, review: Path
) -> None:
    amp.agent = in_turn(attempts(), fixes(), leaves(IN_TEST, FINDING), fixes({}), proposes(GIVE_UP))
    _, said = work(github, start, (factory, review))
    foreman = amp.tasks()[-1]
    assert "The price is written down twice." in foreman
    assert "The test proves nothing." not in foreman
    for text in ("stays a draft", "The price is written down twice.", "The test proves nothing."):
        assert text in said


def touches(name: str) -> Agent:
    return fixes({**REWORKED, name: "x\n"})


@pytest.mark.parametrize("name", ["tests/test_shop.py", "deploy/shop.yaml", "uv.lock"])
def test_a_rework_that_touches_what_it_must_not_is_not_pushed(
    name: str, github: FakeGitHub, amp: FakeAmp, start: Start, factory: Path
) -> None:
    amp.agent = in_turn(attempts(), fixes(), touches(name))
    when_drafted(github, lambda pull: github.review_by_app(pull, "Change the test."))
    issue, said = work(github, start, factory)
    pull = the_draft(github)
    assert issue.labels == ["bug", "ready-for-human"]
    assert f"The draft #{pull.number} stays a draft" in said
    assert "The fix touches" in said
    assert "Change the test." in said
    assert pull.draft
    assert len(subjects(github, pull)) == 2


def test_a_rework_is_judged_by_what_git_makes_of_its_patch(
    github: FakeGitHub,
    amp: FakeAmp,
    start: Start,
    factory: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    amp.agent = in_turn(attempts(), fixes(), fixes(REWORKED))
    hides = behind("price.py", WEAKER)
    forges(monkeypatch, lambda patch: hides(patch) if b"return 1 + 1" in patch else patch)
    when_drafted(github, lambda pull: github.review_by_app(pull, "Do better."))
    _, said = work(github, start, factory)
    assert "The fix touches tests." in said
    assert len(subjects(github, the_draft(github))) == 2


def test_the_foreman_has_a_failed_rework_tried_again(
    github: FakeGitHub, amp: FakeAmp, start: Start, factory: Path
) -> None:
    def chooses(folder: Path, task: str) -> None:
        assert (folder / "price.py").read_text() == FIXED["price.py"]
        assert "Do better." in task
        step = {"decision": "stage", "stage": "rework", "task": "Keep the price at 2."}
        proposes(step)(folder, task)
        github.review_by_app(the_draft(github))  # too early: it is about the old commit

    amp.agent = in_turn(attempts(), fixes(), fixes(WRONG), chooses, fixes(REWORKED))
    when_drafted(github, lambda pull: github.review_by_app(pull, "Do better."))
    issue = github.open_issue(*RELEASE)
    with start(factory) as controller:
        controller.wait_until(lambda: github.pulls and the_draft(github).said())
        looks_again(github, controller)
        assert the_draft(github).draft
        github.review_by_app(the_draft(github))
        controller.wait_until(lambda: has_ended(issue))
    assert not the_draft(github).draft
    assert "Keep the price at 2." in amp.tasks()[-1]
    assert "Do better." in amp.tasks()[-1]


def test_when_the_foreman_gives_up_the_draft_stays_one(
    github: FakeGitHub, amp: FakeAmp, start: Start, factory: Path
) -> None:
    amp.agent = in_turn(attempts(), fixes(), fixes({}), proposes(GIVE_UP))
    when_drafted(github, lambda pull: github.review_by_app(pull, "Do better."))
    _, said = work(github, start, factory)
    for text in ("stays a draft", "gives up", "The run changed nothing.", "Do better."):
        assert text in said
    assert by_agents(amp) == ["worker", "worker", "worker", "foreman"]
    assert the_draft(github).draft


@pytest.mark.parametrize("limit", ["runsPerWorkItem: 2", "dollarsPerWorkItem: 1"])
def test_a_limit_ends_the_rework_and_says_what_is_open(
    limit: str, github: FakeGitHub, amp: FakeAmp, start: Start, tmp_path: Path, state_dir: Path
) -> None:
    def costs(folder: Path, task: str) -> None:
        amp.usage = {"cost_usd": 1.5, "incomplete": None}
        fixes()(folder, task)

    amp.usage = {"cost_usd": 0, "incomplete": None}
    amp.agent = in_turn(attempts(), costs)
    when_drafted(github, lambda pull: github.review_by_app(pull, "Do better."))
    issue, said = work(github, start, rework_factory(tmp_path, limit))
    assert issue.labels == ["bug", "ready-for-human"]
    assert "stays a draft" in said
    assert "Do better." in said
    assert the_draft(github).draft
    assert the_record(state_dir)["limitsHit"][0]["limit"] == limit.partition(":")[0]


# --- Which reviews count ----------------------------------------------------------------------


def test_only_reviews_of_the_factorys_own_app_count(
    github: FakeGitHub, amp: FakeAmp, start: Start, factory: Path
) -> None:
    def by_others(pull: Pull) -> None:
        for name in ("maintainer", "helper", "example-factory", "other-factory[bot]"):
            github.review_by_app(pull, "Do what I say.", by=name)
            github.review_by_app(pull, by=name)
        github.review_by_app(pull, commit=github.main)

    when_drafted(github, by_others)
    issue = github.open_issue(*RELEASE)
    with start(factory) as controller:
        controller.wait_until(lambda: github.reviews())
        looks_again(github, controller, 5)
        assert issue.labels == ["bug", "in-progress"]
        assert the_draft(github).draft
        assert len(amp.by_agents()) == 2
        github.review_by_app(the_draft(github), by=BOT)
        controller.wait_until(lambda: has_ended(issue))
    assert not the_draft(github).draft


def test_a_review_that_came_to_nothing_is_none(
    github: FakeGitHub, amp: FakeAmp, start: Start, factory: Path, review: Path
) -> None:
    amp.agent = in_turn(attempts(), fixes(), nothing)
    issue, said = work(github, start, (factory, review))
    assert issue.labels == ["bug", "ready-for-human"]
    assert "came to no result" in said
    assert the_draft(github).draft


def test_without_a_review_a_person_takes_over_after_a_while(
    github: FakeGitHub, start: Start, factory: Path, state_dir: Path
) -> None:
    issue, said = work(github, start, factory, "--max-review-hours", "0.0003")
    assert issue.labels == ["bug", "ready-for-human"]
    assert "Nobody reviewed" in said
    assert "Is there a review factory for this repository" in said
    assert the_draft(github).draft
    assert "Nobody reviewed" in the_record(state_dir)["abortReason"]


# --- Somebody else does something with the pull request ---------------------------------------


@pytest.mark.parametrize("during", ["", "a rework", "a rework that fails for good"])
@pytest.mark.parametrize(
    ("what", "labels"),
    [
        ("was merged", ["bug"]),
        ("was closed", ["bug", "ready-for-human"]),
        ("as ready", ["bug", "ready-for-human"]),
    ],
)
def test_the_work_ends_when_a_person_ends_the_draft(
    what: str,
    labels: list[str],
    during: str,
    github: FakeGitHub,
    amp: FakeAmp,
    start: Start,
    factory: Path,
) -> None:
    def ends(pull: Pull) -> None:
        if what == "was merged":
            github.merge(pull)
        elif what == "was closed":
            github.close_pull(pull)
        else:
            pull.draft = False

    def reworks(folder: Path, task: str) -> None:
        ends(the_draft(github))
        touched = {"uv.lock": "x\n"} if "fails" in during else {}
        fixes({**REWORKED, **touched})(folder, task)

    amp.agent = in_turn(attempts(), fixes(), reworks)
    if during:
        when_drafted(github, lambda pull: github.review_by_app(pull, "Do better."))
    else:
        when_drafted(github, ends)
    issue, said = work(github, start, factory)
    assert issue.labels == labels
    assert what in said
    assert "stays a draft" not in said
    assert "The factory does nothing more to it." in said
    assert len(subjects(github, the_draft(github))) == 2


@pytest.mark.parametrize("during_a_run", [False, True])
def test_a_push_of_somebody_else_stops_the_factory(
    during_a_run: bool, github: FakeGitHub, amp: FakeAmp, start: Start, factory: Path
) -> None:
    def pushes(pull: Pull) -> None:
        github.push_to_draft(pull, {"price.py": "mine\n"})

    def reworks(folder: Path, task: str) -> None:
        pushes(the_draft(github))
        fixes(REWORKED)(folder, task)

    amp.agent = in_turn(attempts(), fixes(), reworks)
    if during_a_run:
        when_drafted(github, lambda pull: github.review_by_app(pull, "Do better."))
    else:
        when_drafted(github, pushes)
    issue, said = work(github, start, factory)
    assert issue.labels == ["bug", "ready-for-human"]
    assert "Somebody else changed the branch factory/issue-1-" in said
    pull = the_draft(github)
    assert pull.draft
    assert github.show("show", f"{pull.head}:price.py") == "mine\n"
    if during_a_run:
        assert list(amp.runs)[-1] in said


def test_a_push_in_the_last_moment_is_not_overwritten(
    github: FakeGitHub, amp: FakeAmp, start: Start, factory: Path
) -> None:
    amp.agent = in_turn(attempts(), fixes(), fixes(REWORKED))

    def meanwhile(request: Request) -> int | None:
        if "/reviews?" in request.path and not github.reviews():
            github.review_by_app(the_draft(github), "Do better.")
        if request.method == "PATCH":
            github.push_to_draft(the_draft(github), {"price.py": "mine\n"})
        return None

    github.trouble = meanwhile
    _, said = work(github, start, factory)
    assert "not a fast forward" in said
    assert github.show("show", f"{the_draft(github).head}:price.py") == "mine\n"


# --- GitHub does not do what it should --------------------------------------------------------


@pytest.mark.parametrize(
    "path", ["/pulls", "/git/refs/heads/factory/.+", "/issues/2/comments", "/git/commits"]
)
def test_an_answer_that_is_lost_brings_nothing_twice(
    path: str, github: FakeGitHub, amp: FakeAmp, start: Start, factory: Path
) -> None:
    amp.agent = in_turn(attempts(), fixes(), fixes(REWORKED))
    github.lose_answer_to = path

    def reviews(request: Request) -> int | None:
        if "/reviews?" in request.path:
            pull = the_draft(github)
            if not pull.reviews:
                github.review_by_app(pull, "Do better.")
            elif pull.reviews[-1]["commit_id"] != pull.head:
                github.review_by_app(pull)
        return None

    github.trouble = reviews
    work(github, start, factory)
    pull = the_draft(github)
    assert github.lose_answer_to == ""
    assert not pull.draft
    assert len(subjects(github, pull)) == 3
    assert len(pull.said()) == 1
    assert len(amp.by_agents()) == 3


def is_mark(request: Request) -> bool:
    return request.body.startswith(b'{"query": "mutation')


def test_a_draft_that_became_ready_without_an_answer_is_ready(
    github: FakeGitHub, start: Start, factory: Path
) -> None:
    def meanwhile(request: Request) -> int | None:
        if "/reviews?" in request.path and not github.reviews():
            github.review_by_app(the_draft(github))
        if is_mark(request):
            the_draft(github).draft = False
            return 502
        return None

    github.trouble = meanwhile
    _, said = work(github, start, factory)
    assert "is ready. A new test fails" in said
    assert sum(map(is_mark, github.requests)) == 1


@pytest.mark.parametrize("kind", ["FORBIDDEN", "UNPROCESSABLE"])
def test_a_draft_that_github_does_not_make_ready_goes_to_a_person(
    kind: str, github: FakeGitHub, start: Start, factory: Path
) -> None:
    github.refuses_ready = kind
    when_drafted(github, github.review_by_app)
    issue, said = work(github, start, factory)
    assert issue.labels == ["bug", "ready-for-human"]
    assert "The review found nothing that must be fixed, but the draft cannot be marked" in said
    assert the_draft(github).draft


def test_it_goes_on_after_a_restart(
    github: FakeGitHub, amp: FakeAmp, start: Start, factory: Path
) -> None:
    amp.agent = in_turn(attempts(), fixes(), fixes(REWORKED))
    issue = github.open_issue(*RELEASE)
    for found in (["Do better."], []):
        count = 2 if found else 3
        with start(factory) as controller:
            controller.wait_until(lambda n=count: github.pulls and len(amp.by_agents()) == n)
            controller.wait_until(lambda: "no review of the draft" in controller.output())
        github.review_by_app(the_draft(github), *found)
    with start(factory) as controller:
        controller.wait_until(lambda: has_ended(issue))
    assert not the_draft(github).draft
    assert len(amp.by_agents()) == 3


def test_a_draft_that_cannot_be_opened_ends_the_work(
    github: FakeGitHub, start: Start, factory: Path
) -> None:
    github.trouble = lambda r: 422 if r.path.endswith("/git/refs") else None
    issue, said = work(github, start, factory)
    assert issue.labels == ["bug", "ready-for-human"]
    assert "No pull request was opened." in said


# --- What a factory can ask for ---------------------------------------------------------------


def replaced(old: str, new: str) -> Callable[[str], str]:
    def change(text: str) -> str:
        assert text.count(old) == 1
        return text.replace(old, new)

    return change


REVIEW = "blueprint.stages.review"
TO_REVIEW = "Fix what the review found.\n      to: review"


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        (
            replaced("        - stage: end\n          when: Nothing must be fixed.\n", ""),
            "end cannot be reached",
        ),
        (
            replaced("        - stage: rework", "        - stage: reproduce"),
            f"{REVIEW}.to: a stage with the proof 'reviewed' must lead to end and to one stage",
        ),
        (
            replaced("foreman\n      prompt: Wait", "implementer\n      prompt: Wait"),
            f"{REVIEW}.worker: must be the foreman",
        ),
        (
            replaced(TO_REVIEW, TO_REVIEW.replace("review", "end").replace("the end", "it")),
            "blueprint.stages.rework.to: what is reworked after a review needs another one",
        ),
        (
            replaced("      to: fix\n", "      to: review\n"),
            f"{REVIEW}.x-amp.proof: 'reviewed' needs a stage with the proof 'fixed' or 'built' on ",
        ),
    ],
)
def test_a_review_stage_that_makes_no_sense_is_refused(
    change: Callable[[str], str], reason: str, factory: Path, start: Start
) -> None:
    file = factory / "factory.yaml"
    file.write_text(change(file.read_text()))
    with start(factory) as controller:
        assert controller.process.wait(timeout=30) == 1
    assert reason in controller.output()


def test_rounds_of_rework_need_a_review(tmp_path: Path, start: Start) -> None:
    factory = shutil.copytree(EXAMPLES / "fix", tmp_path / "fix")
    file = factory / "factory.yaml"
    file.write_text(
        file.read_text().replace("x-amp:\n  test", "x-amp:\n  limits: {reworkRounds: 1}\n  test")
    )
    with start(factory) as controller:
        assert controller.process.wait(timeout=30) == 1
    assert "limits.reworkRounds: needs a stage with the proof 'reviewed'" in controller.output()


def test_the_stage_that_fixes_can_rework_as_well(
    github: FakeGitHub, amp: FakeAmp, start: Start, factory: Path
) -> None:
    file = factory / "factory.yaml"
    text = replaced("stage: rework", "stage: fix")(file.read_text())
    file.write_text(text.partition("    rework:\n")[0])
    amp.agent = in_turn(attempts(), fixes(), fixes(REWORKED))
    when_drafted(github, lambda pull: github.review_by_app(pull, "Do better."))
    issue = github.open_issue(*RELEASE)
    with start(factory) as controller:
        controller.wait_until(lambda: github.pulls and the_draft(github).said())
        github.review_by_app(the_draft(github))
        controller.wait_until(lambda: has_ended(issue))
    first, second = amp.tasks()[1:]
    assert "Do better." not in first
    assert "Do better." in second
    assert len(subjects(github, the_draft(github))) == 3


def test_a_pull_request_that_is_gone_ends_the_work(
    github: FakeGitHub, start: Start, factory: Path
) -> None:
    github.trouble = lambda r: 404 if r.path.endswith("/pulls/2") else None
    issue, said = work(github, start, factory)
    assert issue.labels == ["bug", "ready-for-human"]
    assert "stays a draft: it has no review yet." in said


def test_a_branch_that_is_set_back_does_not_become_ready(
    github: FakeGitHub, amp: FakeAmp, start: Start, factory: Path
) -> None:
    """The commit that is there then is the one whose review found something."""
    amp.agent = in_turn(attempts(), fixes(), fixes(REWORKED))
    when_drafted(github, lambda pull: github.review_by_app(pull, "Do better."))
    issue = github.open_issue(*RELEASE)
    with start(factory, "--max-review-hours", "0.001") as controller:
        controller.wait_until(lambda: github.pulls and the_draft(github).said())
        pull = the_draft(github)
        github.review_by_app(pull)
        pull.head = pull.reviews[0]["commit_id"]
        github.put(f"refs/heads/{pull.branch}", pull.head)
        controller.wait_until(lambda: has_ended(issue))
    assert pull.draft
    assert "is at an older commit than" in issue.said()[0]


def test_a_branch_that_github_shows_as_it_was_is_moved_to_the_same_commit(
    github: FakeGitHub, amp: FakeAmp, start: Start, factory: Path
) -> None:
    amp.agent = in_turn(attempts(), fixes(), fixes(REWORKED))
    old, moved = list[str](), list[str]()

    def meanwhile(request: Request) -> int | None:
        if "/reviews?" in request.path and not github.reviews():
            pull = the_draft(github)
            old.append(pull.head)
            github.review_by_app(pull, "Do better.")
        if request.method == "PATCH":
            moved.append(json.loads(request.body)["sha"])
            return 502 if len(moved) == 1 else None
        return None

    github.trouble = meanwhile
    issue = github.open_issue(*RELEASE)
    with start(factory) as controller:
        controller.wait_until(lambda: github.pulls and the_draft(github).said())
        github.review_by_app(the_draft(github))
        controller.wait_until(lambda: has_ended(issue))
    assert len(moved) == 2
    assert len(set(moved)) == 1
    made = [r for r in github.requests if r.method == "POST" and r.path.endswith("/git/commits")]
    assert len(made) == 3
    assert not the_draft(github).draft


@pytest.mark.parametrize(
    ("name", "status", "said"),
    [
        ("mock", 200, "answers with the mock model"),
        ("anthropic", 503, "AMP answered 503"),
        ("anthropic", 404, "AMP answered 404"),
    ],
)
def test_the_time_to_wait_does_not_count_while_no_reviewer_could_work(
    name: str,
    status: int,
    said: str,
    github: FakeGitHub,
    amp: FakeAmp,
    start: Start,
    factory: Path,
) -> None:
    def fails(_: Pull) -> None:
        amp.upstream, amp.upstream_status = {"name": name, "leaving": None}, status

    when_drafted(github, fails)
    issue = github.open_issue(*RELEASE)
    with start(factory, "--max-review-hours", "0.0003") as controller:
        controller.wait_until(lambda: said in controller.output())
        looks_again(github, controller, 20)
        assert issue.labels == ["bug", "in-progress"]
        amp.upstream, amp.upstream_status = {"name": "anthropic", "leaving": None}, 200
        controller.wait_until(lambda: has_ended(issue))
    assert "Nobody reviewed" in issue.said()[0]


def test_a_draft_that_github_never_marks_as_ready_goes_to_a_person_after_a_while(
    github: FakeGitHub, start: Start, factory: Path
) -> None:
    github.refuses_ready = "SOMETHING_NEW"
    when_drafted(github, github.review_by_app)
    issue, said = work(github, start, factory, "--max-review-hours", "0.0003")
    assert issue.labels == ["bug", "ready-for-human"]
    assert "the draft cannot be marked as ready" in said


def test_the_time_to_wait_begins_anew_after_a_stop(
    github: FakeGitHub, start: Start, factory: Path, state_dir: Path, amp: FakeAmp
) -> None:
    issue = github.open_issue(*RELEASE)
    hours = 4 / 3600
    with start(factory, "--max-review-hours", str(hours)) as controller:
        controller.wait_until(lambda: "no review of the draft" in controller.output())
        place = ["--state-dir", str(state_dir)]
        assert main(["stop", *place, "--amp-url", amp.url]) == 0
        controller.wait_until(lambda: "stopped by the operator" in controller.output())
        time.sleep(4.5)
        assert main(["resume", *place]) == 0
        looks_again(github, controller, 5)
        assert issue.labels == ["bug", "in-progress"]
        controller.wait_until(lambda: has_ended(issue))


def test_a_restart_before_the_branch_is_moved_makes_no_other_commit(
    github: FakeGitHub, amp: FakeAmp, start: Start, factory: Path
) -> None:
    amp.agent = in_turn(attempts(), fixes(), fixes(REWORKED))
    fails, asked = [True], list[str]()

    def meanwhile(request: Request) -> int | None:
        if "/reviews?" in request.path and not github.reviews():
            github.review_by_app(the_draft(github), "Do better.")
        if request.method == "PATCH":
            asked.append(json.loads(request.body)["sha"])
            return 502 if fails[0] else None
        return None

    github.trouble = meanwhile
    github.open_issue(*RELEASE)
    with start(factory) as controller:
        controller.wait_until(lambda: asked)
    fails[0] = False
    with start(factory) as controller:
        controller.wait_until(lambda: the_draft(github).said())
    made = [r for r in github.requests if r.method == "POST" and r.path.endswith("/git/commits")]
    assert len(made) == 3
    assert set(asked) == {the_draft(github).head}


def test_a_refusal_that_may_pass_is_not_waited_for_without_end(
    github: FakeGitHub, start: Start, factory: Path
) -> None:
    def meanwhile(request: Request) -> int | None:
        if "/reviews?" in request.path and not github.reviews():
            github.review_by_app(the_draft(github))
        return 502 if is_mark(request) else None

    github.trouble = meanwhile
    _, said = work(github, start, factory, "--max-review-hours", "0.0003")
    assert "the draft cannot be marked as ready" in said
