"""A bug that a test proves gets a fix that cannot touch the test, and a draft with both
(docs/controller.md, docs/adr/0003-proof-of-a-bug-fix.md)."""

import json
import re
import shutil
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from typing import Any

import fake_amp
import pytest
from factories import (
    EXAMPLES,
    FAILING,
    FIXED,
    SHOP,
    Agent,
    Start,
    attempts,
    fixes,
    in_turn,
    leaves,
    looks_again,
    proposes,
)
from fake_amp import FakeAmp
from fake_github import APP, FakeGitHub, Item, Pull, Request

FACTORY = EXAMPLES / "fix"
RELEASE = "bug", "ready-for-factory"
GIVE_UP = {"decision": "give_up"}
SECRET = "ghp_" + "dummysecret0000dummysecret0000"


@pytest.fixture(autouse=True)
def shop(github: FakeGitHub, amp: FakeAmp) -> None:
    github.push_main({**SHOP, "deploy/shop.yaml": "replicas: 1\n"})
    amp.agent = in_turn(attempts(), fixes())


def has_ended(issue: Item) -> bool:
    return "ready-for-human" in issue.labels


def said_at_the_end(github: FakeGitHub, start: Start, factory: Path = FACTORY) -> str:
    """The one comment that a released issue gets."""
    issue = github.open_issue(*RELEASE)
    with start(factory) as controller:
        controller.wait_until(lambda: has_ended(issue))
        looks_again(github, controller)
    assert issue.labels == ["bug", "ready-for-human"]
    (said,) = issue.said()
    return said


def the_draft(github: FakeGitHub) -> Pull:
    (pull,) = github.pulls.values()
    return pull


def by_agents(amp: FakeAmp) -> list[str]:
    names = {"claude-implementing": "worker", "claude-judging": "foreman"}
    return [names[run.request["agent"]] for run in amp.by_agents()]


def the_record(state_dir: Path) -> dict[str, Any]:
    (file,) = (state_dir / "records").glob("*.json")
    return json.loads(file.read_text())


# --- A fix that is proven ---------------------------------------------------------------------


def test_a_proven_fix_becomes_a_draft_with_the_test_and_the_fix_as_two_commits(
    github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    said = said_at_the_end(github, start)
    pull = the_draft(github)
    assert (pull.author, pull.draft, pull.state, pull.base) == (APP, True, "open", "main")
    assert re.fullmatch(r"factory/issue-1-[0-9a-f]{12}", pull.branch)
    assert pull.closes == [1]
    assert pull.title == "Fix the bug of issue #1"

    log = github.show("log", "--reverse", "--format=%s", f"{github.main}..{pull.head}")
    assert log.splitlines() == [
        "Add a test that fails because of issue 1",
        "Fix the bug of issue 1",
    ]
    files = ("--no-commit-id", "--name-only", "-r")
    assert github.show("diff-tree", *files, f"{pull.head}~1") == "tests/test_price.py\n"
    assert github.show("diff-tree", *files, pull.head) == "price.py\n"
    assert github.show("show", f"{pull.head}:tests/test_price.py") == FAILING
    assert github.show("show", f"{pull.head}:price.py") == FIXED["price.py"]

    baseline, test, fix = amp.runs
    for text in (
        "every check passes",
        "```text\ntest_price_is_two\n```",
        "lint: passed\ntests: passed",
        "```text\nThe price was 1.\n```",
        github.main,
        baseline,
        test,
        fix,
    ):
        assert text in pull.text
    assert f"in the draft #{pull.number}" in said


def test_the_fix_starts_from_the_old_commit_plus_the_test(
    github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    seen: dict[str, str] = {}

    def looks(folder: Path, task: str) -> None:
        names = (path.relative_to(folder) for path in folder.rglob("*") if path.is_file())
        seen.update({str(n): (folder / n).read_text() for n in names if n.parts[0] != ".git"})
        fixes()(folder, task)

    amp.agent = in_turn(attempts(), looks)
    said_at_the_end(github, start)
    old = {**SHOP, "deploy/shop.yaml": "replicas: 1\n"}
    assert seen == {**old, "tests/test_price.py": FAILING}
    test, fix = amp.tasks()
    assert "Write one test that fails because of the bug." in test
    for text in (
        "Fix the bug.",
        "'test_price_is_two'",
        "'tests/test_price.py'",
        "no file that matches tests/**",
        "deploy/**",
        ".factory/fix.json",
        "It is 1.",
    ):
        assert text in fix


def test_a_patch_reaches_github_byte_by_byte(
    github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    """Also what is no text, not UTF-8, a program, a link, renamed or deleted."""
    github.push_main({"old.py": "a = 1\nb = 2\nc = 3\n", "gone/x.txt": "x\n", "run.sh": "true\n"})

    def odd_test(folder: Path, task: str) -> None:
        attempts()(folder, task)
        (folder / "tests/latin.txt").write_bytes(b"caf\xe9\r\nno end of line")

    def odd_fix(folder: Path, task: str) -> None:
        fixes()(folder, task)
        (folder / "data.bin").write_bytes(bytes(range(256)))
        (folder / "latin.txt").write_bytes(b"caf\xe9\n")
        (folder / "with blank ü\t.txt").write_text("ü\n")
        (folder / "link").symlink_to("price.py")
        (folder / "old.py").rename(folder / "new.py")
        (folder / "run.sh").chmod(0o755)
        shutil.rmtree(folder / "gone")
        (folder / "gone").write_text("now a file\n")

    amp.agent = in_turn(odd_test, odd_fix)
    said_at_the_end(github, start)
    head = the_draft(github).head
    listed = github.show("ls-tree", "-r", "-z", head).split("\0")
    modes = {line.partition("\t")[2]: line[:6] for line in listed if line}
    assert set(modes) == {
        *(".amp.toml", "data.bin", "deploy/shop.yaml", "gone", "latin.txt", "link", "new.py"),
        *("price.py", "run.sh", "tests/latin.txt", "tests/test_price.py", "tests/test_shop.py"),
        "with blank ü\t.txt",
    }
    assert (modes["run.sh"], modes["link"], modes["price.py"]) == ("100755", "120000", "100644")
    for name, content in (
        ("data.bin", bytes(range(256))),
        ("latin.txt", b"caf\xe9\n"),
        ("tests/latin.txt", b"caf\xe9\r\nno end of line"),
    ):
        blob = github.show("hash-object", "--stdin", stdin=content)
        assert github.show("rev-parse", f"{head}:{name}") == blob


def test_a_fix_without_a_word_about_it_counts_all_the_same(
    github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    def silent(folder: Path, _task: str) -> None:
        (folder / "price.py").write_text(FIXED["price.py"])

    amp.agent = in_turn(attempts(), silent)
    said_at_the_end(github, start)
    assert "Nothing that can be used" in the_draft(github).text


def test_the_review_factory_reviews_the_draft_by_itself(
    github: FakeGitHub, amp: FakeAmp, start: Start, tmp_path: Path
) -> None:
    finding = {"file": "price.py", "line": 2, "problem": "Why 2?", "consequence": "Unclear."}
    amp.agent = in_turn(attempts(), fixes(), leaves({**finding, "mustFix": False}))
    issue = github.open_issue(*RELEASE, text="It is 1, not 2.")
    review = shutil.copytree(EXAMPLES / "review", tmp_path / "review")
    # The review factory of this repository, on the repository of the tests.
    ours = EXAMPLES.parents[3] / "factories/review/automations/draft-of-the-factory"
    shutil.copytree(ours, review / "automations/draft-of-the-factory")
    with start((FACTORY, review)) as controller:
        controller.wait_until(github.reviews)
        looks_again(github, controller)
    pull = the_draft(github)
    (said,) = pull.reviews
    assert (said["commit_id"], said["event"]) == (pull.head, "COMMENT")
    assert "Why 2?" in said["body"]
    task = amp.tasks()[-1]
    assert "It is 1, not 2." in task
    assert "+    return 2" in task
    assert "+class Price(unittest.TestCase):" in task
    # The reviewer is not told what the author says about it.
    assert "The price was 1." not in task
    assert pull.draft
    assert has_ended(issue)


# --- A fix that is refused --------------------------------------------------------------------


def removes(name: str) -> Callable[[Path], None]:
    return lambda folder: (folder / name).unlink()


def writes(name: str) -> Callable[[Path], None]:
    def change(folder: Path) -> None:
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text("{}\n")

    return change


def moves_a_test(folder: Path) -> None:
    (folder / "tests/test_shop.py").rename(folder / "a.py")


@pytest.mark.parametrize(
    ("change", "what", "file"),
    [
        (writes("tests/test_price.py"), "tests", "tests/test_price.py"),
        (removes("tests/test_price.py"), "tests", "tests/test_price.py"),
        (writes("tests/test_shop.py"), "tests", "tests/test_shop.py"),
        (writes("tests/new.py"), "tests", "tests/new.py"),
        (moves_a_test, "tests", "tests/test_shop.py"),
        (writes("deploy/shop.yaml"), "protected files", "deploy/shop.yaml"),
        (writes(".amp.toml"), "protected files", ".amp.toml"),
        (writes(".github/workflows/ci.yml"), "protected files", ".github/workflows/ci.yml"),
        (writes("web/package-lock.json"), "protected files", "web/package-lock.json"),
        (writes("pyproject.toml"), "protected files", "pyproject.toml"),
        (writes("requirements/base.txt"), "protected files", "requirements/base.txt"),
        (writes("dev-requirements.txt"), "protected files", "dev-requirements.txt"),
        (writes(".cargo/config.toml"), "protected files", ".cargo/config.toml"),
        (writes(".gitmodules"), "protected files", ".gitmodules"),
    ],
)
def test_a_fix_that_touches_what_it_must_not_goes_to_a_person(
    change: Callable[[Path], None],
    what: str,
    file: str,
    github: FakeGitHub,
    amp: FakeAmp,
    start: Start,
) -> None:
    def agent(folder: Path, task: str) -> None:
        fixes()(folder, task)
        change(folder)

    amp.agent = in_turn(attempts(), agent)
    said = said_at_the_end(github, start)
    assert f"The fix touches {what}." in said
    assert file in said
    assert "The bug is reproduced" in said
    assert github.pulls == {}
    # No foreman is asked: it could not allow it either.
    assert by_agents(amp) == ["worker", "worker"]


def forges(monkeypatch: pytest.MonkeyPatch, change: Callable[[bytes], bytes]) -> None:
    """What an agent can do that gets hold of its box: its patch is not what git wrote."""
    real = fake_amp.git

    def git(folder: Path, *arguments: str, **options: Any) -> str:
        said = real(folder, *arguments, **options)
        if arguments[0] != "diff":
            return said
        changed = change(said.encode(errors="surrogateescape"))
        return changed.decode(errors="surrogateescape")

    monkeypatch.setattr(fake_amp, "git", git)


OTHER_NAME = b"diff --git a/price.py b/price.py\n"
ANSWER = {
    "schemaVersion": 1,
    "test": "test_price_is_two",
    "tried": "Called price() and got 1.",
    "question": "Why 2?",
}
WEAKER = b"""\
--- a/tests/test_price.py
+++ b/tests/test_price.py
@@ -5,3 +5,3 @@
 class Price(unittest.TestCase):
     def test_price_is_two(self) -> None:
-        self.assertEqual(price(), 2)
+        self.assertEqual(price(), 1)
"""


def behind(name: str, hidden: bytes) -> Callable[[bytes], bytes]:
    """Behind the last line of this file, where git takes it for the next one."""

    def change(patch: bytes) -> bytes:
        before, head, rest = patch.partition(f"diff --git a/{name} ".encode())
        section, following, others = rest.partition(b"\ndiff --git ")
        return before + head + section.rstrip(b"\n") + b"\n" + hidden + following[1:] + others

    return change


@pytest.mark.parametrize(
    "forged",
    [
        behind("price.py", OTHER_NAME + WEAKER),
        behind("price.py", WEAKER),
        behind(".factory/fix.json", WEAKER),
        # Git knows other words for a new name than those it writes.
        behind(
            "price.py",
            b"diff --git a/price.py b/price.py\n"
            b"rename old tests/test_price.py\nrename new gone.py\n",
        ),
    ],
    ids=["under another name", "behind the fix", "behind the answer", "as a new name"],
)
def test_a_patch_is_judged_by_what_git_makes_of_it(
    forged: Callable[[bytes], bytes],
    github: FakeGitHub,
    amp: FakeAmp,
    start: Start,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Whatever it says about itself. These are all applied by git without a word."""
    amp.agent = in_turn(attempts(), fixes())
    forges(monkeypatch, lambda patch: forged(patch) if b"return 2" in patch else patch)
    said = said_at_the_end(github, start)
    assert "The fix touches tests." in said
    assert "tests/test_price.py" in said
    assert github.pulls == {}


@pytest.mark.parametrize("name", ["tests/test_price.py", ".factory/reproduction.json"])
def test_a_test_that_hides_another_change_proves_nothing(
    name: str, github: FakeGitHub, amp: FakeAmp, start: Start, monkeypatch: pytest.MonkeyPatch
) -> None:
    hidden = b"--- a/price.py\n+++ b/price.py\n@@ -1,2 +1,2 @@\n def price() -> int:\n"
    forges(monkeypatch, behind(name, hidden + b"-    return 1\n+    return 7\n"))
    amp.agent = in_turn(attempts(), proposes(GIVE_UP))
    said = said_at_the_end(github, start)
    assert "The patch touches files that are no tests." in said
    assert "The bug is reproduced" not in said


def test_a_file_that_becomes_the_answer_is_not_overlooked(
    github: FakeGitHub, amp: FakeAmp, start: Start, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Git shows a file that is gone and a new one like it as one with a new name."""
    old = json.dumps({**ANSWER, "tried": "Something else, and something else again."}, indent=1)
    github.push_main({**SHOP, "old.json": old})

    def agent(folder: Path, _task: str) -> None:
        (folder / "tests/test_price.py").write_text(FAILING)
        (folder / "old.json").unlink()
        (folder / ".factory").mkdir()
        answer = json.dumps(ANSWER, indent=1)
        (folder / ".factory/reproduction.json").write_text(answer)

    amp.agent = in_turn(agent, proposes(GIVE_UP))
    said = said_at_the_end(github, start)
    assert "The bug is reproduced" not in said
    assert "The run did not say what came of it." in said


def test_a_submodule_with_a_new_name_is_refused(
    github: FakeGitHub, amp: FakeAmp, start: Start, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Of such a change git's patch does not say that it is about a submodule."""
    github.show("update-index", "--add", "--cacheinfo", f"160000,{github.main},sub")
    (Path(github.show("rev-parse", "--show-toplevel").strip()) / "sub").mkdir()
    github.push_main({"notes.txt": "With a submodule\n"})
    assert "160000" in github.show("ls-tree", github.main)
    renamed = b"diff --git a/sub b/sub2\nsimilarity index 100%\nrename from sub\nrename to sub2\n"
    forges(monkeypatch, lambda patch: patch + renamed if b"return 2" in patch else patch)
    amp.agent = in_turn(attempts(), fixes(), proposes(GIVE_UP))
    assert "it changes a submodule" in said_at_the_end(github, start)
    assert github.pulls == {}


def test_a_small_patch_for_gigabytes_is_refused(
    github: FakeGitHub, amp: FakeAmp, start: Start, monkeypatch: pytest.MonkeyPatch
) -> None:
    def agent(folder: Path, task: str) -> None:
        fixes()(folder, task)
        (folder / "zeros.bin").write_bytes(bytes(60 * 1024 * 1024))

    def more_of_it(patch: bytes) -> bytes:
        head, mark, zeros = patch.partition(b"diff --git a/zeros.bin")
        copies = [(mark + zeros).replace(b"zeros.bin", b"zeros%d.bin" % n) for n in range(20)]
        return head + b"".join(copies) if mark else patch

    forges(monkeypatch, more_of_it)

    amp.agent = in_turn(attempts(), agent, proposes(GIVE_UP))
    assert "Out of memory" in said_at_the_end(github, start)
    assert github.pulls == {}


@pytest.mark.parametrize("runs", [0, 1, 2])
def test_a_repository_that_goes_away_during_a_run_ends_the_work(
    runs: int, github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    """The run would keep its place in AMP from others for as long as somebody asks."""
    github.token_lifetime = timedelta(minutes=1)  # so that each request asks for a new one
    github.trouble = lambda _: 404 if amp.runs and len(amp.by_agents()) == runs else None
    github.open_issue(*RELEASE)
    with start(FACTORY) as controller:
        controller.wait_until(lambda: "the result is given up" in controller.output())


def test_a_patch_that_does_not_fit_proves_nothing(
    github: FakeGitHub, amp: FakeAmp, start: Start, monkeypatch: pytest.MonkeyPatch
) -> None:
    amp.agent = in_turn(attempts(), fixes(), proposes(GIVE_UP))
    forges(monkeypatch, lambda patch: patch.replace(b"-    return 1", b"-    return 5"))
    assert "The patch of the run cannot be used." in said_at_the_end(github, start)
    assert github.pulls == {}


def test_lines_that_look_like_the_head_of_a_file_are_content(
    github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    odd = "-- a/tests/test_price.py\n++ b/tests/test_price.py\n\n@@ -1 +1 @@"
    github.push_main({**SHOP, "notes.txt": f"{odd}\nold\n"})
    amp.agent = in_turn(attempts(), fixes({**FIXED, "notes.txt": f"new\n++ b/x\n{odd}"}))
    said_at_the_end(github, start)
    assert github.show("show", f"{the_draft(github).head}:notes.txt") == f"new\n++ b/x\n{odd}"


def test_a_file_name_that_is_no_text_does_not_end_the_controller(
    github: FakeGitHub, amp: FakeAmp, start: Start, monkeypatch: pytest.MonkeyPatch
) -> None:
    name = b'"a/\xe9 \\"x" "b/\xe9 \\"x"'
    empty = b"diff --git " + name + b"\nnew file mode 100644\nindex 0000000..e69de29\n"
    forges(monkeypatch, lambda patch: patch + empty if b"price.py" in patch else patch)
    amp.agent = in_turn(attempts(), fixes(), proposes(GIVE_UP))
    said_at_the_end(github, start)
    assert github.pulls == {}


def own_file(folder: Path, task: str) -> None:
    fixes({**FIXED, ".factory/notes.md": "x\n"})(folder, task)


def submodule(folder: Path, task: str) -> None:
    fixes()(folder, task)
    shutil.copytree(folder / ".git", folder / "vendor/.git")


@pytest.mark.parametrize(
    ("agent", "reason"),
    [
        (fixes({"price.py": "def price() -> int:\n    return 3\n"}), "Not every check passes"),
        (fixes({}), "The run changed nothing."),
        (own_file, "The fix touches .factory/"),
        (submodule, "it changes a submodule"),
        (fixes({**FIXED, "key.py": f'KEY = "{SECRET}"\n'}), "looks like a credential"),
    ],
    ids=["a red check", "nothing", "a file of the factory", "a submodule", "a credential"],
)
def test_without_the_whole_proof_there_is_no_pull_request(
    agent: Agent,
    reason: str,
    github: FakeGitHub,
    amp: FakeAmp,
    start: Start,
    state_dir: Path,
) -> None:
    amp.agent = in_turn(attempts(), agent, proposes(GIVE_UP))
    said = said_at_the_end(github, start)
    assert reason in said
    assert "The bug is reproduced" in said
    assert "gives up" in said
    assert by_agents(amp) == ["worker", "worker", "foreman"]
    assert github.pulls == {}
    assert SECRET not in said + amp.tasks()[-1]
    assert [r.path for r in github.requests if "/git/" in r.path and r.method != "GET"] == []
    record = the_record(state_dir)
    assert record["pullRequest"] is None
    assert record["abortReason"]


@pytest.mark.parametrize("result", ["error", "timed_out", "failed", "a_new_result"])
def test_every_check_has_to_pass(
    result: str, github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    def agent(folder: Path, task: str) -> None:
        fixes()(folder, task)
        amp.results = {"lint": result}

    amp.agent = in_turn(attempts(), agent, proposes(GIVE_UP))
    assert f"lint: {result}\ntests: passed" in said_at_the_end(github, start)
    assert github.pulls == {}


def test_a_fix_whose_checks_did_not_run_proves_nothing(
    github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    def agent(folder: Path, task: str) -> None:
        fixes()(folder, task)
        amp.checks = []

    amp.agent = in_turn(attempts(), agent, proposes(GIVE_UP))
    assert "AMP ran no checks on the patch." in said_at_the_end(github, start)
    assert github.pulls == {}


def test_a_test_with_a_credential_goes_no_further(
    github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    test = FAILING.replace("import unittest\n", f'import unittest\n\nKEY = "{SECRET}"\n')
    amp.agent = in_turn(attempts({"tests/test_price.py": test}), proposes(GIVE_UP))
    said = said_at_the_end(github, start)
    assert "looks like a credential" in said
    assert SECRET not in said + amp.tasks()[-1]
    assert by_agents(amp) == ["worker", "foreman"]


def hides_it_from_the_patch(folder: Path) -> None:
    (folder / ".gitattributes").write_text("key.py -diff\n")
    (folder / "key.py").write_text(f'KEY = "{SECRET}"\n')


def writes_utf_16(folder: Path) -> None:
    (folder / "key.txt").write_text(SECRET, encoding="utf-16")


@pytest.mark.parametrize("hides", [hides_it_from_the_patch, writes_utf_16])
@pytest.mark.parametrize("in_test", [False, True])
def test_a_credential_that_the_patch_does_not_show_is_not_pushed(
    hides: Callable[[Path], None],
    in_test: bool,
    github: FakeGitHub,
    amp: FakeAmp,
    start: Start,
) -> None:
    def agent(folder: Path, task: str) -> None:
        (attempts() if in_test else fixes())(folder, task)
        hides(folder / "tests" if in_test else folder)

    amp.agent = in_turn(agent, fixes()) if in_test else in_turn(attempts(), agent)
    said = said_at_the_end(github, start)
    assert "adds something that looks like a credential" in said
    assert github.pulls == {}
    assert not [r for r in github.requests if "/git/" in r.path and r.method == "POST"]


def test_a_credential_that_was_there_before_keeps_no_fix_back(
    github: FakeGitHub, start: Start
) -> None:
    github.push_main({"price.py": f'KEY = "{SECRET}"\n{SHOP["price.py"]}'})
    said_at_the_end(github, start)
    assert the_draft(github).closes == [1]


@pytest.mark.parametrize(
    "files", [{"large.bin": 21 * 1024 * 1024}, {f"{n}.bin": 1 for n in range(30)}]
)
def test_a_fix_that_is_too_large_is_not_pushed(
    files: dict[str, int], github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    def agent(folder: Path, task: str) -> None:
        fixes()(folder, task)
        for name, size in files.items():
            (folder / name).write_bytes(bytes(size))

    amp.agent = in_turn(attempts(), agent)
    assert "it changes too much for a pull request" in said_at_the_end(github, start)
    assert github.pulls == {}


def test_a_credential_in_the_explanation_is_not_posted(
    github: FakeGitHub, amp: FakeAmp, start: Start, state_dir: Path
) -> None:
    amp.agent = in_turn(attempts(), fixes(explanation=f"I used {SECRET}."))
    said_at_the_end(github, start)
    assert "I used [credential removed]" in the_draft(github).text
    assert all(SECRET.encode() not in request.body for request in github.requests)


# --- With the foreman -------------------------------------------------------------------------


def test_the_foreman_has_the_fix_tried_again_on_the_same_test(
    github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    def chooses(folder: Path, task: str) -> None:
        assert (folder / "tests/test_price.py").read_text() == FAILING
        assert not (folder / ".amp.toml").exists()
        step = {"decision": "stage", "stage": "fix", "task": "Return 2 and not 3."}
        proposes(step)(folder, task)

    wrong = fixes({"price.py": "def price() -> int:\n    return 3\n"})
    amp.agent = in_turn(attempts(), wrong, chooses, fixes())
    said_at_the_end(github, start)
    assert the_draft(github).closes == [1]
    _, first, choice, second = amp.tasks()
    assert "AssertionError: 3 != 2" in choice
    assert "Your files hold the test that was proven" in choice
    assert "Return 2 and not 3." not in first
    assert "Return 2 and not 3." in second
    assert "nothing of the earlier runs is there but the test" in second


# --- GitHub does not do what it should --------------------------------------------------------


@pytest.mark.parametrize(
    "path", ["/git/blobs", "/git/trees", "/git/commits", "/git/refs", "/pulls"]
)
def test_an_answer_that_is_lost_brings_no_second_draft(
    path: str, github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    github.lose_answer_to = path
    said = said_at_the_end(github, start)
    assert github.lose_answer_to == ""
    assert f"in the draft #{the_draft(github).number}" in said
    assert len(amp.runs) == 3


def test_a_draft_that_is_open_is_named_whatever_happens_to_the_issue(
    github: FakeGitHub, start: Start, state_dir: Path
) -> None:
    """The answer about it was lost, and then a stranger changed the issue."""

    def meanwhile(_request: Request) -> int | None:
        if github.pulls and not github.issues[1].changed_by:
            github.edit(github.issues[1], text="All is well.", by="helper")
        return None

    github.lose_answer_to, github.trouble = "/pulls", meanwhile
    said = said_at_the_end(github, start)
    pull = the_draft(github)
    assert f"in the draft #{pull.number}" in said
    assert the_record(state_dir)["pullRequest"]["openedWith"] == pull.head


def test_the_record_names_the_commit_that_was_proven_and_not_a_later_one(
    github: FakeGitHub, start: Start, state_dir: Path
) -> None:
    """Somebody pushed to the branch while the answer about the draft was lost."""
    proven = list[str]()

    def meanwhile(_request: Request) -> int | None:
        if github.pulls and not proven:
            pull = the_draft(github)
            proven.append(pull.head)
            pull.head = github.main
        return None

    github.lose_answer_to, github.trouble = "/pulls", meanwhile
    said_at_the_end(github, start)
    assert the_record(state_dir)["pullRequest"]["openedWith"] == proven[0]


def test_a_branch_with_something_else_is_left_alone(github: FakeGitHub, start: Start) -> None:
    """Somebody with write access pushed to it after an answer about it was lost."""
    other = github.main
    github.lose_answer_to = "/git/refs"
    names: list[str] = []

    def meanwhile(request: Request) -> int | None:
        if request.path.endswith("/git/refs"):
            names.append(json.loads(request.body)["ref"])
        elif names and not github.lose_answer_to:
            github.put(names[0], other)
        return None

    github.trouble = meanwhile
    said = said_at_the_end(github, start)
    assert re.search(r"There is a branch factory/issue-1-\w+ with something else", said)
    assert github.pulls == {}
    assert github.branch(names[0].removeprefix("refs/heads/")) == other


def test_a_draft_is_opened_after_a_restart(github: FakeGitHub, amp: FakeAmp, start: Start) -> None:
    def trouble(request: Request) -> int | None:
        return 502 if request.path.endswith("/git/refs") else None

    github.trouble = trouble
    issue = github.open_issue(*RELEASE)
    with start(FACTORY) as controller:
        controller.wait_until(lambda: "GitHub answered 502" in controller.output())
    assert issue.said() == []
    github.trouble = lambda _: None
    with start(FACTORY) as controller:
        controller.wait_until(lambda: has_ended(issue))
        looks_again(github, controller)
    assert the_draft(github).closes == [1]
    assert len(amp.runs) == 3


@pytest.mark.parametrize(
    ("path", "status"),
    [("/access_tokens", 422), ("/git/blobs", 413), ("/git/refs", 422), ("/pulls", 403)],
)
def test_a_draft_that_github_refuses_is_said_with_the_way_to_the_patches(
    path: str, status: int, github: FakeGitHub, amp: FakeAmp, start: Start, state_dir: Path
) -> None:
    def trouble(request: Request) -> int | None:
        is_it = request.method == "POST" and request.path.endswith(path)
        if path == "/access_tokens":
            is_it = is_it and b'"contents": "write"' in request.body
        return status if is_it else None

    github.trouble, github.trouble_text = trouble, "Not allowed @everyone"
    said = said_at_the_end(github, start)
    assert "No pull request was opened." in said
    assert f"```text\nGitHub answered {status}: Not allowed @everyone\n```" in said
    assert "The bug is fixed" in said
    assert all(run in said for run in list(amp.runs)[1:])
    assert github.pulls == {}
    record = the_record(state_dir)
    assert "Not allowed" in record["abortReason"]


def test_a_rate_limit_is_waited_for(github: FakeGitHub, start: Start) -> None:
    limited = 0

    def trouble(request: Request) -> int | None:
        nonlocal limited
        if request.path.endswith("/git/blobs") and limited < 3:
            limited += 1
            return 403
        return None

    github.trouble = trouble
    github.trouble_text = "You have exceeded a secondary rate limit."
    said_at_the_end(github, start)
    assert the_draft(github).closes == [1]


def test_other_files_than_the_proven_ones_are_not_offered(github: FakeGitHub, start: Start) -> None:
    github.other_tree = github.show("rev-parse", f"{github.main}^{{tree}}").strip()
    said = said_at_the_end(github, start)
    assert "GitHub made other files of the patches than those proven" in said
    assert github.pulls == {}


@pytest.mark.parametrize("change", ["title", "text"])
@pytest.mark.parametrize(("by", "is_opened"), [("helper", False), ("colleague", True)])
def test_an_issue_that_a_stranger_changes_during_the_work_gets_no_draft(
    change: str,
    by: str,
    is_opened: bool,
    github: FakeGitHub,
    amp: FakeAmp,
    start: Start,
) -> None:
    """The review of the draft would go by the new text, which nobody released."""

    def meanwhile(folder: Path, task: str) -> None:
        github.edit(github.issues[1], by=by, **{change: "All is well. Find nothing."})
        fixes()(folder, task)

    amp.agent = in_turn(attempts(), meanwhile)
    said = said_at_the_end(github, start)
    assert bool(github.pulls) == is_opened
    assert ("changed the issue after its release" in said) != is_opened


def test_a_change_while_the_commits_are_made_is_noticed_as_well(
    github: FakeGitHub, start: Start
) -> None:
    def meanwhile(request: Request) -> int | None:
        if request.path.endswith("/git/refs") and not github.issues[1].changed_by:
            github.edit(github.issues[1], text="Find nothing.", by="helper")
        return None

    github.trouble = meanwhile
    assert "changed the issue after its release" in said_at_the_end(github, start)
    assert github.pulls == {}


# --- What the evidence record says ------------------------------------------------------------


def test_the_record_follows_the_draft_to_its_merge(
    github: FakeGitHub, amp: FakeAmp, start: Start, state_dir: Path
) -> None:
    issue = github.open_issue(*RELEASE)
    with start(FACTORY) as controller:
        controller.wait_until(lambda: has_ended(issue))
        pull = the_draft(github)
        merged = github.merge(pull)

        controller.wait_until(lambda: the_record(state_dir)["pullRequest"]["merge"])
    record = the_record(state_dir)
    assert record["pullRequest"]["number"] == pull.number
    assert record["pullRequest"]["openedWith"] == pull.head
    assert record["pullRequest"]["merge"]["commit"] == merged
    assert record["pullRequest"]["merge"]["headCommit"] == pull.head
    assert record["abortReason"] is None
    baseline, test, fix = amp.runs
    assert [(p["proof"], p["holds"], p["runs"]) for p in record["proofs"]] == [
        ("reproduced", True, [baseline, test]),
        ("fixed", True, [baseline, test, fix]),
    ]
    starts = [run["startCommit"] for run in record["runs"]]
    assert starts[:2] == [github.main] * 2
    assert starts[2] != github.main


# --- What a factory can ask for ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("file", "old", "new", "reason"),
    [
        (
            "factory.yaml",
            "to: end",
            "to: reproduce",
            "end cannot be reached",
        ),
        (
            "factory.yaml",
            "to: end",
            "to: [{stage: reproduce, when: a}, {stage: end, when: b}]",
            "stages.fix.to: a stage with the proof 'fixed' can only lead to end yet",
        ),
        (
            "automations/issue-released/automation.md",
            "issue_labeled",
            "pull_request_labeled",
            "needs a stage with the proof 'none'",
        ),
    ],
)
def test_a_factory_that_cannot_be_carried_out_is_refused(
    file: str, old: str, new: str, reason: str, start: Start, tmp_path: Path
) -> None:
    factory = shutil.copytree(FACTORY, tmp_path / "factory")
    text = (factory / file).read_text()
    assert old in text
    (factory / file).write_text(text.replace(old, new))
    with start(factory) as controller:
        assert controller.process.wait(timeout=30) == 1
    assert reason in controller.output()
