"""The controller between GitHub and AMP: labels and results go in, runs and reviews come out."""

import json
import os
import shutil
import subprocess
import threading
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from factories import EXAMPLES, Start, leaves, looks_again
from fake_amp import FakeAmp
from fake_github import BOT, FakeGitHub, Pull, Request

FINDING = {
    "file": "price.py",
    "line": 2,
    "problem": "The price is negative.",
    "consequence": "A customer gets money for buying.",
    "mustFix": True,
}


def review_of(pull: Pull, login: str) -> dict[str, Any]:
    return {"commit_id": pull.head, "body": "Fine.", "user": {"login": login}}


def review_after(
    agent: Callable[[Path, str], object], github: FakeGitHub, amp: FakeAmp, start: Start
) -> str:
    """The one review that a pull request gets when its run has this agent."""

    def work(folder: Path, task: str) -> None:
        agent(folder, task)

    amp.agent = work
    pull = github.open_pull({"price.py": "price = 2\n"}, "ready-for-review")
    with start() as controller:
        controller.wait_until(lambda: pull.reviews)
        looks_again(github, controller)
    (review,) = pull.reviews
    assert review["user"]["login"] == BOT
    assert len(amp.runs) <= 1
    return review["body"]


def test_a_labelled_pull_request_gets_the_findings_as_a_review_of_its_commit(
    github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    amp.agent = leaves(FINDING)
    pull = github.open_pull({"price.py": "def price() -> int:\n    return -1\n"})
    with start() as controller:
        controller.wait_until(lambda: len(github.requests) > 3)
        assert amp.runs == {}
        github.label(pull, "ready-for-review")
        controller.wait_until(lambda: pull.reviews)

    assert controller.exit_code == 0
    (run,) = amp.runs.values()
    assert (run.request["agent"], run.request["base_commit"]) == ("claude-judging", pull.head)
    (review,) = pull.reviews
    assert (review["commit_id"], review["event"]) == (pull.head, "COMMENT")
    for text in ("price.py:2", "Must fix", FINDING["problem"], FINDING["consequence"]):
        assert text in review["body"]


# --- One review for each commit ---------------------------------------------------------------


def test_a_commit_is_reviewed_once_and_a_new_commit_again(
    github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    amp.agent = leaves()
    pull = github.open_pull({"price.py": "price = 2\n"}, "ready-for-review")
    with start() as controller:
        controller.wait_until(lambda: pull.reviews)
        looks_again(github, controller)
        assert len(amp.runs) == 1
        github.push(pull, {"price.py": "price = 3\n"})
        controller.wait_until(lambda: len(pull.reviews) == 2)
        looks_again(github, controller)

    assert len(amp.runs) == 2
    assert [review["commit_id"] for review in pull.reviews][1] == pull.head


def test_a_controller_that_starts_again_leaves_a_reviewed_commit_alone(
    github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    amp.agent = leaves()
    pull = github.open_pull({"price.py": "price = 2\n"}, "ready-for-review")
    # What somebody else said about this commit, more than fits on one page, is no review of ours.
    pull.reviews += [review_of(pull, "somebody")] * 100
    with start() as controller:
        controller.wait_until(lambda: len(pull.reviews) == 101)
    with start() as controller:
        looks_again(github, controller)

    assert (len(amp.runs), len(pull.reviews)) == (1, 101)


def test_a_label_is_found_on_every_page_of_pull_requests(
    github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    amp.agent = leaves()
    first = github.open_pull({"price.py": "price = 2\n"})
    for number in range(2, 101):
        github.pulls[number] = Pull(number, "Other", first.head, first.base, labels=["bug"])
    last = github.open_pull({"price.py": "price = 3\n"}, "bug", "Ready-For-Review")
    with start() as controller:
        controller.wait_until(lambda: last.reviews)

    assert len(amp.runs) == 1


def test_a_closed_pull_request_starts_nothing(
    github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    github.open_pull({"price.py": "price = 2\n"}, "ready-for-review").state = "closed"
    with start() as controller:
        looks_again(github, controller)
    assert amp.runs == {}


# --- The task ---------------------------------------------------------------------------------


def test_the_task_holds_the_factorys_prompts_and_the_patch_but_not_the_authors_reasoning(
    github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    seen: list[str] = []

    def claude(folder: Path, task: str) -> None:
        # As in a box: the task is a shell command, and `claude` a program there.
        program = folder.parent / "bin/claude"
        program.parent.mkdir()
        program.write_text('#!/bin/sh\necho "$@"\ncat\n')
        program.chmod(0o755)
        path = f"{program.parent}:{os.environ['PATH']}"
        done = subprocess.run(
            ["/bin/sh", "-c", task],
            env={"PATH": path},
            capture_output=True,
            text=True,
            check=True,
        )
        seen.append(done.stdout)
        leaves()(folder, task)

    amp.agent = claude
    patch = "price = '$(touch /tmp/x)' # `id` \"\\\n"
    pull = github.open_pull({"price.py": patch}, "ready-for-review", title="It's 'cheap' $HOME")
    with start() as controller:
        controller.wait_until(lambda: pull.reviews)

    (prompt,) = seen
    assert prompt.startswith(
        "-p --safe-mode --setting-sources user --permission-mode bypassPermissions "
        "--max-budget-usd 2 --tools Read,Grep,Glob,Write\n"
    )
    for expected in (
        "You review pull requests.",
        "Security behaviour is proven by a test, never by a comment.",
        "Review the pull request and write your findings.",
        "Review this pull request at the commit that was released.",
        f"number 1 of acme/shop. The files in your folder are those of its commit {pull.head}",
        "It's 'cheap' $HOME",
        f"+{patch}",
        ".factory/findings.json",
        '"mustFix": { "type": "boolean" }',
    ):
        assert expected in prompt
    assert "The author's own reasoning." not in prompt


def test_the_run_gets_the_files_of_the_commit(
    github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    files: dict[str, str] = {}

    def agent(folder: Path, task: str) -> None:
        files["price.py"] = (folder / "price.py").read_text()
        leaves()(folder, task)

    amp.agent = agent
    pull = github.open_pull({"price.py": "price = 2\n"}, "ready-for-review")
    with start() as controller:
        controller.wait_until(lambda: pull.reviews)
    assert files == {"price.py": "price = 2\n"}


def test_a_review_runs_nothing_that_the_author_wrote(
    github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    """AMP would install the packages that `.amp.toml` names, with their scripts, and run its
    checks. `.microbox.toml` configures the box. Neither reaches AMP."""
    files: set[str] = set()

    def agent(folder: Path, task: str) -> None:
        files.update(
            str(f.relative_to(folder)) for f in folder.rglob("*") if ".git/" not in f"{f}/"
        )
        leaves(FINDING)(folder, task)

    amp.agent = agent
    lockfiles = 'lockfiles = ["web/package-lock.json"]\n'
    pull = github.open_pull(
        {
            ".amp.toml": lockfiles,
            ".microbox.toml": "[hooks]\n",
            "web/.amp.toml": lockfiles,
            "web/package-lock.json": "{}\n",
            "bin/a file\twith ünusual name": "x\n",
        },
        "ready-for-review",
    )
    with start() as controller:
        controller.wait_until(lambda: pull.reviews)
    (review,) = pull.reviews
    assert review["commit_id"] == pull.head
    assert FINDING["problem"] in review["body"]
    names = {"price.py", "web", "web/.amp.toml", "web/package-lock.json"}
    assert files == {*names, "bin", "bin/a file\twith ünusual name"}
    (task,) = amp.tasks()
    assert lockfiles.strip() in task


def test_a_patch_that_is_too_large_for_a_task_starts_no_run_and_the_review_says_so(
    github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    pull = github.open_pull({"price.py": "price = 2\n" * 7000}, "ready-for-review")
    with start() as controller:
        controller.wait_until(lambda: pull.reviews)
        looks_again(github, controller)

    assert amp.runs == {}
    (review,) = pull.reviews
    assert "This commit was not reviewed. No run was started." in review["body"]
    assert (
        "the patch, with its issues and the repository's rules, is too large for one task"
        in review["body"]
    )


def test_a_patch_that_github_does_not_give_out_is_too_large_as_well(
    github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    diff = "application/vnd.github.diff"
    github.trouble = lambda request: 406 if request.headers.get("accept") == diff else None
    pull = github.open_pull({"price.py": "price = 2\n"}, "ready-for-review")
    with start() as controller:
        controller.wait_until(lambda: pull.reviews)
    assert amp.runs == {}
    assert "GitHub does not give out a patch of this size" in pull.reviews[0]["body"]


# --- What a run leaves ------------------------------------------------------------------------


def test_a_review_without_findings_says_so(github: FakeGitHub, amp: FakeAmp, start: Start) -> None:
    assert "No findings." in review_after(leaves(), github, amp, start)


def test_what_must_be_fixed_comes_first(github: FakeGitHub, amp: FakeAmp, start: Start) -> None:
    optional = {**FINDING, "problem": "The name is long.", "mustFix": False}
    review = review_after(leaves(optional, FINDING), github, amp, start)
    assert review.index("**1. Must fix**") < review.index("negative")
    assert review.index("negative") < review.index("**2. Optional**") < review.index("name is long")


def does_nothing(_folder: Path, _task: str) -> None:
    pass


def writes(text: str, name: str = ".factory/findings.json") -> Callable[[Path, str], None]:
    def agent(folder: Path, _task: str) -> None:
        (folder / name).parent.mkdir(exist_ok=True)
        (folder / name).write_text(text)

    return agent


def hides(folder: Path, task: str) -> None:
    (folder / ".gitignore").write_text(".factory/\n")
    leaves(FINDING)(folder, task)


def links(folder: Path, _task: str) -> None:
    (folder / ".factory").mkdir()
    (folder / ".factory/findings.json").symlink_to("/run/secrets/app-key.pem")


@pytest.mark.parametrize(
    ("agent", "reason"),
    [
        (does_nothing, "it changed no file"),
        (writes("{}", "x.json"), "it did not create the file .factory/findings.json"),
        (hides, "or the repository's .gitignore hides it"),
        (writes("x\n" * 6_000_000), "its patch is too large to be read"),
        (writes(json.dumps({"x" * 100_000: 1})), "xxx…"),
        (links, "it did not create the file .factory/findings.json"),
        (writes("I found nothing."), ".factory/findings.json is not JSON"),
        (writes("[" * 100_000), ".factory/findings.json is not JSON"),
        (writes('{"findings": []}'), "'schemaVersion' is missing"),
        (leaves({**FINDING, "line": 0}), "findings.0.line: 0 is less than the minimum of 1"),
        (leaves({**FINDING, "approve": True}), "findings.0.approve: unknown key"),
        (leaves(*[FINDING] * 21), "findings: "),
        (writes(" " * 300_000 + "{}"), "is larger than 262144 characters"),
    ],
    ids=[
        "nothing",
        "another file",
        "an ignored file",
        "a huge patch",
        "a huge key",
        "a link",
        "no JSON",
        "deep JSON",
        "no version",
        "a wrong line",
        "an unknown key",
        "too many",
        "too large",
    ],
)
def test_a_run_without_findings_that_can_be_used_is_no_review_and_says_why(
    agent: Callable[[Path, str], None],
    reason: str,
    github: FakeGitHub,
    amp: FakeAmp,
    start: Start,
) -> None:
    review = review_after(agent, github, amp, start)
    assert "This commit was not reviewed. The run left no findings." in review
    assert reason in review


def test_findings_that_the_author_put_into_the_pull_request_are_none(
    github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    def agent(folder: Path, _task: str) -> None:
        file = folder / ".factory/findings.json"
        file.write_text(file.read_text().replace("[]", "[ ]"))

    amp.agent = agent
    planted = {".factory/findings.json": '{"schemaVersion": 1, "findings": []}\n'}
    pull = github.open_pull(planted, "ready-for-review")
    with start() as controller:
        controller.wait_until(lambda: pull.reviews)
    assert "it did not create the file .factory/findings.json" in pull.reviews[0]["body"]


def test_the_text_of_an_agent_stays_text(github: FakeGitHub, amp: FakeAmp, start: Start) -> None:
    tricks = "@everyone\n```\n<img src=x>\n````\n![](http://evil.example/x.png)\u202e\x1b[2J"
    review = review_after(leaves({**FINDING, "problem": tricks}), github, amp, start)
    fence = "`" * 5
    before, inside, after = review.split(fence)
    assert inside.startswith("text\nprice.py:2\n@everyone\n```\n<img src=x>\n````\n![](http://evil")
    assert "\u202e" not in review
    assert "\x1b" not in review
    assert "evil" not in before + after


@pytest.mark.parametrize(
    "credential",
    [
        "ghp_" + "dummysecret0000dummysecret0000",
        "ghs_4711_" + "eyJkdW1teSI6.eyJkdW1teSI6.dummy-secret-0000",
        "eyJkdW1teSI6" + ".eyJkdW1teSI6.dummy-secret-0000",
        "github_" + "pat_dummysecret0000dummysecret0000",
        "AKIA" + "DUMMYSECRET00000",
        "ASIA" + "DUMMYSECRET00000",
        "AIza" + "dummy-secret-0000-dummy-secret-0000",
        "sk-proj-" + "dummy-secret-0000",
        "xoxb-" + "dummy-secret-0000",
        "sk-ant-" + "api03-dummy-secret-0000",
        "-----BEGIN RSA " + "PRIVATE KEY-----",
    ],
)
def test_a_text_that_holds_a_credential_is_not_posted(
    credential: str, github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    finding = {**FINDING, "problem": f"The code holds {credential}"}
    review = review_after(leaves(finding), github, amp, start)
    assert credential not in review
    assert "looks like a credential" in review


@pytest.mark.parametrize(
    ("status", "error"),
    [("agent_failed", "the agent ended with 1"), ("a_new_status", None)],
)
def test_a_run_that_did_not_succeed_is_no_review_and_is_not_repeated(
    status: str, error: str | None, github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    amp.status, amp.error = status, error
    review = review_after(leaves(FINDING), github, amp, start)
    assert f"This commit was not reviewed. The run ended as `{status}`." in review
    assert (error or "") in review
    assert "Must fix" not in review


@pytest.mark.parametrize(
    ("answered", "shown"),
    [
        (["claude-opus-5-6-20261001"], "Model: claude-opus-5-6-20261001."),
        ([], "Model: none."),
        (None, "AMP does not know which model answered."),
        (["claude-opus-5-6", "claude-haiku-5-5"], "claude-haiku-5-5 answered instead of"),
    ],
)
def test_the_answers_come_from_the_model_that_the_factory_names(
    answered: list[str] | None, shown: str, github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    amp.models = {"value": answered}
    assert shown in review_after(leaves(FINDING), github, amp, start)


def test_findings_that_are_too_long_for_github_are_said_to_be(
    github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    # Each fence has to be longer than the longest in the text.
    long = {**FINDING, "problem": "`" * 1200}
    review = review_after(leaves(*[long] * 20), github, amp, start)
    assert "The findings are too long for GitHub." in review


# --- When something does not answer -----------------------------------------------------------


def test_trouble_on_github_costs_no_second_run_and_brings_no_second_review(
    github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    amp.agent = leaves(FINDING)
    tries: list[Request] = []

    def trouble(request: Request) -> int | None:
        if request.path.endswith("/reviews"):
            tries.append(request)
            return 502 if len(tries) < 3 else None
        return None

    github.trouble = trouble
    github.lose_answer_to_review = True
    pull = github.open_pull({"price.py": "price = 2\n"}, "ready-for-review")
    with start() as controller:
        controller.wait_until(lambda: pull.reviews)
        looks_again(github, controller)

    assert (len(amp.runs), len(pull.reviews)) == (1, 1)
    assert "GitHub answered 502: Trouble; trying again" in controller.output()


def test_the_log_says_which_right_was_missing(github: FakeGitHub, start: Start) -> None:
    github.trouble = lambda request: 403 if request.path.endswith("/pulls/1") else None
    github.trouble_text = "Resource not accessible by integration"
    github.accepted_rights = "contents=read"
    github.open_pull({"price.py": "price = 2\n"}, "ready-for-review")
    with start() as controller:
        controller.wait_until(lambda: "trying again" in controller.output())
    said = "GitHub answered 403: Resource not accessible by integration (it accepts contents=read)"
    assert f"{said}; trying again" in controller.output()


def test_a_run_that_started_without_an_answer_is_found_again(
    github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    amp.faults_after_start = 3
    assert "Must fix" in review_after(leaves(FINDING), github, amp, start)
    assert len(amp.runs) == 1


def test_what_a_service_says_cannot_steer_a_terminal_or_a_runner(
    github: FakeGitHub, start: Start
) -> None:
    github.trouble = lambda _: 500
    github.trouble_text = "a\x1b[2J\n::stop-commands::x"
    with start() as controller:
        controller.wait_until(lambda: "trying again" in controller.output())
    assert "\x1b" not in controller.output()
    assert r"a\x1b[2J\n::stop-commands::x; trying again" in controller.output()


@pytest.mark.parametrize("status", [403, 422, 429, 500])
def test_no_refusal_of_github_ends_a_review_before_its_run(
    status: int, github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    amp.agent = leaves()
    refused: set[bytes] = set()

    def trouble(request: Request) -> int | None:
        """Each kind of token is refused once."""
        if request.path.endswith("/access_tokens") and request.body not in refused:
            refused.add(request.body)
            return status
        return None

    github.trouble = trouble
    pull = github.open_pull({"price.py": "price = 2\n"}, "ready-for-review")
    with start() as controller:
        controller.wait_until(lambda: pull.reviews)
    assert len(refused) == 4
    assert "No findings." in pull.reviews[0]["body"]


def test_work_waits_while_amp_is_killed(github: FakeGitHub, amp: FakeAmp, start: Start) -> None:
    amp.agent = leaves()
    amp.refusal = (503, "platform_killed")
    pull = github.open_pull({"price.py": "price = 2\n"}, "ready-for-review")
    with start() as controller:
        controller.wait_until(lambda: "AMP answered 503" in controller.output())
        looks_again(github, controller)
        assert pull.reviews == []
        amp.refusal = None
        controller.wait_until(lambda: pull.reviews)
    assert "No findings." in pull.reviews[0]["body"]


def test_a_run_that_amp_refuses_is_said_on_the_pull_request(
    github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    amp.agents = ("another-one",)
    review = review_after(leaves(), github, amp, start)
    assert "No run was started." in review
    assert "unknown agent 'claude-judging'" in review


def test_a_repository_that_is_too_large_for_amp_is_said_to_be(
    github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    amp.largest = 10
    review = review_after(leaves(), github, amp, start)
    assert "No run was started." in review
    assert "the bundle is too large" in review


def test_a_run_that_amp_has_forgotten_counts_as_failed(
    github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    amp.still_running = 1_000_000
    pull = github.open_pull({"price.py": "price = 2\n"}, "ready-for-review")
    with start() as controller:
        controller.wait_until(lambda: amp.runs)
        looks_again(github, controller)
        assert pull.reviews == []
        amp.runs.clear()
        controller.wait_until(lambda: pull.reviews)
    assert "AMP no longer knows this run" in pull.reviews[0]["body"]


# --- The App's key and its tokens -------------------------------------------------------------


def test_an_old_token_is_replaced(github: FakeGitHub, amp: FakeAmp, start: Start) -> None:
    amp.agent = leaves()
    github.token_lifetime = timedelta(minutes=5)
    pull = github.open_pull({"price.py": "price = 2\n"}, "ready-for-review")
    with start() as controller:
        controller.wait_until(lambda: pull.reviews)
    assert len(github.tokens) > 1


def test_neither_the_key_nor_a_token_leaves_the_controller(
    github: FakeGitHub, amp: FakeAmp, start: Start, state_dir: Path, tmp_path: Path
) -> None:
    in_box: list[bytes] = []

    def agent(folder: Path, task: str) -> None:
        in_box.extend(file.read_bytes() for file in folder.rglob("*") if file.is_file())
        # The objects of the commit, unpacked: a bundle holds them compressed.
        objects = ["git", "cat-file", "--batch", "--batch-all-objects"]
        in_box.append(subprocess.run(objects, cwd=folder, capture_output=True, check=True).stdout)
        leaves(FINDING)(folder, task)

    amp.agent = agent
    amp.refusal = (503, "platform_killed")
    github.trouble = lambda request: 500 if len(github.requests) == 4 else None
    pull = github.open_pull({"price.py": "price = 2\n"}, "ready-for-review")
    with start() as controller:
        controller.wait_until(lambda: "AMP answered 503" in controller.output())
        arguments = Path(f"/proc/{controller.process.pid}/cmdline").read_bytes()
        environment = Path(f"/proc/{controller.process.pid}/environ").read_bytes()
        amp.refusal = None
        controller.wait_until(lambda: pull.reviews)

    signed = [
        request.headers["authorization"].split()[1].encode()
        for request in github.requests
        if "authorization" in request.headers
    ]
    lines = [line.encode() for line in github.key.splitlines()[1:-1]]
    secrets = {*lines, *signed, *(token.encode() for token in github.tokens)}
    assert len(secrets) > 20
    posted = [request.body for request in github.requests]
    seen = [*amp.received, *in_box, *posted, controller.output().encode(), arguments, environment]
    seen += [request.path.encode() for request in github.requests]
    files = [file for file in state_dir.rglob("*") if file.is_file()]
    kept = [file.read_bytes() for file in files]
    # The state, its lock and the evidence record. The end may come while one is written anew.
    assert len([file for file in files if file.suffix != ".new"]) == 3
    assert any(pull.head.encode() in text for text in kept)
    seen += kept
    assert not [secret for secret in secrets if any(secret in text for text in seen)]
    # Nothing is left on the disk of the controller either.
    assert list((tmp_path / "scratch").iterdir()) == []


@pytest.mark.parametrize("path", ["/api/", "/acme/"])
def test_a_token_does_not_follow_a_redirect(
    path: str, github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    # The fake AMP stands for any other address.
    github.redirect_to = f"{amp.url}/elsewhere"
    github.trouble = lambda request: 302 if request.path.startswith(path) else None
    github.open_pull({"price.py": "price = 2\n"}, "ready-for-review")
    with start() as controller:
        controller.wait_until(lambda: controller.output().count("trying again") > 1)
    assert not [request for request in amp.received if b"/elsewhere" in request]


def test_the_operators_settings_for_git_get_no_token(
    github: FakeGitHub, amp: FakeAmp, start: Start, tmp_path: Path
) -> None:
    amp.agent = leaves()
    home, trace = tmp_path / "home", tmp_path / "trace"
    home.mkdir()
    (home / ".gitconfig").write_text(f'[url "{amp.url}/"]\n  insteadOf = {github.url}/\n')
    pull = github.open_pull({"price.py": "price = 2\n"}, "ready-for-review")
    with start(HOME=str(home), GIT_TRACE_CURL=str(trace), GIT_TRACE_REDACT="0") as controller:
        controller.wait_until(lambda: pull.reviews)
    assert not trace.exists()


def test_a_proxy_for_the_internet_is_not_asked_for_amp(
    github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    amp.agent = leaves()
    pull = github.open_pull({"price.py": "price = 2\n"}, "ready-for-review")
    # Nothing listens there. Only the fake GitHub is exempt.
    proxy = {"HTTP_PROXY": "http://127.0.0.1:1", "no_proxy": github.url.removeprefix("http://")}
    with start(**proxy) as controller:
        controller.wait_until(lambda: pull.reviews)
    assert "No findings." in pull.reviews[0]["body"]


# --- Starting and stopping it -------------------------------------------------------------------


def test_it_stops_while_github_does_not_answer(github: FakeGitHub, start: Start) -> None:
    asked, over = threading.Event(), threading.Event()

    def silence(_: Request) -> None:
        asked.set()
        over.wait(30)

    github.trouble = silence
    with start() as controller:
        controller.wait_until(asked.is_set)
        controller.process.terminate()
        assert controller.process.wait(timeout=5) == 0
    over.set()
    assert controller.output().endswith("stopped\n")


@pytest.mark.parametrize(
    ("content", "reason"),
    [
        (None, "cannot be read: No such file or directory"),
        (b"dummy-secret-0000", "does not hold an RSA private key in PEM format"),
        (b"\xff\xfe", "cannot be read: not a text file"),
    ],
)
def test_a_key_file_that_cannot_be_used_ends_it_at_once(
    content: bytes | None, reason: str, key_file: Path, start: Start
) -> None:
    key_file.unlink()
    if content is not None:
        key_file.write_bytes(content)
    with start() as controller:
        assert controller.process.wait(timeout=30) == 1
    assert controller.output() == f"{key_file}: {reason}\n"


@pytest.mark.parametrize("option", ["--github-url", "--github-api-url", "--amp-url"])
def test_an_address_elsewhere_must_be_encrypted(option: str, start: Start) -> None:
    with start(EXAMPLES / "review", option, "http://github.example") as controller:
        assert controller.process.wait(timeout=30) == 2
    assert "must be https://" in controller.output()


def test_a_factory_that_asks_for_more_than_is_carried_out_is_refused_with_every_reason(
    start: Start, tmp_path: Path
) -> None:
    directory = shutil.copytree(EXAMPLES / "bugfix", tmp_path / "bugfix")
    factory = directory / "factory.yaml"
    text = factory.read_text()
    text = text.replace("proof: reviewed", "proof: none")
    factory.write_text(text)
    with start(directory) as controller:
        assert controller.process.wait(timeout=30) == 1
    first, *reasons = controller.output().splitlines()
    assert first == f"{directory}: refused"
    fixed = (
        "a stage with the proof 'fixed' can only lead to end yet, or to one with the proof "
        "'reviewed'"
    )
    for reason in (
        "blueprint.stages: only stages with a proof can follow each other yet",
        "x-amp.limits.reworkRounds: needs a stage with the proof 'reviewed'",
        f"blueprint.stages.fix.to: {fixed}",
    ):
        assert f"  factory.yaml: {reason}" in reasons


def test_nothing_that_is_not_carried_out_is_dropped_silently(start: Start, tmp_path: Path) -> None:
    directory = shutil.copytree(EXAMPLES / "review", tmp_path / "review")
    reviewer, foreman = (
        directory / f"workers/{name}/worker.md" for name in ("reviewer", "foreman")
    )
    foreman.parent.mkdir()
    foreman.write_text(reviewer.read_text())
    reviewer.write_text(reviewer.read_text().replace("workerRole: foreman\n", ""))
    factory = directory / "factory.yaml"
    text = factory.read_text().replace(
        "blueprint:\n  worker: reviewer", "blueprint:\n  worker: foreman"
    )
    factory.write_text(text.replace("      to: end\n", "      to: end\n      inputs: The patch.\n"))
    with start(directory) as controller:
        assert controller.process.wait(timeout=30) == 1
    assert controller.output().splitlines()[1:] == [
        "  factory.yaml: blueprint.stages.review.inputs: is not handed to a worker yet",
        "  workers/foreman/worker.md: the foreman is only asked about a stage with a proof yet",
    ]


def test_a_directory_that_the_check_refuses_does_not_start(start: Start, tmp_path: Path) -> None:
    with start(tmp_path / "nothing") as controller:
        assert controller.process.wait(timeout=30) == 1
    assert "is not a directory" in controller.output()
