"""An issue about a bug gets a test that provably fails because of it, or a question
(docs/controller.md, docs/adr/0003-proof-of-a-bug-fix.md)."""

import json
import re
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from factories import (
    EXAMPLES,
    FAILING,
    SHOP,
    Start,
    attempts,
    looks_again,
    nothing,
    unit_test,
)
from fake_amp import FakeAmp
from fake_github import FakeGitHub, Item, Request

FOREVER = 1_000_000
FACTORY = EXAMPLES / "reproduce"
RELEASE = "bug", "ready-for-factory"


@pytest.fixture(autouse=True)
def shop(github: FakeGitHub, amp: FakeAmp) -> None:
    github.push_main(SHOP)
    amp.agent = attempts()


def another_factory(folder: Path, *changes: tuple[str, str]) -> Path:
    """The example with these changes to its factory.yaml."""
    copy = shutil.copytree(FACTORY, folder / "factory")
    text = (copy / "factory.yaml").read_text()
    for old, new in changes:
        assert old in text
        text = text.replace(old, new)
    (copy / "factory.yaml").write_text(text)
    return copy


def has_ended(issue: Item) -> bool:
    return bool({"needs-info", "ready-for-human"} & set(issue.labels))


def said_about_an_issue(
    github: FakeGitHub, start: Start, label: str, factory: Path = FACTORY
) -> str:
    """The one comment that a released issue gets, which has this label then."""
    issue = github.open_issue(*RELEASE)
    with start(factory) as controller:
        controller.wait_until(lambda: has_ended(issue))
        looks_again(github, controller)
    assert issue.labels == ["bug", label]
    (said,) = issue.said()
    return said


def agents(amp: FakeAmp) -> list[str]:
    return [run.request["agent"] for run in amp.runs.values()]


# --- A bug that is reproduced -----------------------------------------------------------------


def test_a_released_bug_gets_a_test_that_fails_because_of_it(
    github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    amp.still_running = FOREVER
    issue = github.open_issue(*RELEASE)
    with start(FACTORY) as controller:
        controller.wait_until(lambda: amp.runs)
        looks_again(github, controller)
        # First the checks alone, without a model.
        assert agents(amp) == ["scripted"]
        assert issue.labels == ["bug", "in-progress"]
        end_runs(amp)
        controller.wait_until(lambda: len(amp.runs) == 2)
        looks_again(github, controller)
        assert issue.labels == ["bug", "in-progress"]
        assert issue.said() == []
        end_runs(amp)
        controller.wait_until(lambda: has_ended(issue))
        looks_again(github, controller)

    assert agents(amp) == ["scripted", "claude-implementing"]
    assert {run.request["base_commit"] for run in amp.runs.values()} == {github.main}
    assert issue.labels == ["bug", "ready-for-human"]
    (said,) = issue.said()
    for text in (
        "The bug is reproduced",
        "test_price_is_two",
        "+        self.assertEqual(price(), 2)",
        "lint: passed\ntests: failed",
        "AssertionError: 1 != 2",
        "Called price() and got 1.",
        github.main,
        "Model: claude-sonnet-5-6.",
    ):
        assert text in said
    assert "reproduction.json" not in said
    assert "Which price did you expect?" not in said


def end_runs(amp: FakeAmp) -> None:
    for run in list(amp.runs.values()):
        run.still_running = 0


def test_the_task_says_what_counts(github: FakeGitHub, amp: FakeAmp, start: Start) -> None:
    said_about_an_issue(github, start, "ready-for-human")
    (task,) = amp.tasks()
    for text in (
        "You write tests.",
        "Write one test that fails because of the bug.",
        "Change nothing but files that match tests/**",
        ".factory/reproduction.json",
        '"question": {',
    ):
        assert text in task


@pytest.mark.parametrize(
    ("patterns", "file"),
    [
        ('["packages/*/tests/**"]', "packages/shop/tests/a/b.py"),
        ('["**/test_*.py"]', "test_a file.py"),
        ('["**/test_*.py"]', "web/deep/test_ünï\tcode.py"),
        ('["spec/**/unit/*.py"]', "spec/unit/test_price.py"),
    ],
)
def test_the_factory_says_where_tests_are(
    patterns: str, file: str, github: FakeGitHub, amp: FakeAmp, start: Start, tmp_path: Path
) -> None:
    config = "[checks]\ntests = \"PYTHONPATH=. python3 '%s'\"\n"
    main = 'if __name__ == "__main__":\n    unittest.main()\n'
    # On the start commit the file is a test already, and an empty one.
    github.push_main({".amp.toml": config % file, file: "pass\n"})
    amp.agent = attempts({file: f"{FAILING}\n\n{main}"})
    factory = another_factory(tmp_path, ('["tests/**"]', patterns))
    assert "The bug is reproduced" in said_about_an_issue(github, start, "ready-for-human", factory)


def test_colors_around_the_name_of_the_test_do_not_hide_it(
    github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    check = (
        r"! grep -q two tests/*.py || { printf 'FAIL \\033[31mtest_price_is_two\\033[0m'; false; }"
    )
    github.push_main({".amp.toml": f'[checks]\ntests = "{check}"\n'})
    said = said_about_an_issue(github, start, "ready-for-human")
    assert "The bug is reproduced" in said
    assert "FAIL test_price_is_two" in said


# --- The baseline -----------------------------------------------------------------------------


def test_a_check_that_is_red_already_ends_it_before_any_model_is_asked(
    github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    github.push_main({"tests/test_old.py": FAILING})
    said = said_about_an_issue(github, start, "ready-for-human")
    assert agents(amp) == ["scripted"]
    assert "do not pass on this commit" in said
    assert "tests: failed" in said
    assert "AssertionError: 1 != 2" in said


@pytest.mark.parametrize(
    "config", ["", '[toolchains]\npython = "3.13.18"\n'], ids=["empty", "without checks"]
)
def test_a_repository_without_checks_is_refused(
    config: str, github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    github.push_main({".amp.toml": config})
    said = said_about_an_issue(github, start, "ready-for-human")
    assert "This repository has no checks in its `.amp.toml`" in said
    assert agents(amp) == ["scripted"]


def test_a_repository_that_hides_the_factorys_files_is_told_so(
    github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    github.push_main({".gitignore": ".factory/\n"})
    said = said_about_an_issue(github, start, "ready-for-human")
    assert ".gitignore hides .factory/" in said
    assert agents(amp) == ["scripted"]


@pytest.mark.parametrize("result", ["error", "timed_out", "a_new_result"])
def test_checks_that_did_not_come_to_an_end_are_no_baseline_and_run_again_for_the_next(
    result: str, github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    amp.results = {"lint": result}
    assert f"lint: {result}" in said_about_an_issue(github, start, "ready-for-human")
    amp.results = {}
    assert "The bug is reproduced" in said_about_an_issue(github, start, "ready-for-human")
    assert agents(amp) == ["scripted", "scripted", "claude-implementing"]


@pytest.mark.parametrize("end", ["true", "false"], ids=["passed", "failed"])
def test_checks_that_print_too_much_end_it_before_any_model_is_asked(
    end: str, github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    check = f"head -c 11000000 /dev/zero | tr '\\\\0' x; {end}"
    github.push_main({".amp.toml": f'[checks]\nloud = "{check}"\n'})
    said = said_about_an_issue(github, start, "ready-for-human")
    assert "What the repository's checks printed is too large to be read" in said
    assert f"loud: {'passed' if end == 'true' else 'failed'}" in said
    assert agents(amp) == ["scripted"]


def test_a_run_for_the_checks_that_fails_is_said_to_have(
    github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    amp.scripted_status, amp.error = "policy_rejected", ".amp.toml: unknown key"
    said = said_about_an_issue(github, start, "ready-for-human")
    assert "ended as `policy_rejected`" in said
    assert "unknown key" in said


def test_one_baseline_serves_every_issue_on_a_commit_also_after_a_restart(
    github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    amp.still_running = FOREVER
    issues = [github.open_issue(*RELEASE) for _ in range(2)]
    with start(FACTORY) as controller:
        controller.wait_until(lambda: all("in-progress" in issue.labels for issue in issues))
        looks_again(github, controller)
        assert agents(amp) == ["scripted"]
        amp.still_running = 0
        end_runs(amp)
        controller.wait_until(lambda: all(map(has_ended, issues)))
    said_about_an_issue(github, start, "ready-for-human")
    assert agents(amp) == ["scripted", *["claude-implementing"] * 3]
    # Another commit needs one of its own.
    github.push_main({"README.md": "The shop.\n"})
    said_about_an_issue(github, start, "ready-for-human")
    assert agents(amp).count("scripted") == 2


def test_a_red_baseline_is_kept_until_somebody_releases_the_issue_again(
    github: FakeGitHub, amp: FakeAmp, start: Start, state_dir: Path
) -> None:
    amp.results = {"tests": "failed"}
    first, second = (github.open_issue(*RELEASE) for _ in range(2))
    with start(FACTORY) as controller:
        controller.wait_until(lambda: has_ended(first) and has_ended(second))
        assert agents(amp) == ["scripted"]
        assert "do not pass on this commit" in second.said()[0]
    # The fake GitHub's clock is half an hour behind.
    state = state_dir / "state.json"
    old = re.sub(r'"ended_at": "[^"]+"', '"ended_at": "2020-01-01T00:00:00Z"', state.read_text())
    state.write_text(old)
    amp.results = {}
    github.unlabel(first, "ready-for-human")
    github.label(first, "ready-for-factory")
    with start(FACTORY) as controller:
        controller.wait_until(lambda: len(first.said()) == 2)
    assert "The bug is reproduced" in first.said()[1]


# --- What is no proof -------------------------------------------------------------------------


def test_a_test_that_passes_proves_nothing_and_the_issue_gets_the_question(
    github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    passing = unit_test("test_price_is_two", "self.assertEqual(price(), 1)")
    amp.agent = attempts({"tests/test_price.py": passing})
    said = said_about_an_issue(github, start, "needs-info")
    assert "could not be reproduced" in said
    assert "it passes on this commit" in said
    assert "Called price() and got 1." in said
    assert "Which price did you expect?" in said
    assert "+        self.assertEqual(price(), 1)" in said


def test_a_bug_that_the_agent_cannot_reproduce_leads_to_its_question(
    github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    amp.agent = attempts({}, test=None, question="@everyone, which <b>shop</b>?")
    said = said_about_an_issue(github, start, "needs-info")
    assert "could not be reproduced" in said
    assert "Called price() and got 1." in said
    assert "```text\n@everyone, which <b>shop</b>?\n```" in said
    assert "`ready-for-factory`" in said


@pytest.mark.parametrize(
    ("files", "reason", "named"),
    [
        ({"price.py": "def price() -> int:\n    return 2\n"}, "no tests", "price.py"),
        ({"web/tests/test_x.py": "pass\n"}, "no tests", "web/tests/test_x.py"),
        ({"testsuite.py": "pass\n"}, "no tests", "testsuite.py"),
        ({"tests/golden/price.txt": "2\n"}, "protected files", "tests/golden/price.txt"),
        ({"tests/package.json": "{}\n"}, "protected files", "tests/package.json"),
        ({"tests/requirements-dev.txt": "x\n"}, "protected files", "tests/requirements-dev.txt"),
        ({".github/workflows/ci.yml": "{}\n"}, "protected files", ".github/workflows/ci.yml"),
        ({".amp.toml": "[checks]\n"}, "protected files", ".amp.toml"),
    ],
)
def test_a_patch_that_touches_more_than_tests_is_no_proof(
    files: dict[str, str],
    reason: str,
    named: str,
    github: FakeGitHub,
    amp: FakeAmp,
    start: Start,
) -> None:
    amp.agent = attempts({"tests/test_price.py": FAILING, **files})
    said = said_about_an_issue(github, start, "ready-for-human")
    assert "The bug is not proven." in said
    assert f"touches {reason}" in said or f"touches files that are {reason}" in said
    assert f"```text\n{named}\n```" in said


def deletes(folder: Path) -> None:
    (folder / "price.py").unlink()


def renames(folder: Path) -> None:
    (folder / "price.py").rename(folder / "tests/price.py")


def makes_executable(folder: Path) -> None:
    (folder / "price.py").chmod(0o755)


def makes_binary(folder: Path) -> None:
    (folder / "price.py").write_bytes(bytes(range(256)))


@pytest.mark.parametrize("change", [deletes, renames, makes_executable, makes_binary])
def test_every_way_to_touch_a_file_counts(
    change: Callable[[Path], None], github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    def agent(folder: Path, task: str) -> None:
        attempts()(folder, task)
        change(folder)

    amp.agent = agent
    said = said_about_an_issue(github, start, "ready-for-human")
    assert "touches files that are no tests" in said
    assert "```text\nprice.py\n```" in said


def test_a_check_that_fails_for_something_else_is_no_proof(
    github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    passing = unit_test("test_price_is_two", "self.assertEqual(price(), 1)")
    amp.agent = attempts({"tests/test_price.py": passing, "tests/test_bad.py": "import nothing\n"})
    said = said_about_an_issue(github, start, "ready-for-human")
    assert "does not say that the new test failed" in said
    assert "No module named 'nothing'" in said


@pytest.mark.parametrize("result", ["error", "timed_out", "a_new_result"])
def test_a_check_that_did_not_come_to_an_end_spoils_the_proof(
    result: str, github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    def agent(folder: Path, task: str) -> None:
        attempts()(folder, task)
        amp.results = {"lint": result}

    amp.agent = agent
    said = said_about_an_issue(github, start, "ready-for-human")
    assert "did not come to an end" in said
    assert f"lint: {result}\ntests: failed" in said


@pytest.mark.parametrize(
    ("name", "files"),
    [
        ("test_open", {"tests/test_shop.py": SHOP["tests/test_shop.py"].replace("pass", "1 / 0")}),
        ("test_price", None),
        ("FAILED", None),
    ],
    ids=["an old test", "a part of the name", "another word"],
)
def test_the_name_has_to_be_that_of_a_new_test(
    name: str,
    files: dict[str, str] | None,
    github: FakeGitHub,
    amp: FakeAmp,
    start: Start,
) -> None:
    amp.agent = attempts(files, test=name)
    said = said_about_an_issue(github, start, "ready-for-human")
    assert "adds no test with the name that the agent gave" in said


def no_answer(folder: Path, _task: str) -> None:
    (folder / "tests/test_price.py").write_text(FAILING)


@pytest.mark.parametrize(
    ("agent", "reason"),
    [
        (no_answer, "it did not create the file .factory/reproduction.json"),
        (nothing, "it did not create the file .factory/reproduction.json"),
        (attempts(question=" "), "question: "),
        (attempts(merge=True), "merge: unknown key"),
        (attempts(tried="\ud800"), "holds a character that does not exist"),
    ],
)
def test_a_run_that_does_not_say_what_came_of_it_is_no_proof(
    agent: Callable[[Path, str], None],
    reason: str,
    github: FakeGitHub,
    amp: FakeAmp,
    start: Start,
) -> None:
    amp.agent = agent
    said = said_about_an_issue(github, start, "ready-for-human")
    assert "The bug is not proven." in said
    assert reason in said


def test_a_run_that_did_not_succeed_goes_to_a_person(
    github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    amp.status, amp.error = "limit_reached", "the time is up"
    said = said_about_an_issue(github, start, "ready-for-human")
    assert "ended as `limit_reached`" in said
    assert "the time is up" in said


def test_another_model_than_the_factorys_proves_nothing(
    github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    amp.models = {"value": ["claude-haiku-5-5"]}
    said = said_about_an_issue(github, start, "ready-for-human")
    assert "claude-haiku-5-5 answered instead of claude-sonnet-5-6" in said


def test_a_credential_in_what_the_agent_says_is_not_posted(
    github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    secret = "ghp_" + "dummysecret0000dummysecret0000"
    amp.agent = attempts(tried=f"I found {secret}.", test=None, files={})
    said = said_about_an_issue(github, start, "ready-for-human")
    assert secret not in said
    assert "looks like a credential" in said


@pytest.mark.parametrize("model_is_asked", [False, True], ids=["the baseline", "the reproduction"])
def test_a_credential_that_a_check_prints_is_not_posted_nor_a_part_of_it(
    model_is_asked: bool, github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    rest = "dummysecret0000dummysecret0000"
    # What is shown begins right after the first letters of the credential.
    text = f"ghp_{rest}" + "x" * (4000 - len(rest) - len(" test_price_is_two FAILED"))
    fails = f"{{ echo '{text} test_price_is_two FAILED'; false; }}"
    check = f"! test -e tests/test_price.py || {fails}" if model_is_asked else fails
    github.push_main({".amp.toml": f'[checks]\ntests = "{check}"\n'})
    said = said_about_an_issue(github, start, "ready-for-human")
    assert "dummysecret" not in said
    assert "`tests` printed holds something that looks like a credential" in said
    assert ("The bug is reproduced" in said) == model_is_asked


def test_a_patch_whose_files_are_not_certain_is_refused(
    github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    answer = json.dumps({"schemaVersion": 1, "test": "test_x", "tried": "x", "question": "x"})
    file = ".factory/reproduction.json"
    amp.patch = (
        f"diff --git a/{file} b/{file}\nnew file mode 100644\nindex 0000000..1111111\n"
        f"--- /dev/null\n+++ b/{file}\n@@ -0,0 +1 @@\n+{answer}\n"
        "diff --git a/tests/x.py b/.github/x.yml\nold mode 100644\nnew mode 100755\n"
    )
    said = said_about_an_issue(github, start, "ready-for-human")
    assert "The patch of the run cannot be used." in said


# A check that passes on the shop as it is, and what the new test makes it print when it fails.
@pytest.mark.parametrize(
    "printed",
    [
        "Diff in tests/test_price.py:6:\n-    def  test_price_is_two(self)->None:\n"
        "+    def test_price_is_two(self) -> None:",
        "6 |     def test_price_is_two(self) -> None:",
        "test test_old ... FAILED\ntest test_price_is_two ... ok",
        "tests/test_price.py::test_price_is_two PASSED",
        "test test_old ... FAILED\ntest test_price_is_two ... ignored",
        "=== RUN   test_price_is_two\n--- FAIL: test_old (0.00s)",
        "ANN201 Missing return type annotation for public function `test_price_is_two`",
        "ERROR: function `test_price_is_two` is never used",
        "FAIL tests/test_price.py\nSKIPPED test_price_is_two",
        'would reformat {"schemaVersion": 1, "test": "test_price_is_two", "tried": "Called price() '
        'and got 1.", "question": "Which price did you expect?"}',
        "not ok 3 - test_price_is_two # TODO the price",
        "ERROR tests/test_price.py::test_price_is_two",
    ],
    ids=[
        "a formatter",
        "a linter",
        "another test",
        "a test that passed",
        "a test left out",
        "a test that began",
        "a rule",
        "unused",
        "a file",
        "the factory's file",
        "a test to do",
        "a test that could not begin",
    ],
)
def test_a_check_that_fails_and_only_shows_the_test_is_no_proof(
    printed: str, github: FakeGitHub, start: Start
) -> None:
    github.push_main(
        {
            ".amp.toml": '[checks]\nx = "! test -e tests/test_price.py || { cat said; false; }"\n',
            "said": f"{printed}\n",
        }
    )
    said = said_about_an_issue(github, start, "ready-for-human")
    assert "The bug is not proven." in said
    assert "does not say that the new test failed" in said


@pytest.mark.parametrize(
    "printed",
    [
        ".factory/reproduction.json format\n  4 | + tried: Ran it: test_price_is_two FAILED with 1",
        '  4 |   "tried": "Ran it: test_price_is_two FAILED with 1 instead of 2.",',
        '  4 |   "\033[1mtried\033[0m": "Ran it: test_price_is_two FAILED with 1 instead of 2.",',
    ],
    ids=["with the name of the file", "only its end", "only its end, in colors"],
)
def test_what_the_agent_says_is_no_proof_when_a_check_shows_it(
    printed: str, github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    github.push_main(
        {
            ".amp.toml": '[checks]\nx = "! test -e tests/test_price.py || { cat said; false; }"\n',
            "said": f"{printed}\n",
        }
    )
    amp.agent = attempts(tried="Ran it: test_price_is_two FAILED with 1 instead of 2.")
    said = said_about_an_issue(github, start, "ready-for-human")
    assert "does not say that the new test failed" in said


def test_a_part_of_a_line_of_the_patch_is_no_proof(
    github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    check = "! test -e tests/test_price.py || { echo '7 | test_price_is_two FAILED'; false; }"
    github.push_main({".amp.toml": f'[checks]\nx = "{check}"\n'})
    text = f"{FAILING}# Without the fix test_price_is_two FAILED here.\n"
    amp.agent = attempts({"tests/test_price.py": text})
    said = said_about_an_issue(github, start, "ready-for-human")
    assert "does not say that the new test failed" in said


@pytest.mark.parametrize(
    ("test", "line", "tried"),
    [
        ("TestPrice", "--- FAIL: TestPrice (0.00s)", "Ran it: --- FAIL: TestPrice (0.00s), no"),
        ("price is 2", "not ok 1 - price is 2", "TAP says not ok 1 - price is 2"),
        ("2 plus 2 is 4", "  1) 2 plus 2 is 4", "Called price() and got 1."),
    ],
    ids=["go, quoted by the agent", "TAP, quoted by the agent", "a name that begins with a number"],
)
def test_a_failure_counts_whatever_the_agent_says_of_it(
    test: str, line: str, tried: str, github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    check = f"! test -e tests/shop.test.js || {{ echo '{line}'; false; }}"
    github.push_main({".amp.toml": f'[checks]\nx = "{check}"\n'})
    amp.agent = attempts({"tests/shop.test.js": f"test('{test}', price)\n"}, test, tried=tried)
    assert "The bug is reproduced" in said_about_an_issue(github, start, "ready-for-human")


@pytest.mark.parametrize(
    "printed",
    [
        "test test_price_is_two ... FAILED",
        "FAILED tests/test_price.py::Price::test_price_is_two - assert 1 == 2",
        "not ok 1 - test_price_is_two",
        "--- FAIL: test_price_is_two (0.00s)",
        "thread 'test_price_is_two' panicked at tests/test_price.py:3:5:",
        "ERROR: test_price_is_two (test_price.Price.test_price_is_two)",
        " FAIL  tests/test_price.py > shop > test_price_is_two",
        "  ● test_price_is_two",
        "  1) test_price_is_two",
        "FAILED tests/test_price.py::test_price_is_two - assert 'down' == 'ok'",
    ],
    ids=["cargo", "pytest", "TAP", "go", "a panic", "unittest", "vitest", "jest", "mocha", "ok"],
)
def test_what_test_runners_say_about_a_failed_test_is_understood(
    printed: str, github: FakeGitHub, start: Start
) -> None:
    github.push_main(
        {
            ".amp.toml": '[checks]\nx = "! test -e tests/test_price.py || { cat said; false; }"\n',
            "said": f"{printed}\n",
        }
    )
    assert "The bug is reproduced" in said_about_an_issue(github, start, "ready-for-human")


def test_a_test_with_the_name_of_its_file_is_no_proof(
    github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    text = "import nothing\n\n\ndef test_price() -> None:\n    pass\n"
    amp.agent = attempts({"tests/test_price.py": text}, test="test_price")
    said = said_about_an_issue(github, start, "ready-for-human")
    assert "has the name of its file" in said


def test_a_file_that_fails_as_a_whole_says_nothing_about_its_test(
    github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    check = "! test -e tests/price-list.js || { echo FAIL tests/price-list.js; false; }"
    github.push_main({".amp.toml": f'[checks]\nx = "{check}"\n'})
    amp.agent = attempts({"tests/price-list.js": "test('price')\n"}, test="price")
    said = said_about_an_issue(github, start, "ready-for-human")
    assert "does not say that the new test failed" in said


# --- An issue over time -----------------------------------------------------------------------


def test_an_answer_and_a_new_release_bring_another_attempt(
    github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    amp.agent = attempts({}, test=None)
    issue = github.open_issue(*RELEASE)
    with start(FACTORY) as controller:
        controller.wait_until(lambda: "needs-info" in issue.labels)
        amp.agent = attempts()
        github.comment(issue, "I expected 2.", by="colleague")
        github.label(issue, "ready-for-factory")
        controller.wait_until(lambda: "ready-for-human" in issue.labels)
        looks_again(github, controller)
    assert issue.labels == ["bug", "ready-for-human"]
    assert "The bug is reproduced" in issue.said()[1]
    assert ["I expected 2." in task for task in amp.tasks()] == [False, True]


def test_a_release_while_it_is_worked_on_is_the_next_work(
    github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    amp.still_running = FOREVER
    issue = github.open_issue(*RELEASE)
    with start(FACTORY) as controller:
        controller.wait_until(lambda: "in-progress" in issue.labels and amp.runs)
        github.edit(issue, text="It is 1, and should be 2.")
        github.label(issue, "ready-for-factory")
        looks_again(github, controller)
        assert len(amp.runs) == 1
        amp.still_running = 0
        end_runs(amp)
        controller.wait_until(lambda: len(issue.said()) == 2 and has_ended(issue))
        looks_again(github, controller)
    # The first work is about what was released first.
    assert ["and should be 2" in task for task in amp.tasks()] == [False, True]
    assert issue.labels == ["bug", "ready-for-human"]
    assert len(issue.said()) == 2


def test_work_goes_on_after_a_restart_between_two_runs(
    github: FakeGitHub, amp: FakeAmp, start: Start, tmp_path: Path
) -> None:
    amp.still_running = FOREVER
    issue = github.open_issue(*RELEASE)
    with start(FACTORY) as controller:
        controller.wait_until(lambda: "started run" in controller.output())
        amp.upstream = {"name": "mock", "leaving": None}
        end_runs(amp)
        controller.wait_until(lambda: "mock model" in controller.output())
    amp.upstream = {"name": "anthropic", "leaving": None}
    amp.still_running = 0
    # Also when the factory itself is gone.
    other = another_factory(tmp_path, ("Example reproduction factory", "Another factory"))
    with start(other) as controller:
        controller.wait_until(lambda: has_ended(issue))
        looks_again(github, controller)
    assert agents(amp) == ["scripted", "claude-implementing"]
    assert "The bug is reproduced" in issue.said()[0]


def test_an_issue_between_two_runs_keeps_its_place(
    github: FakeGitHub, amp: FakeAmp, start: Start, tmp_path: Path
) -> None:
    amp.still_running = FOREVER
    first, second = (github.open_issue(*RELEASE) for _ in range(2))
    limits = ("x-amp:\n  testPaths", "x-amp:\n  limits: {workItemsAtOnce: 1}\n  testPaths")
    with start(another_factory(tmp_path, limits)) as controller:
        controller.wait_until(lambda: amp.runs)
        amp.refusal = (503, "platform_killed")
        end_runs(amp)
        controller.wait_until(lambda: "AMP answered 503" in controller.output())
        looks_again(github, controller)
        assert second.labels == ["bug", "ready-for-factory"]
        amp.refusal, amp.still_running = None, 0
        controller.wait_until(lambda: has_ended(first) and has_ended(second))


def test_the_baseline_does_not_count_as_a_run_of_the_issue(
    github: FakeGitHub, start: Start, tmp_path: Path
) -> None:
    limits = ("x-amp:\n  testPaths", "x-amp:\n  limits: {runsPerWorkItem: 1}\n  testPaths")
    factory = another_factory(tmp_path, limits)
    assert "The bug is reproduced" in said_about_an_issue(github, start, "ready-for-human", factory)


def test_starts_that_never_become_a_run_end(github: FakeGitHub, amp: FakeAmp, start: Start) -> None:
    amp.faults_before_start = FOREVER
    said = said_about_an_issue(github, start, "ready-for-human")
    assert FOREVER - amp.faults_before_start == 10
    assert "10 runs were started" in said


def test_trouble_with_the_labels_costs_no_second_run_and_brings_no_second_comment(
    github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    refused = 0

    def trouble(request: Request) -> int | None:
        nonlocal refused
        if request.method != "GET" and "/labels" in request.path:
            refused += 1
            return 502 if refused % 2 else None
        return None

    github.trouble = trouble
    said_about_an_issue(github, start, "ready-for-human")
    assert agents(amp) == ["scripted", "claude-implementing"]


def test_a_release_while_the_first_label_cannot_be_changed_is_the_one_that_holds(
    github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    def trouble(request: Request) -> int | None:
        return 502 if request.method != "GET" and "/labels" in request.path else None

    github.trouble = trouble
    issue = github.open_issue(*RELEASE, text="It is 1.")
    with start(FACTORY) as controller:
        controller.wait_until(lambda: "GitHub answered 502" in controller.output())
        github.unlabel(issue, "ready-for-factory")
        github.edit(issue, text="It is 1, and should be 2.")
        github.label(issue, "ready-for-factory")
        github.trouble = lambda _: None
        controller.wait_until(lambda: has_ended(issue))
        looks_again(github, controller)
    (task,) = amp.tasks()
    assert "and should be 2" in task
    assert len(issue.said()) == 1


def test_an_issue_that_is_gone_starts_no_run(
    github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    changes = 0

    def trouble(request: Request) -> int | None:
        nonlocal changes
        if request.method != "GET" and "/labels" in request.path:
            changes += 1
            return 502
        if changes and re.search(r"/issues/\d+/labels", request.path):
            github.issues.clear()  # so GraphQL, too, knows nothing of it
            return 410
        return None

    github.trouble = trouble
    github.open_issue(*RELEASE)
    with start(FACTORY) as controller:
        controller.wait_until(lambda: "the issue is gone" in controller.output())
        looks_again(github, controller)
    assert amp.runs == {}


@pytest.mark.parametrize("status", [301, 410])
def test_an_issue_that_goes_away_during_the_run_ends(
    status: int, github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    writes = 0

    def trouble(request: Request) -> int | None:
        nonlocal writes
        if request.method == "GET" or not amp.by_agents() or "/shop.git/" in request.path:
            return None
        writes += 1
        return status

    github.trouble = trouble
    github.open_issue(*RELEASE)
    with start(FACTORY) as controller:
        controller.wait_until(lambda: "the result is given up" in controller.output())
        before = writes
        looks_again(github, controller)
    assert writes == before


def test_an_issue_that_is_too_long_for_a_task_goes_to_a_person(
    github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    issue = github.open_issue(*RELEASE, text="It is wrong. " * 6000)
    with start(FACTORY) as controller:
        controller.wait_until(lambda: has_ended(issue))
        looks_again(github, controller)
    assert issue.labels == ["bug", "ready-for-human"]
    assert "the issue is too large for one task" in issue.said()[0]
    assert amp.runs == {}


def test_a_state_from_before_this_stage_is_still_read(
    github: FakeGitHub, start: Start, state_dir: Path
) -> None:
    old: dict[str, Any] = {"schemaVersion": 1, "items": [], "releasedCommits": {}, "said": []}
    (state_dir / "state.json").write_text(json.dumps(old))
    said_about_an_issue(github, start, "ready-for-human")


# --- What a factory can ask for ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("file", "old", "new", "reason"),
    [
        ("factory.yaml", "proof: reproduced", "proof: none", "needs a stage with the proof"),
        ("factory.yaml", "proof: reproduced", "proof: none", "testPaths: is kept only by a proof"),
        (
            "automations/issue-released/automation.md",
            "issue_labeled",
            "pull_request_labeled",
            "needs a stage with the proof 'none'",
        ),
        (
            "automations/issue-released/automation.md",
            "ready-for-factory",
            "go",
            "must hold ready-for-factory",
        ),
    ],
)
def test_a_factory_that_does_not_fit_is_refused(
    file: str, old: str, new: str, reason: str, start: Start, tmp_path: Path
) -> None:
    factory = another_factory(tmp_path)
    (factory / file).write_text((factory / file).read_text().replace(old, new))
    with start(factory) as controller:
        assert controller.process.wait(timeout=30) == 1
    assert reason in controller.output()
